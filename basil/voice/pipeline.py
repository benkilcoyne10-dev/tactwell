"""Voice loop: audio -> wake word -> Whisper -> deterministic commands or the brain -> TTS -> speaker.

A few commands never go to the model, so they work offline and can't be talked into by
content the model reads:

* "approve skill <name>", then "confirm pin <digits>"
* "confirm [<id>] [pin <digits>]" for a pending unlock or open
* "stop" / "cancel" / "never mind" to stop speech or drop pending actions
* "say that again" replays the last answer; "shorter" re-says it in one sentence
"""
from __future__ import annotations

from .. import paid

import asyncio
import contextlib
import io
import logging
import re
import time
import wave
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from .. import measure as measuring

# Which HUD (phone, PC tab, wall tablet) the current voice turn came from. Its reply is played
# only there; with several HUDs open, every one playing it sounded like a layered, phasing echo.
CURRENT_CLIENT: ContextVar[str | None] = ContextVar("basil_voice_client", default=None)
# Set by the PC's own mic for its turns: the answer (the brain, and Basil saying it) runs on the side, and handle_audio
# returns once the words are checked, so the mic goes on listening while he talks. The mic's loop waited
# for each whole answer, so the user's "Hey Basil, stop" was only heard after a 26-second story had ended.
DETACH_ANSWER: ContextVar[bool] = ContextVar("basil_detach_answer", default=False)
# This turn began with the wake word in its own words or with the talk button (handle_text sets it for every turn).
# Anything less sure (a follow-up window, hands-free listening, the words after "Yes?") stays False.
CALLED: ContextVar[bool] = ContextVar("basil_called", default=False)

from ..brain import claims
from ..brain.backup import LocalTrouble
from ..timewords import bare_time, normalize_times
from . import earcons, othervoice, voiceprint
from ..events import EventBus
from ..security import ConfirmationError, ConfirmationManager, shown_text, verify_pin
from .audio import is_wav
from .stt import STTUnavailable
from .tts import SpeechEngine
from .wakeword import WakeWordMatcher

log = logging.getLogger(__name__)

# Right after a bare-time alarm (Dec 8): these take that alarm back, for this long
ALARM_TAKE_BACK = {"no", "nope", "no no", "cancel", "cancel that", "cancel it", "no cancel that", "no cancel it",
                   "never mind", "nevermind", "no never mind", "undo", "undo that", "undo it", "wrong", "that's wrong",
                   "thats wrong", "no that's wrong", "no thats wrong", "scratch that", "no scratch that", "no alarm",
                   "not an alarm", "i didn't want an alarm", "i didnt want an alarm", "don't", "no don't", "dont",
                   "cancel the alarm", "cancel that alarm", "no thanks", "no thank you"}
ALARM_TAKE_BACK_S = 30.0
STOP_WORDS = {"stop", "cancel", "never mind", "nevermind", "be quiet", "quiet", "shut up", "that's all", "thats all"}
WORD_DIGITS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
               "six": "6", "seven": "7", "eight": "8", "nine": "9"}


def extract_pin(text: str) -> str | None:
    """Pull a spoken or typed PIN ("pin 4 2 1 9", "pin four two one nine") out of text."""
    match = re.search(r"\b(?:pin|code|passcode)\b[\s:,]*(.+)$", text, flags=re.IGNORECASE)
    if not match:
        return None
    digits = []
    for token in re.findall(r"[a-z]+|\d", match.group(1).lower()):
        if token.isdigit():
            digits.append(token)
        elif token in WORD_DIGITS:
            digits.append(WORD_DIGITS[token])
        else:
            break
    return "".join(digits) or None


NIGHT_VOLUME = 0.4  # after 10 PM: soft enough not to carry through the house; urgent alerts stay at 1.0
# "Was that meant for Basil?" for follow-ups said without the wake word (VoicePipeline.addressed)
ADDRESSED_MODEL = "claude-haiku-5-5"  # $0.10/$0.50 per million tokens: a check costs a hundredth of a cent
ADDRESSED_TIMEOUT_S = 2.5
ADDRESSED_MAX_TOKENS = 300  # one word, plus room for the thinking that can come before it (0.44 s median at low effort)
INVITED_EXTRA_S = 4.0  # after "Yes?", the window waits this much longer: The user may think before he asks
ADDRESSED_RULES = (
    "A home voice assistant named Basil just finished answering the user out loud. A few seconds later its microphone "
    "picked up one more sentence without Basil's name in it. The user may be answering Basil, asking him something more "
    "or telling him to do something; or he may be talking to someone else in the room, on a call or to a pet, or the "
    "sound came from a TV or a song. Reply with exactly one word: other only when the sentence is clearly meant for "
    "someone else or clearly isn't the user speaking to Basil, basil otherwise. Clearly for someone else: a plan or an "
    "opinion shared with a person in the room that asks Basil for nothing and doesn't follow from what he just said "
    "(\"I think we should have pasta for dinner tonight\"), or a question only a person or a pet could answer (\"did "
    "you feed the dog?\"). Meant for Basil too, when it is about the same thing the user and Basil are talking about: the "
    "rest of what the user was just telling him, a reaction to Basil's answer or to something Basil told him to do "
    "(\"that's done already\", \"I tried that\"), or a remark about how this talk is going (\"we're having trouble "
    "talking\"). Talk on another subject, or about other people, is not made Basil's by starting with \"and\". When "
    "in doubt about a question or a request, reply basil: missing the user's question is far worse than answering a stray "
    "sentence. A short order to stop talking or be quiet (\"stop talking\", \"I need you to be silent right now\", "
    "\"shush, please\") is basil: he may still be talking. A stop, wait or never mind about anything else (\"stop "
    "moving that box\", \"wait until I come back\", \"never mind, I found it\"), a line that narrates (\"the judge "
    "interrupted\"), or one that gives a reason about other people (\"the meeting is beginning\") is other.")
# A wake the mic was sure of ("hey basil" heard whole) but whose words don't have the name in them. Vosk took a
# song's "hey baby" and the tablet took the user's mom's "it's really good" for a whole "hey basil", and Basil answered both.
WAKE_CHECK_RULES = (
    "A home voice assistant named Basil wakes when its microphone hears \"hey basil\". It just woke, but the words it "
    "then heard don't have Basil's name in them. The wake may have come from a song's lyrics, a TV, or people talking "
    "to each other; or the user's \"hey basil\" was cut off or misheard and these words are what he's asking or telling "
    "Basil. Reply with exactly one word: basil when the words could be said to a home assistant: a question, a request "
    "(\"tell me another one\", \"that's enough\", \"turn it up\"), thanks, someone trying it out (\"this is a "
    "test\", \"can you hear me\"), or the user giving it something to keep: an appointment, a date or time of his own, a "
    "reminder or a note (\"I have an appointment on the ninth at three forty-five\"); other when they sound like "
    "lyrics, a TV, or people talking to each other.")
# The same two checks while a song plays on this PC (Spotify through the main speaker). Right after the user's "This
# is a test of your voice capabilities." the follow-up check took six lines of the song for the user ("When in doubt, reply
# basil"), and Basil answered the lyrics. With a song on, doubt goes the other way: The user can always say "hey basil".
ADDRESSED_RULES_SONG = (
    "A home voice assistant named Basil just finished answering the user out loud. A few seconds later its microphone "
    "picked up one more sentence without Basil's name in it. A song with lyrics is playing near the microphone right "
    "now, so stray lines of the song are likely. Reply with exactly one word. basil: a plain request or question a "
    "home assistant gets (\"check the weather\", \"turn it up\", \"skip this song\", \"that's enough\", \"what time is "
    "it\"), or a reply that follows from what Basil just said. other: anything that sounds sung or poetic, a fragment "
    "or a feeling (\"oh, everything is an eye\", \"where's the case we used to be\", \"yeah, yeah\"), or talk meant "
    "for someone else. When in doubt, reply other: The user can always say \"hey basil\" again, and answering a line of a "
    "song out loud is worse.")
WAKE_CHECK_SONG = WAKE_CHECK_RULES + (
    " A song with lyrics is playing near the microphone right now: reply other for words that sound sung, poetic or "
    "like a fragment of a song. A plain question or request a home assistant would get (the time, the weather, music, "
    "the house, a message) is basil, even with a word misheard: \"what's the weather dollar\" is the weather tomorrow.")
# Follow-ups that keep coming while Basil hasn't said a word are how background talk feeds itself: each one taken
# becomes "what the user had said" for the next (a minute of a TV). From the third on, doubt goes the other
# way, until Basil speaks or someone says "hey basil".
NOISY_AFTER = 2
ADDRESSED_RULES_NOISY = (
    "A home voice assistant named Basil has not said anything since its microphone took the last few sentences, none "
    "with Basil's name in them, and now there is one more. A TV, a game or people talking nearby are likely, and the "
    "earlier sentences quoted may come from them too, so following on from those is not enough. Reply with exactly one "
    "word. basil: a plain request or question a home assistant gets (\"check the weather\", \"turn it up\", \"remind "
    "me an hour before\", \"that's enough\"), or clearly the rest of a request the user is making to it. other: game or TV "
    "talk, remarks, stories, fragments, or talk meant for someone else. When in doubt, reply other: The user can always say "
    "\"hey basil\" again.")
DUPLICATE_S = 5.0  # the same words again this soon, from any mic, is a second copy, not a second question
STOPPED_S = 8.0  # a short "stop" this soon after Basil was cut off is that same stop, however it was heard
SILENT_REPLY = re.compile(r"\[(?:silent|no reply)\]\.?", re.IGNORECASE)  # the brain's "not for me" (persona.py)
_STOPPISH = re.compile(r"\b(stop\w*|enough|quiet|hush|shush|cancel|never ?mind)[.!?]*$", re.IGNORECASE)
# Stricter, for a stop while Basil talks or thinks (no cut-off before it to lean on): an order, not talk that happens to
# end on the word. "Don't stop.", "Where's the bus stop?" and "The rain stopped." must not stop him.
_STOP_ORDER = re.compile(r"\b(stop|enough|quiet|hush|shush|cancel|never ?mind)[.!]*$", re.IGNORECASE)
_NOT_AN_ORDER = re.compile(r"\b(don'?t|do not|never|bus|the|a|to|won'?t|can'?t|not)\s+(stop|quiet|cancel)\b", re.IGNORECASE)


_CONFIRM_TAIL = {"please", "now", "thanks", "thank", "you", "basil", "it", "yes", "yeah", "ok", "okay", "pin", "code",
                 "with", "is", "confirm", "confirmed",
                 # a PIN said as words ("pin four two one nine")
                 "zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}


def _only_confirm_words(rest: str, confirmations: Any) -> bool:
    """What follows "confirm" / "go ahead" / "do it" is only an action's code, a PIN or plain yes words."""
    ids = set()
    try:
        ids = {str(a.id).lower() for a in confirmations.list_pending()} if confirmations is not None else set()
    except Exception:  # noqa: BLE001
        ids = set()
    return all(tok in _CONFIRM_TAIL or tok in ids or tok.isdigit() for tok in rest.split())


BARE_YES_KINDS = {"phone_call", "phone_text"}
BARE_YES_S = 45.0  # a plain yes answers a question this fresh; later it takes "confirm" (security review SR5)
_YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay"}
_NO_WORDS = {"no", "nope", "cancel", "don't", "dont"}
_ANSWER_FILL = {"basil", "please", "now", "not"}  # "Basil, yes", "yes please", "not now"


# the prompt asks "Send it?" and a call's "Call Mom, ...?": those words back are the yes, for that kind only
_SAID_BACK = {"phone_text": "send it", "phone_call": "call (?:her|him|them)"}


def bare_answer(text: str, kind: str = "") -> str:
    """"yes" or "no" when the words are that and nothing else ("Yes.", "Basil, yes", "Nope."), else ""."""
    words = re.findall(r"[a-z']+", (text or "").lower())
    if kind in _SAID_BACK and re.fullmatch(rf"(?:(?:basil|yes|yeah|yep|yup|ok|okay|sure) )*{_SAID_BACK[kind]}"
                                           r"(?: (?:please|now|basil))*", " ".join(words)):
        return "yes"
    if not words or len(words) > 3:
        return ""
    if all(w in _YES_WORDS or w in _ANSWER_FILL for w in words) and any(w in _YES_WORDS for w in words) \
            and "not" not in words:
        return "yes"
    if all(w in _NO_WORDS or w in _ANSWER_FILL for w in words) and any(w in _NO_WORDS for w in words):
        return "no"
    return ""


def stop_now(text: str) -> bool:
    """Words that order Basil to stop: "Hey Basil, stop.", "Things will stop." (the name garbled), "That's enough."."""
    t = text.strip()
    return bool(_STOP_ORDER.search(t)) and not _NOT_AN_ORDER.search(t)
# One or two words that are a request by themselves: said right after cutting Basil off, these still go to him. Any
# other word or two that soon after is the garbled tail of the "hey basil, stop" that cut him off ("Schlock.", "Yeah.").
SHORT_REQUESTS = {"pause", "play", "resume", "next", "skip", "previous", "back", "louder", "quieter", "continue",
                  "mute", "unmute", "thanks", "yes", "no", "okay", "ok", "help", "time", "weather", "volume up",
                  "volume down", "turn up", "turn down", "go on", "keep going", "start over", "what time",
                  "lights on", "lights off", "good night", "good morning", "thank you", "not now", "go ahead"}
REPEAT = {"say that again", "say it again", "say again", "repeat that", "repeat", "repeat it", "come again",
          "what did you say", "what was that", "one more time", "again", "pardon", "sorry what",
          "what did you just say", "what'd you say", "say that one more time", "repeat that again", "sorry say that again",
          "sorry what was that", "i didn't catch that", "i didn't hear you", "i didn't hear that", "i missed that"}
SHORTER = {"shorter", "say that shorter", "say it shorter", "too long", "tldr", "tl dr", "in one sentence",
           "say that in one sentence", "say it in one sentence", "short version", "the short version",
           "give me the short version", "sum that up", "summarize that", "shorter version"}
ASKED = {"what did i just ask", "what did i just ask you", "what did i ask", "what did i ask you",
         "what did i just say", "what was my question", "what was my last question", "what was the question"}
ASKED_KEPT_S = 120.0  # how long a room's last question can be read back
NOTHING_SAID = "I haven't said anything yet."
NOTHING_ASKED = "I haven't heard a question from you here in the last two minutes."
_SENTENCE = re.compile(r"[^.!?]+[.!?]+(?=\s|$)|[^.!?]+$")
_FILLER = re.compile(r"^(?:sure|okay|ok|alright|all right|got it|right|so|well|yes|yeah|of course|good question)"
                     r"[,.!]?\s+", re.IGNORECASE)


def one_sentence(text: str, max_words: int = 28) -> str:
    """The first sentence that says something ('Sure.' and 'Okay,' don't count), capped at ``max_words``."""
    body = _FILLER.sub("", text.strip())
    sentences = [s.strip() for s in _SENTENCE.findall(body) if s.strip()]
    first = next((s for s in sentences if len(s.split()) >= 3), sentences[0] if sentences else body)
    words = first.split()
    if len(words) > max_words:
        first = " ".join(words[:max_words]).rstrip(",;:") + "…"
    return first[0].upper() + first[1:] if first else first


def listening_dip(duck: Any) -> Any:
    """The music dip for a moment Basil listens (Spotify.listen: a tenth), or the plain one (duck: a third) where the
    music has no listening level."""
    return getattr(duck, "listen", None) or duck.duck


def heard_at(room: str | None) -> str:
    """Where a voice turn was heard, the way the user would say it, for Basil's context. The PC mic's turns carry the
room key "living_room" (the default room, kept for the house)."""
    from ..hal.simulator import ASKED_AT_PC, PC_MIC_CLIENT

    if CURRENT_CLIENT.get() == PC_MIC_CLIENT or ASKED_AT_PC.get():
        return "the user's desk upstairs, on this PC's desk mic speakerphone (you hear him and answer on it)"
    if room == "tablet":
        return "the tablet station in the downstairs living room, on its desk mic"
    if room == "phone":
        return "the user's phone, in the Basil app (he may be away from home)"
    return (room or "").replace("_", " ")


def clip_seconds(audio: bytes | None, text: str) -> float:
    """How long Basil will talk: from the WAV when there is one, else about 2.6 words a second."""
    if audio:
        try:
            with wave.open(io.BytesIO(audio)) as w:
                return w.getnframes() / float(w.getframerate() or 1)
        except (wave.Error, EOFError, ValueError):
            pass
    return max(1.0, len((text or "").split()) / 2.6)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' _-]", " ", text.lower())).strip()


def spoken_outcome(result: Any, description: str) -> str:
    """What Basil says after the user's "confirm": "Done." only when the action really was done."""
    if isinstance(result, dict):
        said = str(result.get("summary") or result.get("reason") or "")
        if "exit" in result and result["exit"] != 0:  # a PC command: None means it was stopped for taking too long
            how = "didn't finish" if result["exit"] is None else "ended with an error"
            return f"That {how}: {description}."
        if result.get("status") not in (None, "done"):
            if said:  # e.g. a text that didn't go (the PC locked), or an admin change refused or still running
                return said
            if result.get("status") in ("failed", "refused", "unknown"):
                return f"That didn't work: {description}."
    return f"Done. {description[0].upper()}{description[1:]}."


ECHO_WORDS_PER_S = 2.0  # slower than Basil talks, so the estimate never ends before his voice does
ECHO_TAIL_S = 8.0  # a mic's clip of his last words, closed and transcribed


class _Replies(dict):
    """Basil's last reply per room, remembering when each was stored (own_echo only trusts a recent one)."""

    def __init__(self, time_fn: Any) -> None:
        super().__init__()
        self._time, self.at = time_fn, {}

    def __setitem__(self, room: str, reply: str) -> None:
        super().__setitem__(room, reply)
        self.at[room] = self._time()


@dataclass
class VoiceResult:
    heard: str
    reply: str = ""
    handled_by: str = "brain"  # brain | command | ignored | error
    spoken: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"heard": self.heard, "reply": self.reply, "handled_by": self.handled_by, "spoken": self.spoken}


class VoicePipeline:
    measure: Any = None  # request counting, set by the app
    busy: Any = None  # the user's turns in progress (basil/busy.py), set by the app: a planned restart waits for them

    def __init__(self, bus: EventBus, brain: Any, stt: Any, tts: SpeechEngine, speakers: Any,
                 confirmations: ConfirmationManager | None = None, skills: Any = None,
                 wake: WakeWordMatcher | None = None, pin_hash: str = "", follow_up_s: float = 8.0,
                 time_fn: Any = time.time) -> None:
        self.bus = bus
        self.brain = brain
        self.stt = stt
        self.tts = tts
        self.speakers = speakers
        self.confirmations = confirmations
        self.skills = skills
        self.wake = wake or WakeWordMatcher()
        self.pin_hash = pin_hash
        self.follow_up_s = follow_up_s
        self._time = time_fn
        self._awake_until: dict[str, float] = {}
        self._invited: dict[str, float] = {}  # per room: until when Basil's "Yes?" is waiting for the user's question
        self._last_reply: dict[str, str] = _Replies(lambda: self._time())  # per room, for "say that again" and "shorter"
        # app.py: async () -> {room: on} for the house's lights, so "turn off the light" with two on asks which first
        self.lights_fn: Any = None
        self._alarm_set: dict[str, float] = {}  # room -> until when "never mind" takes back the bare-time alarm
        self._last_heard: tuple[str, float] = ("", 0.0)  # what was last heard and when, from any mic
        self.night_fn: Any = None  # () -> True in quiet hours (set by the app): night voice
        self.night_volume: float = NIGHT_VOLUME  # Basil → Settings can change it
        # music on this PC turned down while Basil talks (the app hands in Spotify: prepare() and duck(seconds))
        self.duck: Any = None
        self._music_task: Any = None  # the background "music stays down for the user's answer"
        # which mic shares a room with the main speaker: "pc", "tablet", "both" or "none" (Basil → Settings, BASIL_MUSIC_NEAR)
        self.music_near: str = "pc"
        self.surround_fn: Any = None  # () -> True while surround sound plays the song on this PC's own speakers too

    # ------------------------------------------------------------------ audio
    @paid.asked_by_user
    async def handle_audio(self, audio: bytes, room: str = "living_room", require_wake: bool = False,
                           implicit: bool = False, hold_wake: bool = False, wake_check: bool = False,
                           sure_voice: bool = False, pressed: bool = False) -> VoiceResult:
        token = measuring.HEARD_AT.set(time.monotonic())  # the clip is in: the user has stopped talking
        try:
            return await self._handle_clip(audio, room, require_wake, implicit, hold_wake, wake_check, sure_voice, pressed)
        finally:
            measuring.HEARD_AT.reset(token)

    async def _handle_clip(self, audio: bytes, room: str, require_wake: bool, implicit: bool, hold_wake: bool,
                           wake_check: bool, sure_voice: bool, pressed: bool) -> VoiceResult:
        """Push-to-talk passes require_wake=False; the always-listening mic passes True. ``implicit``: words said
        in a follow-up window with no wake word, which Basil answers only if they were meant for him. ``hold_wake``:
        a bare "Hey Basil." gets no "Yes?" yet (handled_by "wake_only"): the caller waits a moment for the question
        and calls acknowledge() only if none comes."""
        if not audio:
            return VoiceResult("", "", "ignored")
        await self.bus.publish("voice.listening", {"room": room, "bytes": len(audio), "wav": is_wav(audio)})
        try:
            text = await self.stt.transcribe(audio)
        except STTUnavailable as exc:
            await self.bus.publish("voice.error", {"room": room, "error": str(exc)})
            return VoiceResult("", str(exc), "error")
        except Exception as exc:  # noqa: BLE001
            log.exception("transcription failed")
            await self.bus.publish("voice.error", {"room": room, "error": f"{type(exc).__name__}: {exc}"})
            return VoiceResult("", "I couldn't make that out.", "error")
        log.info("voice: %d bytes from %s, heard %d chars", len(audio), room, len(text))
        if (require_wake or wake_check) and not self.wake.match(text or "")[0] and is_wav(audio):
            text = await self._wake_further_in(audio, text or "")
        if not re.search(r"[a-z0-9]", (text or "").lower()):
            # no words at all (a song's hum, a cough): never the user's answer, and never a reason to cut Basil off. Two empty clips in the follow-up window were "meant for Basil" and stopped him mid-sentence.
            log.info("voice: no words in that clip from %s: ignored", room)
            return VoiceResult((text or "").strip(), "", "ignored")
        if is_wav(audio):  # log only: how much a follow-up sounds like the wake line it followed (threshold from data)
            sc = self.__dict__.setdefault("_wake_prints", voiceprint.WakePrints()).note(
                room, audio, self.wake.match(text)[0], implicit)
            if sc is not None:
                log.info("voice: follow-up in %s sounds %.2f like the wake line (log only)", room, sc)
        # push-to-talk is the user's own press: what it hears is theirs, even when it repeats Basil's words
        from ..hal.simulator import PC_MIC_CLIENT

        mic = require_wake or implicit or wake_check or CURRENT_CLIENT.get() == PC_MIC_CLIENT
        if mic and self.own_echo(text, room):
            log.info("voice: dropped my own reply, heard back through a mic in %s", room)
            return VoiceResult(text.strip(), "", "ignored")
        if self.duplicate(text):
            log.info("voice: dropped a second copy of %d chars (two mics heard the same words)", len(text))
            return VoiceResult(text.strip(), "", "ignored")
        if self._stop_while_busy(text, room):
            # "Hey Basil, stop" with the name garbled ("Things will stop.", "Keep things will stop.": the stand-in) while he's answering in this room: that's a stop, not words to check for a wake or answer
            log.info("voice: %r while Basil is answering in %s: he stops", text[:60], room)
            await self.interrupt(room)
            said = self.wake.match(text)[1] or text
            if self.measure is not None and measuring.correction("", said):  # "cancel" over his answer
                self.measure.heard(f"voice:{room}", said)
            dropped = self._cancel_pending(text)
            if dropped:  # "Cancel." over "…say confirm or cancel": the action goes too, not just his voice
                reply = f"Cancelled {dropped} pending action{'s' if dropped != 1 else ''}."
                spoken = await self.say(reply, room)
                return VoiceResult(text.strip(), reply, "command", spoken)
            return VoiceResult(text.strip(), "", "command", {"stopped": True})
        # Only words that will be answered count as the user talking: they barge in (Basil stops) and land in the chat as
        # his. A stray clip (song lyrics through an open mic, talk without the wake word) does neither. The main speaker's Spotify showed up in the chat line by line "by voice", and every clip from the HUD's mic on the
        # PC cut Basil's answer off mid-sentence.
        if not self.answers(text, room, require_wake):
            # the words too (cut short): a missed wake can't be told from room talk by its length
            log.info("voice: no wake word in those %d chars: ignored", len(text))
            self._overheard(room)
            return VoiceResult(text.strip(), "", "ignored")
        if implicit and not await self.addressed(text, room, lenient=sure_voice):
            return VoiceResult(text.strip(), "", "ignored")
        mentions = getattr(self.wake, "mentions", None)
        if wake_check and not implicit and mentions is not None and mentions(text):  # the name mid-sentence never wakes
            return VoiceResult(text.strip(), "", "ignored")
        # ``wake_check``: the mic was sure of its "hey basil" (Vosk heard it whole), but a song's "hey baby" can be too;
        # words without the name in them are checked before Basil answers
        # ``sure_voice``: Vosk finished the phrase at the user's speaking voice. A song's lines don't do that, so the words get
        # the everyday check, not the strict one for a song ("This is a test" was turned away)
        if wake_check and not implicit and not self.wake.match(text)[0] and not await self.addressed(
                text, room, fresh=True, lenient=sure_voice):
            return VoiceResult(text.strip(), "", "ignored")
        await self.speakers.stop(None)
        await self.bus.publish("voice.transcript", {"room": room, "text": await self.shown(text)})
        return await self.handle_text(text, room=room, require_wake=require_wake, checked=True,
                                      hold_wake=hold_wake, pressed=pressed)

    RETRY_CUTS_S = (0.7, 1.4, 2.1, 2.8)

    async def _wake_further_in(self, audio: bytes, text: str) -> str:
        """A clip the mic woke for came back without "hey basil" in its words. Parakeet can lose a whole phrase to a
        second of song in front of it (The user's "Hey Basil." came back empty, and "Side bottle loads lines."
        with some of the song cut; 1.5 s in, it heard "Hey Basil."). Heard again from a little later in the clip, a few
        times; the first try with the wake in it wins, and with none the words stay as first heard."""
        try:
            with wave.open(io.BytesIO(audio)) as w:
                rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
                frames = w.readframes(w.getnframes())
        except (wave.Error, EOFError, ValueError):
            return text
        # without Silero's cut where the STT can: a voice under a loud song may not read as speech to it
        unfiltered = getattr(self.stt, "transcribe_unfiltered", None)
        hear = unfiltered if callable(unfiltered) else self.stt.transcribe
        if callable(unfiltered) and not text.strip():
            try:
                heard = await unfiltered(audio)
            except Exception:  # noqa: BLE001 - the first hearing stands
                return text
            if self.wake.match(heard)[0]:
                log.info("voice: heard again, unfiltered: %d chars", len(heard))
                return heard
        step = width * channels
        for cut in self.RETRY_CUTS_S:
            start = int(cut * rate) * step
            if (len(frames) - start) / float(rate * step) < 0.9:
                break  # under a second left: nothing a "hey basil" and a question fit in
            buf = io.BytesIO()
            with wave.open(buf, "wb") as out:
                out.setnchannels(channels)
                out.setsampwidth(width)
                out.setframerate(rate)
                out.writeframes(frames[start:])
            try:
                heard = await hear(buf.getvalue())
            except Exception:  # noqa: BLE001 - the first hearing stands
                return text
            if self.wake.match(heard)[0]:
                log.info("voice: heard again from %.1f s in: %d chars", cut, len(heard))
                return heard
        return text

    def park_wake(self, room: str) -> None:
        """A "hey basil" the mic is sure of whose clip came back with no words (a second of song before it
        and Parakeet heard nothing at all): as for "Hey Basil." alone, what the user says next was asked for."""
        self._awake_until[room] = self._invited[room] = self._time() + self.follow_up_s + INVITED_EXTRA_S

    def wake_reply(self) -> str:
        """What Basil says to a bare "Hey Basil.": the line the user stored in Basil's own voice when there is one (voices/
        lines: "Yes, sir. I'm listening.", played from the recording, not rendered), else "Yes?". The window
        after it doesn't hang on the question mark: it's an invitation either way (``_invited``)."""
        lines = getattr(getattr(self, "tts", None), "lines", None)
        try:
            stored = str(lines.text("wake") or "") if lines is not None else ""
        except Exception:  # noqa: BLE001 - no stored line: the usual word
            stored = ""
        return stored or "Yes?"

    async def acknowledge(self, room: str) -> dict[str, Any]:
        """Basil's "Yes?" after a bare "Hey Basil." nobody followed with a question (the PC mic waited first); what
        The user says next was asked for, so it isn't checked for who it was meant for."""
        reply = self.wake_reply()
        self._last_reply[room] = reply
        spoken = await self.say(reply, room)
        window = self._speaking_left(self.speakers) + self.follow_up_s + INVITED_EXTRA_S
        self._awake_until[room] = self._invited[room] = self._time() + window
        self._hold_music(window, room)  # the question that follows shouldn't compete with a song
        return spoken

    def open_lenient(self, room: str, seconds: float) -> None:
        """For the next ``seconds`` the checks in ``room`` are the everyday ones even with a song on: a "hey basil" the
        mic was sure of, at the user's speaking voice, just came and its own words were lost."""
        self.__dict__.setdefault("_lenient_until", {})[room] = self._time() + seconds

    def _lenient(self, room: str) -> bool:
        return self.__dict__.get("_lenient_until", {}).get(room, 0.0) > self._time()

    async def addressed(self, text: str, room: str, fresh: bool = False, lenient: bool = False) -> bool:
        """Words heard in a follow-up window without the wake word: meant for Basil, or for someone else in the room
        (a person, a call, a pet, the TV)? The small model decides from Basil's last answer and the words, in well
        under a second, for a fraction
        of a cent. When it's unsure, the words aren't his. When it can't be asked (no brain, offline, the call fails or times
        out, no word back), they aren't his either, unless they come right after a wake the mic was sure of (Dec 7: with
        DNS out for an hour, every line of room talk in a follow-up window counted as his and got answered).
        Words that weren't for Basil close the follow-up window: what comes next needs "hey basil". ``fresh``: a wake
        the mic was sure of, but the words have no "hey basil" in them (a song's "hey baby"); Basil's last answer
        doesn't come into it."""
        if self.wake.match(text)[0] or self._invited.get(room, 0) > self._time():
            return True  # named him, or answering his "Yes?"
        conv = getattr(self.speakers, "conv_until", 0.0)
        still_talking = isinstance(conv, (int, float)) and not isinstance(conv, bool) and conv > time.monotonic()
        # lines of a song reach the mics: the strict checks, and a question from Basil is no reason to skip them; but not
        # right after a "hey basil" Vosk finished at the user's speaking voice (``lenient``, or the seconds after one)
        song = self.song_playing() and not lenient and not self._lenient(room)
        run = self.__dict__.setdefault("_unheard_run", {})  # follow-ups taken since Basil last spoke here
        noisy = not fresh and not lenient and not self._lenient(room) and run.get(room, 0) >= NOISY_AFTER
        strict = song or noisy
        if not fresh and not still_talking and not strict and self._last_reply.get(room, "").rstrip().endswith("?"):
            return True  # he'd just asked the user something: this is the answer (not mid-answer: that's talk over him)
        # the check can't run: only the seconds right after a sure "hey basil" still count as his
        unchecked = lenient or self._lenient(room)
        brain = self.brain
        if brain is None or not getattr(brain, "available", False):
            # no key (the local-only product): one short line that reads like a follow-up (othervoice.follow_up) is
            # still his, so real follow-ups aren't all dropped; a song or a run of unanswered lines still isn't. The
            # window stays as long as it was, and what he's asked to do still waits for the same yes in the tools.
            local = not fresh and not strict and othervoice.follow_up(text, local=True)
            log.info("voice: no check for who %d chars in %s were meant for; %s", len(text), room,
                     "answering it (right after a wake)" if unchecked else "answering it (reads as a follow-up)"
                     if local else "not answered without \"hey basil\"")
            if local and not unchecked:
                run[room] = run.get(room, 0) + 1
            return unchecked or local
        said = self._last_reply.get(room, "")
        if fresh:
            system = WAKE_CHECK_SONG if song else WAKE_CHECK_RULES
            prompt = f"After the wake, the microphone heard: {text[:400]!r}"
        else:
            system = ADDRESSED_RULES_SONG if song else ADDRESSED_RULES_NOISY if noisy else ADDRESSED_RULES
            # The user's own last words too: without them, the rest of his thought reads as room talk ("And
            # it's set up with all the door accessories." and "That's done already." were dropped)
            asked = self.__dict__.get("_asked", {}).get(room, "")
            prompt = f"the user had said to Basil: {asked[:300]!r}\n" if asked else ""
            if self.answering_since(room):
                prompt += f"Basil is still working on his answer to that. His answer before it: {said[:600]!r}\n"
            else:
                prompt += f"Basil just said: {said[:600]!r}\n"
            prompt += f"Then, within a few seconds, his microphone heard: {text[:400]!r}"
        # nobody has said these words are Basil's yet: past today's cap, don't pay to find out, and don't answer
        if getattr(brain, "over_budget", lambda: False)():
            log.info("voice: today's cap is used up; not checking or answering words in %s", room)
            return False
        try:
            # Low effort, and room to think: this model thinks first when a line is hard, and thinking counts toward
            # max_tokens. Under the old cap of 4 the hard lines came back with no word at all, and no word counted as
            # "basil" ("I think we should have pasta for dinner tonight" was answered that way).
            # nobody has said these words are Basil's yet, so judging them is not something the user asked for
            with paid.unattended():
                resp = await asyncio.wait_for(brain.client.messages.create(
                    model=ADDRESSED_MODEL, max_tokens=ADDRESSED_MAX_TOKENS, system=system,
                    output_config={"effort": "low"},
                    messages=[{"role": "user", "content": prompt}]), ADDRESSED_TIMEOUT_S)
        except paid.Refused as exc:  # no check, no answer: answering would bill for words that may be room talk
            log.info("voice: couldn't pay to check who words in %s were meant for (%s); not answered", room, exc)
            return False
        except Exception:  # noqa: BLE001 - slow or down: fail closed (Dec 7), except right after a sure wake
            if strict or not unchecked:  # a song, a run of unanswered lines, or no wake just now: not answered
                log.info("voice: couldn't check who %r in %s was meant for; not answered without \"hey basil\"",
                         text[:60], room)
                return False
            log.info("voice: couldn't check who a follow-up in %s was meant for; answering it (right after a wake)", room)
            if not fresh:
                run[room] = run.get(room, 0) + 1
            return True
        ledger = getattr(brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(ADDRESSED_MODEL, getattr(resp, "usage", None), "voice-addressed")
            except Exception:  # noqa: BLE001 - accounting never blocks a turn
                pass
        content = resp.get("content", []) if isinstance(resp, dict) else getattr(resp, "content", []) or []
        answer = "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or "" for b in content)
        if not answer.strip():
            # no word came back (cut short while thinking): the same as not having been able to ask
            meant = unchecked and not strict
            log.info("voice: the check on %d chars in %s came back with no word; %s", len(text), room,
                     "answering it (right after a wake)" if meant else "not answered")
            return meant
        # the last "basil" or "other" is the verdict: now and then it explains first ("following the rules: … basil")
        verdicts = re.findall(r"\b(basil|other)\b", answer.lower())
        meant = (verdicts[-1] == "basil") if verdicts else (unchecked and not strict)
        if not meant:
            self._awake_until.pop(room, None)
            self._overheard(room)
        elif not fresh:
            run[room] = run.get(room, 0) + 1
        log.info("voice: %s in %s (%d chars)%s was %s", "a wake without \"hey basil\" in its words" if fresh else "a follow-up",
                 room, len(text), " with a song on" if song else "",
                 "meant for Basil" if meant else "for someone else (or a song, a TV): not answered")
        return meant

    def song_playing(self) -> bool:
        """A song playing on this PC right now (Spotify, as last seen: no call out). Not tied to the "desk speaker's room"
        setting: the main speaker moves, and the setting lagged behind it the one time it mattered."""
        playing = getattr(self.duck, "playing_on_pc", None)
        try:
            return bool(callable(playing) and playing())
        except Exception:  # noqa: BLE001 - no music info: the usual checks
            return False

    def answers(self, text: str, room: str, require_wake: bool) -> bool:
        """Will these words get an answer: no wake word needed here, the wake word heard, or inside a follow-up?"""
        return (not require_wake or self.wake.match(text)[0]
                or self._awake_until.get(room, 0) > self._time())

    overheard_at = 0.0  # when a station mic last heard words that weren't for Basil (cos.alone reads it)

    def _own_names(self) -> tuple[str, ...]:
        """The names the assistant answers to, lower case: "Thanks, Basil." is said to it, "Thanks, Sarah." isn't."""
        name = str(getattr(self.wake, "name", "") or "").lower()
        return ("basil", name) if name and name != "basil" else ("basil",)

    def _overheard(self, room: str | None) -> None:
        """Speech at a house station that wasn't meant for Basil: a guest, a call, a TV. Not the phone app's mic."""
        if room != "phone":
            self.overheard_at = self._time()

    def own_echo(self, text: str, room: str) -> bool:
        """Basil's last reply in this room, heard back through a mic there (the speakerphone on the PC heard the main
        speaker say "It's 8:47 PM", took it for the user and Basil answered himself three times). Most of what was heard
        runs in the same order as something he just said: word pairs, not single words. By single words, one of the
        user's tries was dropped as an echo of a long story full of the same little words. Words that start with
        "hey basil" are the user's. Only while his voice could still be in the air: the reply's own length, said slowly,
        plus ECHO_TAIL_S; after that the same words are the user's ("Turn off the porch light.")."""
        wake = getattr(self, "wake", None)
        if wake is not None and wake.match(text)[0]:
            return False

        def words(s: str) -> list[str]:
            s = re.sub(r"\b([ap])\.?\s*m\b\.?", r"\1m", s.lower())  # "8.47 p.m." and "8:47 PM" read alike
            return re.findall(r"[a-z0-9']+", s)

        heard, said = words(text), words(self._last_reply.get(room, ""))
        if len(heard) < 3 or not said:
            return False
        at = getattr(self._last_reply, "at", {}).get(room)
        if at is not None and self._time() - at > len(said) / ECHO_WORDS_PER_S + ECHO_TAIL_S:
            return False
        pairs = set(zip(heard, heard[1:]))
        return len(pairs & set(zip(said, said[1:]))) / len(pairs) >= 0.6

    def duplicate(self, text: str) -> bool:
        """Two mics hearing the same words (the Basil app and a browser tab, or the phone and the PC) send two
        copies a moment apart. Answer the first; a copy of the same words within DUPLICATE_S is dropped."""
        norm = _normalize(text)
        if not norm:
            return False
        now = self._time()
        last_norm, last_at = self._last_heard
        self._last_heard = (norm, now)
        return norm == last_norm and now - last_at < DUPLICATE_S

    async def interrupt(self, room: str | None = None) -> dict[str, Any]:
        """Barge-in from the HUD: The user started talking over Basil. Stop playback and drop the rest of the reply
        that's still being spoken sentence by sentence (the streamer listens for speaker.stop). Nothing else
        is undone: a tool already run stays run, and the reply text stays in the chat."""
        await self.speakers.stop(room)
        self.__dict__.setdefault("_cut_off", {})[room or "*"] = getattr(self, "_time", time.time)()
        await self.bus.publish("voice.interrupted", {"room": room or ""})
        return {"stopped": True}

    async def close(self) -> None:
        """Basil is stopping: answers still being worked out on the side are cancelled, not left running."""
        tasks = [t for t in self.__dict__.get("_answering", set()) if not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def answering_since(self, room: str) -> float:
        """When the answer still being worked out (or spoken) in ``room`` was started (time.monotonic()); 0 when none
        is. A "stop" can come while a long answer is still being written, before anything is on the speaker."""
        tasks = [t for t in self.__dict__.get("_answering", set())
                 if not t.done() and t.get_name() == f"voice-answer-{room}"]
        return float(self.__dict__.get("_answering_since", {}).get(room, 0.0)) if tasks else 0.0

    def _stop_while_busy(self, text: str, room: str) -> bool:
        """A short line ending on a stop word ("... stop.", four words at most) while Basil is answering in ``room``:
        still working it out, or still speaking. "Stop the music" doesn't end on the stop word, so it still goes on to
        be done; and with Basil quiet, a stray "stop" in room talk isn't a stop of anything."""
        words = re.findall(r"[a-z']+", text.lower())
        if not (0 < len(words) <= 4 and stop_now(text)):
            return False
        if self.answering_since(room):
            return True
        try:
            return self._speaking_left(self.speakers) > 0.3
        except Exception:  # noqa: BLE001 - can't tell: not a stop
            return False

    def _older_answer_running(self, room: str) -> bool:
        """Another answer in ``room``, not this task's, is still being worked out (it holds the brain's lock, and its
        words go out under the same session name)."""
        try:
            me = asyncio.current_task()
        except RuntimeError:
            me = None
        return any(not t.done() and t is not me and t.get_name() == f"voice-answer-{room}"
                   for t in self.__dict__.get("_answering", set()))

    def just_cut_off(self, room: str) -> bool:
        """Basil was stopped in ``room`` in the last few seconds (STOPPED_S)."""
        cut = self.__dict__.get("_cut_off", {})
        at = max(cut.get(room, 0.0), cut.get("*", 0.0))
        return bool(at) and self._time() - at < STOPPED_S

    def awaiting_yes(self, room: str) -> Any:
        """The one call or text waiting for the user's yes, asked at this station, or None. Unlock, open, PC commands
        and the rest keep their stricter gate; with a PIN set, the PIN is still needed (confirm() checks it)."""
        conf = getattr(self, "confirmations", None)
        try:
            pending = conf.list_pending() if conf is not None else []
        except Exception:  # noqa: BLE001
            return None
        if len(pending) != 1:
            return None
        action = pending[0]
        if action.kind not in BARE_YES_KINDS or action.session != f"voice:{room}":
            return None
        # only while its own question is the last thing asked here: with a newer turn since, a "yes" answers that one
        # (review). "Confirm" still works.
        turn = getattr(getattr(self, "brain", None), "current_turn", None)
        if callable(turn) and turn(action.session) > action.turn_id:
            return None
        now = getattr(conf, "_time", time.time)()
        if now - action.created > BARE_YES_S or action.id in self.__dict__.get("_unheard", set()):
            return None  # an old question, or one that was never said out loud
        return action

    def wake_cut(self, room: str) -> None:
        """A "hey basil" (or a stop) just cut Basil off in ``room``: its own clip can't be read as a bare yes."""
        self.__dict__.setdefault("_wake_cut", {})[room] = self._time()

    async def _overtake(self, heard: str, room: str) -> bool:
        """The user is still talking: an earlier turn here hasn't said a word yet, and this one overtakes it. A pause split "My mom's phone number is …" and the first half, heard as "My home answer my answer.", got "I
        didn't catch that one" before the real sentence was answered. The older answer stays in the chat, unspoken (a
        stop of its streamer alone would say it whole: _answer checks _cut_off_since)."""
        if not self._older_answer_running(room) or self._speaking_left(self.speakers) > 0.3:
            return False
        self.__dict__.setdefault("_superseded", {})[room] = self._time()
        log.info("voice: %r overtakes an answer still being worked out in %s: that one isn't spoken", heard[:60], room)
        await self.speakers.stop(room)
        return True

    def _cut_off_since(self, room: str, started: float) -> bool:
        """Stopped, or overtaken by a newer turn in this room, since ``started``."""
        cut = self.__dict__.get("_cut_off", {})
        newer = self.__dict__.get("_superseded", {}).get(room, 0.0)
        return max(cut.get(room, 0.0), cut.get("*", 0.0), newer) >= started

    def _drop_older_answer(self, room: str) -> bool:
        """An answer still being worked out about a pending action isn't said once the action is settled ("Confirm." went through, then the answer to the mumble before it said it was still waiting)."""
        if not self._older_answer_running(room):
            return False
        self.__dict__.setdefault("_superseded", {})[room] = self._time()
        return True

    def _pending_count(self) -> int:
        conf = getattr(self, "confirmations", None)
        try:
            return len(conf.list_pending()) if conf is not None else 0
        except Exception:  # noqa: BLE001
            return 0

    def _cancels(self, text: str) -> bool:
        """"Cancel" or "never mind" with an action waiting for the user's confirm: that cancels the action (said over Basil's "…say confirm or cancel", it only stopped his voice and the unlock stayed pending)."""
        conf = getattr(self, "confirmations", None)
        if conf is None or not re.search(r"\b(cancel\w*|never ?mind)\b", text.lower()):
            return False
        try:
            return bool(conf.list_pending())
        except Exception:  # noqa: BLE001
            return False

    def _cancel_pending(self, text: str) -> int:
        if not self._cancels(text):
            return 0
        dropped = 0
        for action in self.confirmations.list_pending():
            if self.confirmations.cancel(action.id):
                dropped += 1
        if dropped:
            log.info("voice: %r cancelled %d pending action(s)", text[:40], dropped)
        return dropped

    def _stop_after_cut_off(self, text: str, room: str) -> bool:
        """The user's "Hey Basil, stop" over Basil stops him the moment the mic hears the wake; the clip itself then comes in
        heard as "They both stopped." or "Republican stopped.". That's the same stop, not a question.
        Not "cancel" with an action pending: that goes on to _command, which cancels it."""
        if self._cancels(text):
            return False
        cut = self.__dict__.get("_cut_off", {})
        at = max(cut.get(room, 0.0), cut.get("*", 0.0))
        words = re.findall(r"[a-z']+", text.lower())
        # ends on the stop, three words at most: "stop the music" is a request, and it goes on to be done
        return bool(at) and self._time() - at < STOPPED_S and 0 < len(words) <= 3 and bool(_STOPPISH.search(text.strip()))

    def _garbled_after_cut_off(self, text: str, room: str) -> bool:
        """...or it comes in as a word or two that are no request at all: "Schlock.", or "Yeah.".
        A real request that short ("pause", "volume up") still goes through."""
        cut = self.__dict__.get("_cut_off", {})
        at = max(cut.get(room, 0.0), cut.get("*", 0.0))
        words = re.findall(r"[a-z']+", text.lower())
        return (bool(at) and self._time() - at < STOPPED_S and 0 < len(words) <= 2
                and " ".join(words) not in SHORT_REQUESTS)

    # ------------------------------------------------------------------ text
    @paid.asked_by_user
    async def handle_text(self, text: str, room: str = "living_room", require_wake: bool = False,
                          speak: bool = True, checked: bool = False, speakers: Any = None,
                          hold_wake: bool = False, pressed: bool = False) -> VoiceResult:
        """``speakers`` sends this turn's audio somewhere else (the phone app's stream) instead of the HUDs.
        ``pressed``: said with the talk button."""
        out = speakers or self.speakers
        heard = text.strip()
        if not heard:
            return VoiceResult(heard, "", "ignored")
        if not checked and self.duplicate(heard):
            log.info("voice: dropped a second copy of %d chars", len(heard))
            return VoiceResult(heard, "", "ignored")
        matched, rest = self.wake.match(heard)
        if matched:
            self.__dict__.get("_unheard_run", {}).pop(room, None)
        awake = self._awake_until.get(room, 0) > self._time()
        # wake by name doesn't wake on "Jack, yes.": the plain name rules still see the name in it
        named, named_rest = (matched, rest) if matched or not hasattr(self.wake, "name") else \
            WakeWordMatcher(self.wake.name).match(heard)
        if named and not matched and (awake or not require_wake) and bare_answer(named_rest) \
                and self.awaiting_yes(room) is not None:
            matched, rest = True, named_rest  # a yes or no to a waiting text: the checks below see it as one
        # "Jack, yes." said to someone called Jack: the name alone, with no "hey" and no window open, never confirms
        self.__dict__.setdefault("_name_only", {})[room] = bool(named) and not awake and not re.match(
            r"\W*(?:hey|hi)\b", heard, re.I)
        if require_wake and not matched and not awake:
            return VoiceResult(heard, "", "ignored")
        if self.busy is not None:
            self.busy.touch()  # he's talking to Basil
        unsure = self.__dict__.setdefault("_unsure", {})
        held = unsure.pop(room, None)  # the request behind "Was that for me?", while its window is open
        if held is not None and held[1] > self._time():
            answer = bare_answer(rest if matched else heard)
            if answer == "yes":
                matched, rest = True, held[0]  # it was: the request goes ahead as if said with the name
            elif answer == "no":
                reply = "Okay."
                self._last_reply[room] = reply
                spoken = await self.say(reply, room, speakers=out) if speak else {}
                return VoiceResult(heard, reply, "command", spoken)
        command = normalize_times(rest if matched else heard)  # "330 pm" is 3:30 PM before anything reads it (Dec 7)
        if matched and not command and hold_wake:
            # the PC mic waits a moment for the question itself ("Yes?" played over the user's question, which
            # was then dropped as Basil's own voice); what comes next was asked for
            self._awake_until[room] = self._invited[room] = self._time() + self.follow_up_s + INVITED_EXTRA_S
            return VoiceResult(heard, "", "wake_only")
        if matched and not command:
            # "Hey Basil." and a pause: he says "Yes?" and what the user says next was asked for, so it's never checked
            # for who it was meant for (the question after "Yes?" was judged room talk and dropped), and
            # the window runs from when he's done saying it, plus a breath to start talking
            self._awake_until[room] = self._time() + self.follow_up_s
            self._invited[room] = self._awake_until[room]
            reply = self.wake_reply()
            self._last_reply[room] = reply
            spoken = await self.say(reply, room, speakers=out) if speak else {}
            window = self._speaking_left(out) + self.follow_up_s + INVITED_EXTRA_S
            self._awake_until[room] = self._invited[room] = self._time() + window
            if spoken:
                self._hold_music(window, room)
            return VoiceResult(heard, reply, "command", spoken)

        CALLED.set(bool(matched) or pressed)
        # a TV, a song or a request to another person in the transcript: theirs gets no action (0.2.0 exam)
        verdict, kept = othervoice.sort(command, woke=bool(matched), names=self._own_names())
        # inside the follow-up window no name is needed, so a TV, a radio or two people talking get here too: with no
        # name said and no question of his open, only what reads like a follow-up to him goes on (Duet D26-3). Words
        # from the mic (``checked``) were already judged by addressed(), which knows the talk so far: not again here
        if (verdict != "other" and not checked and not matched and awake and require_wake
                and not str(self._last_reply.get(room, "")).rstrip().endswith("?")
                and self.awaiting_yes(room) is None and not othervoice.follow_up(kept)):
            log.info("voice: %d chars in the follow-up window didn't read as a follow-up: no action", len(heard))
            self._overheard(room)
            return VoiceResult(heard, "", "ignored")
        if verdict == "other":
            log.info("voice: %d chars were someone else's (a TV, a song, a person): no action", len(heard))
            self._overheard(room)
            return VoiceResult(heard, "", "ignored")
        if verdict == "unsure":
            # a request among TV words and no name said: one short question, nothing done until a yes
            reply = othervoice.ASK
            unsure[room] = (kept, self._time() + self.follow_up_s + INVITED_EXTRA_S)
            self._last_reply[room] = reply
            spoken = await self.say(reply, room, speakers=out) if speak else {}
            window = self._speaking_left(out) + self.follow_up_s + INVITED_EXTRA_S
            self._awake_until[room] = self._invited[room] = self._time() + window
            unsure[room] = (kept, self._awake_until[room])
            return VoiceResult(heard, reply, "command", spoken)
        command = kept
        which = self.__dict__.setdefault("_which", {})
        waiting = which.pop(room, None)  # "Turn off the light." behind "Which light: ...?", while its window is open
        if waiting is not None and waiting[1] > self._time():
            command = f"{waiting[0]} {command}"  # "Turn off the light. The kitchen one."
        elif getattr(self, "lights_fn", None) is not None:
            try:
                ask = othervoice.which_light(command, await self.lights_fn())
            except Exception:  # noqa: BLE001 - no house state: the request goes on as it was said
                ask = ""
            if ask:
                self._last_reply[room] = ask
                spoken = await self.say(ask, room, speakers=out) if speak else {}
                window = self._speaking_left(out) + self.follow_up_s + INVITED_EXTRA_S
                self._awake_until[room] = self._invited[room] = self._time() + window
                which[room] = (command, self._awake_until[room])
                return VoiceResult(heard, ask, "command", spoken)
        if self._stop_after_cut_off(command, room):
            log.info("voice: %d chars right after Basil was cut off: he stays quiet", len(heard))
            return VoiceResult(heard, "", "command")
        if DETACH_ANSWER.get() and self._shortening_takes_the_model(command, room):
            # the model rewrites it on the side: the mic goes on hearing "hey basil, stop" meanwhile
            self._on_the_side(room, self._say_again_on_the_side(heard, command, room, out, speak))
            return VoiceResult(heard, "", "brain", {"detached": True})
        repeated = await self._say_again(heard, command, room, out, speak)
        if repeated is not None:
            return repeated

        alarm_set = self.__dict__.setdefault("_alarm_set", {})
        if alarm_set.get(room, 0.0) > self._time() and _normalize(command) in ALARM_TAKE_BACK:
            # "never mind" right after "Alarm set for 3:30 PM": that alarm goes, with no model call (Dec 8)
            alarm_set.pop(room, None)
            reply = await self.take_back_alarm_fn() if callable(getattr(self, "take_back_alarm_fn", None)) else ""
            if reply:
                self._awake_until[room] = self._time() + self.follow_up_s
                self._last_reply[room] = reply
                spoken = await self.say(reply, room, speakers=out) if speak else {}
                return VoiceResult(heard, reply, "command", spoken)
        when = bare_time(command)
        if when:
            if awake and self._last_reply.get(room, "").rstrip().endswith("?"):
                command = when  # the answer to what Basil just asked: the model gets it as "3:30 PM"
            elif callable(getattr(self, "alarm_fn", None)):
                # a time out of the blue: an alarm, set now with no model call, and "undo" takes it back
                reply = await self.alarm_fn(when)
                self._awake_until[room] = self._time() + self.follow_up_s
                if reply.startswith("Alarm set"):
                    self.__dict__.setdefault("_alarm_set", {})[room] = self._time() + ALARM_TAKE_BACK_S
                self._last_reply[room] = reply
                spoken = await self.say(reply, room, speakers=out) if speak else {}
                if spoken:
                    self._listen_after(room, reply, out)
                return VoiceResult(heard, reply, "command", spoken)
        self.__dict__.setdefault("_asked", {})[room] = command  # for the next follow-up check
        waiting = self._pending_count()
        turn = self.measure.heard(f"voice:{room}", command, audible=speak) if self.measure is not None else None
        result = await self._command(command, room)
        if result is not None:
            # a command's words (a spoken PIN among them) don't go to the follow-up check's model
            self.__dict__.get("_asked", {}).pop(room, None)
            if self._pending_count() < waiting and self._drop_older_answer(room):
                await self.speakers.stop(room)
        if result is None and self._garbled_after_cut_off(command, room):
            log.info("voice: %d chars right after Basil was cut off are no request: he stays quiet", len(heard))
            return VoiceResult(heard, "", "command")
        if result is None and DETACH_ANSWER.get():
            await self._overtake(heard, room)
            # the PC mic's turn: Basil answers on the side and the mic goes on listening (the asking client goes
            # with the task: contextvars are copied into it)
            self._on_the_side(room, self._answer_on_the_side(turn, heard, command, room, out, speak))
            return VoiceResult(heard, "", "brain", {"detached": True})
        return await self._answered(turn, heard, command, room, out, speak, result)

    def _on_the_side(self, room: str, work: Any) -> None:
        """Runs ``work`` as ``room``'s answer in progress: "stop" reaches it, and close() cancels it."""
        task = asyncio.get_running_loop().create_task(work, name=f"voice-answer-{room}")
        answering = self.__dict__.setdefault("_answering", set())
        answering.add(task)
        task.add_done_callback(answering.discard)
        self.__dict__.setdefault("_answering_since", {})[room] = time.monotonic()

    async def _say_again(self, heard: str, command: str, room: str, out: Any, speak: bool) -> VoiceResult | None:
        """"Say that again" / "shorter": the last answer, no new question; None when ``command`` is neither."""
        started = self._time()
        again = await self._again(command, room)
        if again is None:
            return None
        reply, handled = again
        self._awake_until[room] = self._time() + self.follow_up_s
        self._last_reply[room] = reply if reply not in (NOTHING_SAID, NOTHING_ASKED) else ""
        if handled == "brain" and self._cut_off_since(room, started):  # stopped while the model was rewriting it
            return VoiceResult(heard, reply, handled, {"stopped": True})
        spoken = await self.say(reply, room, speakers=out) if speak and reply else {}
        if spoken:
            self._listen_after(room, reply, out)
        return VoiceResult(heard, reply, handled, spoken)

    async def _say_again_on_the_side(self, heard: str, command: str, room: str, out: Any, speak: bool) -> None:
        try:
            await self._say_again(heard, command, room, out, speak)
        except Exception as exc:  # noqa: BLE001 - nobody is waiting on this task to hear about it
            log.exception("saying the last answer shorter on the side failed")
            await self._say_snag(room, exc, out if speak else None)

    async def _answered(self, turn: Any, *args: Any) -> VoiceResult:
        """``_answer``, then the request is counted (not one that turned out not to be for him)."""
        _, command, room, _, _, made = args
        asked = self.__dict__.setdefault("_questions", {})  # per room, for "what did I just ask?"
        before = asked.get(room)
        if made is None:  # a question for the brain, never a command's words (a spoken PIN among them)
            asked[room] = (command, self._time())
        with self.busy.turn() if self.busy is not None else contextlib.nullcontext():
            result = await self._answer(*args)
        if made is None and result.handled_by == "ignored":  # not for him: room talk isn't read back
            asked[room] = before or ("", 0.0)
        if self.measure is not None and result.handled_by != "ignored":
            self.measure.finish(turn, answered=bool(result.reply))
        return result

    async def _answer_on_the_side(self, turn: Any, heard: str, command: str, room: str, out: Any,
                                  speak: bool) -> None:
        try:
            await self._answered(turn, heard, command, room, out, speak, None)
        except Exception as exc:  # noqa: BLE001 - nobody is waiting on this task to hear about it
            log.exception("a voice answer on the side failed")
            await self._say_snag(room, exc, out if speak else None)

    SNAG = "I hit a snag with that."

    async def _say_snag(self, room: str, exc: BaseException, out: Any = None) -> None:
        """A turn that died outside the brain's own error handling: on the service map, and said once. Never silence."""
        try:
            await self.bus.publish("voice.error", {"room": room, "error": f"{type(exc).__name__}: {exc}"})
            if out is not None:
                await self.say(self.SNAG, room, speakers=out)
        except Exception:  # noqa: BLE001 - the fallback itself must never raise
            log.exception("saying a voice turn failed didn't work either")

    async def _answer(self, heard: str, command: str, room: str, out: Any, speak: bool,
                      result: str | None) -> VoiceResult:
        """The brain's answer to ``command`` (``result``: a command's reply already made), spoken and followed by the
        follow-up window."""
        streamer = None
        started = self._time()
        if result is None:
            if speak and getattr(out, "supports_queue", False) and getattr(self.tts, "name", "") != "browser":
                from .streaming import SentenceSpeaker

                streamer = SentenceSpeaker(self.bus, self.tts, out, room, f"voice:{room}")
                streamer.volume = self.night_volume if self.soft() else 1.0
                streamer.duck = self.duck if self._music_here(room) else None
                # an earlier (stopped) answer still writing in this session isn't spoken by this turn's streamer
                streamer.await_turn = True  # any caller: a station's turn isn't a voice-answer task
                streamer.turn_text = command
                streamer.start()
            try:
                ask = getattr(self, "ask_fn", None) or self.brain.ask  # the app's puts learned lessons in first
                reply_obj = await ask(command, session=f"voice:{room}", source="voice", room=room)
                ran = getattr(reply_obj, "tool_calls", None) or []
                # "Done." only when something was done: an empty answer with no tool behind it isn't (Dec 7)
                reply = reply_obj.text or ("Done." if claims.backed(ran, command) else claims.EMPTY_REPLY)
                reply = othervoice.one_ask(reply, claims.backed(ran, command))  # one question at most; none after it's done
                handled = "brain"
                measuring.note_brain(reply_obj, getattr(self.brain, "registry", None))
                if SILENT_REPLY.fullmatch(reply.strip()):
                    # not for him: nothing said. He said "That sounded like you talking to someone else, so I
                    # didn't reply." out loud 20 times in a morning of TV and game audio
                    if streamer is not None:
                        streamer.cancelled = True
                        await streamer.finish()
                    log.info("voice: %d chars weren't for Basil: no reply", len(command))
                    return VoiceResult(heard, "", "ignored")
                if streamer is not None:
                    await streamer.finish()
                    if streamer.played:
                        if streamer.blocked:  # a claimed action with no tool behind it: that isn't what he heard
                            reply = claims.UNBACKED_REPLY
                        if streamer.missed:  # sentences whose clip never played: said now, not dropped mid-answer
                            await self.say(" ".join(streamer.missed), room, speakers=out)
                        self._listen_after(room, reply, out, streamer)
                        self._last_reply[room] = reply
                        info = {"room": room, "text": reply, "spoken_text": reply, "has_audio": True,
                                "tts": self.tts.name, "streamed": streamer.played, "spoken": True,
                                "left_s": round(self._speaking_left(out, streamer), 1),  # the screens stay up till then
                                "client": CURRENT_CLIENT.get()}
                        await self.bus.publish("voice.say", info)
                        return VoiceResult(heard, reply, handled, info)
                if claims.unbacked(reply, ran, command):  # said in one piece (a speaker that can't queue clips): the same check
                    claims.log_blocked(reply, "whole reply")
                    reply = claims.UNBACKED_REPLY
            except asyncio.CancelledError:
                if streamer is not None:  # Basil is stopping: the streamer lets go of the bus and its worker ends
                    streamer.cancelled = True
                    await asyncio.wait_for(streamer.finish(), 2)
                raise
            except Exception as exc:  # noqa: BLE001
                if streamer is not None:
                    streamer.cancelled = True
                    await streamer.finish()
                log.exception("brain failed on a voice turn")
                measuring.note("chat", "failure")
                reply = str(exc) if isinstance(exc, LocalTrouble) else \
                    "I hit a snag with that. Check the console for details." if self.brain.available \
                    else ("I can't answer that without a working AI model. Timers, reminders, tasks and the time "
                          "still work. On the PC, add an API key under Assistant, then Settings, or see the setup guide for a free local model.")
                await self.bus.publish("voice.error", {"room": room, "error": f"{type(exc).__name__}: {exc}"})
                handled = "error"
        else:
            reply, handled = result, "command"
        if handled == "brain" and self._cut_off_since(room, started):
            # stopped before his first word was out ("Hey Basil, stop" while he was still thinking): the answer stays
            # in the chat and isn't spoken. Before, a stop with nothing played yet fell through to say() the whole reply.
            # Only a real stop of this room counts: every answered clip anywhere calls speakers.stop(None), which also
            # cancels the streamer, and that must not mute this answer.
            log.info("voice: Basil was stopped before he started answering in %s: not spoken", room)
            conf = getattr(self, "confirmations", None)
            for action in conf.list_pending() if conf is not None else []:
                if action.session == f"voice:{room}":  # its question was never heard: a plain yes can't answer it
                    self.__dict__.setdefault("_unheard", set()).add(action.id)
            self._last_reply[room] = reply
            return VoiceResult(heard, reply, handled, {"stopped": True})
        self._awake_until[room] = self._time() + self.follow_up_s
        if reply and handled != "error":
            self._last_reply[room] = reply
        if speak and handled == "command" and earcons.enabled() and earcons.is_toggle_reply(reply):
            spoken = await self.earcon(reply, room, out)  # a light or plug switched: a tone, not "Lights on" (Dec 8)
        else:
            spoken = await self.say(reply, room, speakers=out) if speak and reply else {}
        if spoken:
            self._listen_after(room, reply, out)
        elif reply and not speak:  # the phone plays this one itself: The user heard it
            self.__dict__.get("_unheard_run", {}).pop(room, None)
        return VoiceResult(heard, reply, handled, spoken)

    def _speaking_left(self, out: Any, streamer: Any = None) -> float:
        """How much longer Basil's voice is still playing: what the streamer has handed over, or what this PC's
        conversation speaker (the speakerphone) still has queued."""
        left = 0.0
        if streamer is not None and callable(getattr(streamer, "remaining", None)):
            left = float(streamer.remaining())
        conv = getattr(out, "conv_until", None)
        if isinstance(conv, (int, float)) and not isinstance(conv, bool):
            left = max(left, conv - time.monotonic())
        return max(0.0, min(left, 120.0))

    def _listen_after(self, room: str, reply: str, out: Any, streamer: Any = None) -> None:
        """Basil just answered out loud: the follow-up window runs from when his voice stops, not from when the last
        sentence was handed over (a long answer left the user about two seconds of the 8 s window to start). A reply
        that asks the user something waits longer, and the music on this PC stays down meanwhile, so his answer doesn't
        compete with a song ("It's landed a little bit. Let's skid claw to work" was heard over Spotify)."""
        self.__dict__.get("_unheard_run", {}).pop(room, None)  # he spoke: the next follow-up is an everyday one
        left = self._speaking_left(out, streamer)
        from ..cos.captainslog import DROPPED, GO_AHEAD, LOGGED, PENDING_S  # imports this package

        if reply == GO_AHEAD:  # a dictated entry: whatever he says next is for Basil, however long he takes
            until = self._time() + left + PENDING_S
            self._awake_until[room] = self._invited[room] = until
            self._hold_music(left + 20.0, room)
            return
        if reply in (LOGGED, DROPPED):
            self._invited.pop(room, None)
        asked = reply.rstrip().endswith("?")
        window = left + self.follow_up_s + (INVITED_EXTRA_S if asked else 0.0)
        self._awake_until[room] = max(self._awake_until.get(room, 0.0), self._time() + window)
        if asked:
            self._hold_music(window, room)

    def music_near_station(self, station: str) -> bool:
        """Does this mic ("pc", "tablet") share a room with the main speaker, where Spotify on this PC plays? Set in Basil →
        Settings ("desk speaker's room"), because the speakerphone's own noise filter keeps the song out of what it hears and so
        can't tell (its background read 0.0000 all morning with music playing). The main speaker moved from the
        office upstairs to the kitchen."""
        near = str(getattr(self, "music_near", "pc") or "none")
        if near == "both" or (bool(station) and near == station):
            return True
        surround = getattr(self, "surround_fn", None)
        try:  # "surround sound on": the song comes out of this PC's own speakers as well
            return station == "pc" and callable(surround) and bool(surround())
        except Exception:  # noqa: BLE001 - surround's trouble never moves the music
            return False

    def _music_here(self, room: str | None = None) -> bool:
        """Turn the music down for this turn? Only where the user is talking with the song in the room: at this PC (its own mic,
        its own screen: the "pc" mic) or a station (``room`` is the station's name, e.g. "tablet") the main speaker is near,
        and always for what Basil says with nobody asking, which plays from the main speaker itself, over the song. Never
        for the phone or a screen elsewhere."""
        from ..hal.simulator import ASKED_AT_PC, PC_MIC_CLIENT

        client = CURRENT_CLIENT.get()
        at_pc = client == PC_MIC_CLIENT or ASKED_AT_PC.get()
        if client is None and not at_pc:
            return True  # nobody asked: his voice comes out of the main speaker
        return self.music_near_station("pc" if at_pc else (room or ""))

    def _hold_music(self, seconds: float, room: str | None = None) -> None:
        """Music on this PC stays down for ``seconds`` (Basil is waiting for the user's answer), at the listening level: a
        tenth, so the mic hears the user over it. Runs in the background: the turn never waits on Spotify."""
        if self.duck is None or seconds <= 0 or not self._music_here(room):
            return

        async def hold() -> None:
            try:
                await asyncio.wait_for(self.duck.prepare(), 1.5)
                await asyncio.wait_for(listening_dip(self.duck)(seconds), 1.5)
            except Exception:  # noqa: BLE001 - never in the way of the conversation
                log.debug("keeping the music down for the user's answer failed", exc_info=True)

        self._music_task = asyncio.get_running_loop().create_task(hold(), name="voice-hold-music")

    @staticmethod
    def _again_words(text: str) -> str:
        norm = re.sub(r"\s+", " ", re.sub(r"[^a-z' ]+", " ", text.lower())).strip()
        return re.sub(r"^(?:basil |can you |could you |please )+|(?: please| basil)+$", "", norm).strip()

    def _shortening_takes_the_model(self, text: str, room: str) -> bool:
        return (self._again_words(text) in SHORTER and len(_SENTENCE.findall(self._last_reply.get(room, ""))) >= 3
                and self.brain is not None and bool(getattr(self.brain, "available", False)))

    async def _again(self, text: str, room: str) -> tuple[str, str] | None:
        """'Say that again' replays the last answer word for word (no model call). 'Shorter' re-says it in one
        sentence: the model condenses a long answer when it's available, otherwise the first real sentence."""
        norm = self._again_words(text)
        if norm in ASKED:
            question, at = self.__dict__.get("_questions", {}).get(room, ("", 0.0))
            if not question or self._time() - at > ASKED_KEPT_S:
                return NOTHING_ASKED, "command"
            # ends in a period: a reply ending "?" reads as Basil asking the user something
            asked = question.strip().rstrip(".?!, ")  # no same quotes inside f-string braces before 3.12
            return f'You asked, "{asked}".', "command"
        if norm not in REPEAT and norm not in SHORTER:
            return None
        last = self._last_reply.get(room, "")
        if not last:
            return NOTHING_SAID, "command"
        if norm in REPEAT:
            return last, "command"
        short = one_sentence(last)
        if self._shortening_takes_the_model(text, room):
            try:
                reply = await self.brain.ask(
                    "Say your last answer again in one short spoken sentence, keeping only what matters most. "
                    "No preamble.", session=f"voice:{room}", source="voice", room=room)
                if (reply.text or "").strip():
                    return reply.text.strip(), "brain"
            except Exception:  # noqa: BLE001
                log.debug("model shortening failed; using the first sentence", exc_info=True)
        return short, "command"

    async def _command(self, text: str, room: str) -> str | None:
        norm = _normalize(text)
        shows = getattr(self, "light_show_runner", None)
        if shows is not None:  # "light show 2": the song starts and Basil says nothing ("")
            said = await shows(text)
            if said is not None:
                return said
        runner = getattr(self, "protocol_runner", None)
        if runner is not None:  # "goodnight protocol": instant, offline, no model call
            from ..cos.hold import ASKED_ROOM, REQUEST_SOURCE

            token = REQUEST_SOURCE.set("voice")  # a person at the mic
            where = ASKED_ROOM.set(room)
            try:
                said = await runner(text)
            finally:
                REQUEST_SOURCE.reset(token)
                ASKED_ROOM.reset(where)
            if said:
                return said
        asked = self.awaiting_yes(room)
        bare = bare_answer(text, asked.kind) if asked is not None else ""
        cut = self.__dict__.get("_wake_cut", {}).get(room)
        if bare == "yes" and cut is not None and self._time() - cut < STOPPED_S and "basil" not in text.lower():
            # "Hey Basil, stop" comes back as "Yeah.": never send or call on that (review)
            bare = ""
        if bare == "yes" and self.__dict__.get("_name_only", {}).pop(room, False):
            return "Was that yes for me? Say yes again to go ahead."  # nothing is sent on it
        if bare:  # one call or text waiting, asked here: a plain "yes" confirms, a plain "no" drops it
            norm = "confirm" if bare == "yes" else "cancel"
        if norm in STOP_WORDS:
            await self.speakers.stop(None)
            # an answer still being written has nothing playing to stop: _answer checks this and leaves it unsaid
            self.__dict__.setdefault("_cut_off", {})[room] = self._time()
            dropped = 0
            if self.confirmations is not None and norm.startswith(("cancel", "never")):
                for action in self.confirmations.list_pending():
                    if self.confirmations.cancel(action.id):
                        dropped += 1
            return f"Cancelled {dropped} pending action{'s' if dropped != 1 else ''}." if dropped else ""

        approve = re.match(r"^approve (?:the )?skill (?:called |named )?([a-z0-9_ -]+?)(?: (?:pin|code) .*)?$", norm)
        if approve and self.skills is not None:
            return self._ask_skill_approval(approve.group(1).strip().replace(" ", "_").replace("-", "_"), room)

        confirm = re.match(r"^(?:yes )?(?:confirm|confirmed|go ahead|do it)\b(.*)$", norm)
        if confirm and not _only_confirm_words(confirm.group(1), self.confirmations):
            # "Go ahead and cancel that.", "Do it later, not now.", "Confirm nothing.": a sentence that starts like a
            # yes isn't one (a past review). What may follow: an action's code, a PIN, and plain yes words.
            confirm = None
        if confirm and self.confirmations is not None:
            pending = self.confirmations.list_pending()
            if not pending:
                return "There's nothing waiting for confirmation."
            ids = {a.id for a in pending}
            wanted = next((tok for tok in confirm.group(1).split() if tok in ids), None)
            # without its code, "confirm" means what was asked at this station (security review SR4)
            here = [a for a in pending if a.session == f"voice:{room}"]
            if wanted is None and not here:
                return "Nothing asked here is waiting. Say confirm and the code on the screen, or tap Confirm."
            if wanted is None and len(here) > 1:
                return "More than one thing is waiting. Say confirm and the code shown in the console."
            action = next(a for a in (pending if wanted else here) if a.id == (wanted or here[0].id))
            turn = self.brain.current_turn(action.session) + 1 if self.brain is not None else action.turn_id + 1
            if self.confirmations.pin_required and bare and extract_pin(text) is None:
                return "Say confirm and your PIN."  # not a try: five blank ones would lock every confirmation
            self._drop_older_answer(room)  # ...before the call or text runs, which takes seconds
            try:
                result = await self.confirmations.confirm(action.id, pin=extract_pin(text), source="voice",
                                                          turn_id=turn, words=text)
            except ConfirmationError as exc:
                return str(exc)
            await self.bus.publish("confirmation.done", {"id": action.id, "description": action.description,
                                                         "source": "voice"})
            return spoken_outcome(result, action.description)
        return None

    async def shown(self, text: str) -> str:
        """Words heard, as every screen gets them: a spoken PIN becomes dots (the confirmation still hears it)."""
        return await shown_text(text, self.pin_hash)

    def _ask_skill_approval(self, name: str, room: str) -> str:
        """A spoken approval only asks: it waits for a later "confirm" with the PIN, and approves only the code on
        disk at the time of asking (security review SR15)."""
        if not self.pin_hash or self.confirmations is None:
            # an approved skill runs code, and a voice in the room isn't proof it's the user: with no
            # PIN to check, spoken approval is refused
            return "Approving a skill by voice needs a PIN, and none is set. Approve it on the Skills page instead."
        said = name.replace("_", " ")
        self.skills.scan()
        info = self.skills.skills.get(name)
        if info is None:
            return f"I don't have a skill called {said}."
        if info.status == "invalid":
            return f"I can't approve {said}: it fails the safety checks."
        reviewed = info.sha256

        async def run() -> dict[str, Any]:
            try:
                outcome = await self.skills.approve(name, approver="voice", reviewed=reviewed)
            except (KeyError, ValueError) as exc:
                return {"status": "refused", "summary": f"I can't approve that one: {exc}"}
            if outcome.get("error"):
                return {"status": "test_failed",
                        "summary": f"Approved {said}, but its test run failed: {outcome['error']}"}
            return {"status": "approved", "summary": f"Approved {said}. It's live."}

        session = f"voice:{room}"
        turn = self.brain.current_turn(session) if self.brain is not None else 0
        self.confirmations.request("skill_approve", f"approve the skill {said}", {"name": name, "sha256": reviewed},
                                   run, turn_id=turn, session=session)
        return f"To approve {said}, say confirm and your PIN."

    # ------------------------------------------------------------------ output
    def soft(self) -> bool:
        """Night voice: after 10 PM (the user's quiet hours) replies play softer and the model keeps them short."""
        try:
            return bool(self.night_fn is not None and self.night_fn())
        except Exception:  # noqa: BLE001
            log.debug("night check failed", exc_info=True)
            return False

    async def say(self, text: str, room: str | None = None, urgent: bool = False, speakers: Any = None) -> dict[str, Any]:
        """Speak ``text``. ``urgent`` (alerts that break quiet hours) always plays at full volume."""
        out = speakers or self.speakers
        # what's playing is looked up while the voice is being made, so it costs nothing when no music is on
        warm = None
        here = self._music_here(room)
        if self.duck is not None and here:
            try:
                warm = asyncio.ensure_future(self.duck.prepare())
            except Exception:  # noqa: BLE001 - never in the way of Basil's voice
                log.debug("looking up the music failed", exc_info=True)
        speech = await self.tts.render(text)
        if not speech.text:
            if warm is not None:
                warm.cancel()
            return {}
        if here:
            await self._duck_music(warm, speech.audio, speech.spoken_text or speech.text)
        volume = 1.0 if urgent or not self.soft() else self.night_volume
        measuring.mark(audible=True)
        extra: dict[str, Any] = {}
        if getattr(out, "supports_queue", False):
            extra = {"client": CURRENT_CLIENT.get(), **({"volume": volume} if volume < 1 else {})}
        try:
            result = await out.speak(room, speech.spoken_text if speech.audio is None else speech.text,
                                     speech.audio, speech.mime, **extra)
        except Exception as exc:  # noqa: BLE001  (no speaker there: the HUD still shows and speaks the reply)
            log.warning("speaker in %s unavailable: %s", room, exc)
            result = {"spoken": False, "error": str(exc)}
        info = {"room": room, "text": speech.text, "spoken_text": speech.spoken_text, "mime": speech.mime,
                # a clip no speaker took counts as no clip: the screen's own voice reads the words instead
                "has_audio": speech.audio is not None and "error" not in result,
                "tts": self.tts.name, "client": CURRENT_CLIENT.get(),
                "volume": volume, **result}
        await self.bus.publish("voice.say", info)
        return info

    async def earcon(self, text: str, room: str | None, out: Any = None) -> dict[str, Any]:
        """The "done" tone where the user asked, instead of saying ``text``; the HUD still shows the words."""
        out = out or self.speakers
        volume = self.night_volume if self.soft() else 1.0
        extra: dict[str, Any] = {}
        if getattr(out, "supports_queue", False):
            extra = {"client": CURRENT_CLIENT.get(), **({"volume": volume} if volume < 1 else {})}
        try:
            result = await out.speak(room, text, earcons.done_tone(), "audio/wav", **extra)
        except Exception as exc:  # noqa: BLE001  (no speaker there: the HUD still shows the reply)
            log.warning("speaker in %s unavailable: %s", room, exc)
            result = {"spoken": False, "error": str(exc)}
        info = {"room": room, "text": text, "spoken_text": "", "mime": "audio/wav", "has_audio": True,
                "tts": "earcon", "client": CURRENT_CLIENT.get(), "volume": volume, **result, "earcon": True}
        await self.bus.publish("voice.say", info)
        return info

    async def _duck_music(self, warm: Any, audio: bytes | None, text: str) -> None:
        """Music playing on this PC comes out of the same speaker as Basil: down before he starts (a second at
        most), back up once he's done. Never in the way of his voice. (say() has already asked _music_here.)"""
        if self.duck is None:
            return
        try:
            if warm is not None:
                await asyncio.wait_for(warm, 0.5)
            await asyncio.wait_for(self.duck.duck(clip_seconds(audio, text)), 0.8)
        except Exception:  # noqa: BLE001
            log.debug("turning the music down failed", exc_info=True)
