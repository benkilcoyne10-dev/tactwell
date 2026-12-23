"""Speak a reply clip by clip while it's still being written, without gaps between the clips.

The brain streams text deltas on the bus; this cuts them into clips, renders each with the TTS backend and
hands them to the HUD, which plays them back to back. Why the sizes matter: Kokoro on the user's PC renders at
about 0.6 s of work per second of speech plus ~0.6 s per clip, so a one-line first clip
("It's quiet.", 0.8 s of audio) was over before a long second clip finished rendering, and the user heard the
first sentence, a long pause, then the rest. Now:

* the first clip is at least FIRST_MIN characters (a short opening sentence takes the next one, or its
  first clause, along), so it plays long enough to cover the next render;
* every later clip is the longest run of whole sentences, or while little audio is queued the longest
  clause, whose render should finish before the audio already handed over runs out;
* render speed is learned from each clip as it goes (shared across replies).

Only used when the speaker can queue clips (the HUD speaker), so a Cast speaker never cuts itself off.
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import time
import wave
from typing import Any

from .. import measure
from ..brain import claims
from .tts import DELIVERY_TAG, without_delivery_tags

log = logging.getLogger(__name__)

BOUNDARY = re.compile(r"(?<=[.!?…])[\"')\]]*\s+|\n+")
CLAUSE = re.compile(r"(?<=[,;:])\s+|\s+[—–-]\s+")
FIRST_SPAN = 35     # the opening clip ends within this many characters past its minimum when it can
CLAUSE_MIN = 24     # a clause cut leaves at least this much in the clip (tiny clips cost ~0.7 s each to render)
CLAUSE_AFTER = 70   # this much text with no full stop yet: a clause end will do
MAX_CLIP = 260      # never render more than this at once
MARGIN = 0.25       # finish each render this long before the queued audio runs out
# A tool round on the local model is a second prefill before any words (2 s or more on this PC, Dec 16): when a tool
# starts and nothing has been said ACK_AFTER_S later, a short acknowledgment plays from a clip rendered once per voice.
ACK = "One moment."
ACK_AFTER_S = 0.3
_ACK_CLIPS: dict[tuple[int, str], Any] = {}  # (id(tts), its voice) -> its rendered ACK
CHARS_PER_S = 14.8  # speech rate at 1.2x, for clips whose length can't be read from the audio
THINK_DUCK_S = 6.0  # music down this long while the first words are written and rendered (each clip extends it)

# How long a render takes: OVERHEAD + PER_CHAR x characters. Learned as clips render, shared across replies.
# Starts at the int8 model's measured speed on the user's laptop; the full-size model is learned within a reply.
SPEED = {"overhead": 0.5, "per_char": 0.022}


def estimate(chars: int) -> float:
    return SPEED["overhead"] + SPEED["per_char"] * max(0, chars)


def first_window() -> tuple[int, int]:
    """How long the opening clip should be: its audio has to cover the render of a typical next sentence (about
    55 characters), so it follows the voice model and the machine: about 30 characters with the int8 model, 40
    with the full-size one, always between 20 and 60."""
    low = max(20, min(60, int(round((estimate(55) + MARGIN) * CHARS_PER_S))))
    return low, low + FIRST_SPAN


def learn(chars: int, seconds: float) -> None:
    if seconds < 0.05:  # no real voice renders that fast (a cached clip, or a test's stand-in): nothing to learn
        return
    if chars < 25:
        SPEED["overhead"] = round(0.8 * SPEED["overhead"] + 0.2 * max(0.1, seconds - SPEED["per_char"] * chars), 4)
    else:
        per = max(0.004, (seconds - SPEED["overhead"]) / chars)
        SPEED["per_char"] = round(0.75 * SPEED["per_char"] + 0.25 * per, 5)


def clip_seconds(audio: bytes | None, mime: str, text: str) -> float:
    """How long a clip plays: read from the WAV header, else estimated from its length."""
    if audio and "wav" in (mime or ""):
        try:
            with wave.open(io.BytesIO(audio), "rb") as w:
                return w.getnframes() / float(w.getframerate() or 1)
        except (wave.Error, EOFError):
            pass
    return len(text) / CHARS_PER_S


class SentenceSpeaker:
    def __init__(self, bus: Any, tts: Any, speakers: Any, room: str, session: str,
                 first_min: int | None = None, clock: Any = time.monotonic) -> None:
        self.bus = bus
        self.tts = tts
        self.speakers = speakers
        self.room = room
        self.session = session
        self.first_min = first_min
        self._now = clock
        self._buffer = ""
        self._closed = False
        self._more = asyncio.Event()
        self._worker: asyncio.Task[Any] | None = None
        self._unsub: Any = None
        self._unsub_stop: Any = None
        self._unsub_turn: Any = None
        # Take no text until this turn's own brain.turn_start (the pipeline sets it). An answer that was
        # stopped kept writing in the same session, holding the brain's lock, and the next turn's streamer, already
        # listening, spoke the stopped story before the new answer.
        self.await_turn = False
        self.turn_text: str | None = None  # ...and its own: three quick turns, and the middle one's start passed for it
        self._turn_started = False
        self._queued_until = 0.0  # when the audio handed to the speaker so far finishes playing
        self.chunks: list[str] = []
        self.timeline: list[dict[str, Any]] = []  # per clip: chars, render seconds, audio seconds, gap before it
        self.played = 0
        self.missed: list[str] = []  # sentences with no clip (the voice or the speaker failed): the pipeline says them
        self.cancelled = False
        self.volume = 1.0  # night voice: the pipeline lowers it after 10 PM
        # music on this PC (Spotify, out of the main speaker): prepare() and duck(seconds), handed in by the pipeline. It
        # goes down while Basil answers and back up once he's done; streamed answers never lowered it, so
        # replies competed with a song at full volume
        self.duck: Any = None
        self._duck_task: asyncio.Task[Any] | None = None
        # No claimed action without a tool result (Dec 7: "Opening a fresh Google Docs tab", and nothing had run). A
        # clip that says it did something waits, with everything after it, until a tool succeeds in this turn; if
        # none does, it's never spoken and Basil says so instead (brain/claims.py).
        self.backed = False
        self._ran: list[dict[str, Any]] = []  # this turn's tools and what each answered
        self.blocked = False
        self._held: list[str] = []
        self._proven = False  # the piece in hand was held and may be said now
        self._asked = False  # a question already spoken this turn: one at most (basil/voice/othervoice.py)
        self._told = False  # an answer already spoken this turn: no offer after it
        self._unsub_tool: Any = None
        self._unsub_call: Any = None
        self._ack = ""  # ACK while it waits to be spoken
        self._acked = False
        self._ack_task: asyncio.Task[Any] | None = None

    def start(self) -> "SentenceSpeaker":
        self._unsub = self.bus.subscribe("brain.text", self._on_text)
        self._unsub_stop = self.bus.subscribe("speaker.stop", self._on_stop)
        self._unsub_tool = self.bus.subscribe("brain.tool_end", self._on_tool)
        self._unsub_call = [self.bus.subscribe(t, self._on_tool_call) for t in ("brain.tool_call", "brain.tool_start")]
        if self.await_turn:
            self._unsub_turn = self.bus.subscribe("brain.turn_start", self._on_turn)
        loop = asyncio.get_running_loop()
        self._worker = loop.create_task(self._run(), name="sentence-speaker")
        if self.duck is not None:  # down while he thinks, so his first words aren't under the song
            self._duck_task = loop.create_task(self._music_down(THINK_DUCK_S), name="sentence-speaker-duck")
        return self

    async def _music_down(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.duck.prepare(), 1.5)
            await asyncio.wait_for(self.duck.duck(seconds), 1.5)
        except Exception:  # noqa: BLE001 - never in the way of Basil's voice
            log.debug("turning the music down for a spoken answer failed", exc_info=True)

    async def _music_until(self, seconds: float) -> None:
        """Keep the music down until everything handed over so far has played (``seconds`` from now)."""
        if self.duck is None:
            return
        try:
            if self._duck_task is not None and not self._duck_task.done():
                await asyncio.wait_for(asyncio.shield(self._duck_task), 1.5)
            await asyncio.wait_for(self.duck.duck(seconds), 1.0)
        except Exception:  # noqa: BLE001 - never in the way of Basil's voice
            log.debug("keeping the music down for a spoken answer failed", exc_info=True)

    def remaining(self) -> float:
        """Seconds until the audio handed over so far has finished playing (0 when it has)."""
        return max(0.0, self._queued_until - self._now())

    async def _on_stop(self, event: Any) -> None:
        room = (getattr(event, "data", None) or {}).get("room")
        if room and room != self.room:
            return  # The user stopped Basil at another mic: this answer (the tablet's, say) goes on
        self.cancelled = True  # barge-in: drop whatever is still to come
        self._more.set()

    async def _on_tool(self, event: Any) -> None:
        data = getattr(event, "data", None) or {}
        if data.get("session") == self.session and data.get("ok") and not self.cancelled:
            self._ran.append(data)
            self.backed = claims.backed(self._ran, self.turn_text or "")
            self._more.set()  # what was held back can be said now, in its place, if this proves it

    def _unproven(self, piece: str) -> bool:
        return claims.unbacked(without_delivery_tags(piece), self._ran, self.turn_text or "")

    async def _on_tool_call(self, event: Any) -> None:
        """A tool started with nothing said yet: if the words are still not coming ACK_AFTER_S later, say ACK."""
        data = getattr(event, "data", None) or {}
        if data.get("session") != self.session or self._acked or self.chunks or self.cancelled:
            return
        if self.await_turn and not self._turn_started:
            return
        self._acked = True  # once a turn
        # its own task: the bus waits for its handlers, and the tool mustn't wait for this
        self._ack_task = asyncio.get_running_loop().create_task(self._ack_later(), name="sentence-speaker-ack")

    async def _ack_later(self) -> None:
        await asyncio.sleep(ACK_AFTER_S)
        if not (self.chunks or self._buffer.strip() or self.cancelled or self._closed):
            self._ack = ACK
            self._more.set()

    async def _on_turn(self, event: Any) -> None:
        data = getattr(event, "data", None) or {}
        if data.get("session") == self.session:
            self._turn_started = self.turn_text is None or data.get("text", self.turn_text) == self.turn_text

    async def _on_text(self, event: Any) -> None:
        if event.data.get("session") != self.session or self.cancelled:
            return
        if self.await_turn and not self._turn_started:
            return  # an earlier turn in this session, still writing
        # "voice" is the same words with their delivery cues ("[amused]"), when the brain wrote any (engine.py)
        self.feed(str(event.data.get("voice", event.data.get("delta", ""))))

    def feed(self, text: str) -> None:
        self._buffer += text
        self._more.set()

    # ------------------------------------------------------------------ cutting
    def _budget(self) -> float:
        """Seconds of render time available before the queued audio runs out."""
        return max(0.0, self._queued_until - self._now() - MARGIN)

    def _clause_cut(self, text: str, budget: float, need: int) -> int:
        cuts = [m.end() for m in CLAUSE.finditer(text) if m.start() >= max(need, CLAUSE_MIN) and m.end() < len(text) - 8]
        if not cuts:
            return 0
        best = cuts[0]
        for c in cuts[1:]:
            if estimate(c) <= budget:
                best = c
            else:
                break
        return best

    def _first_cut(self, buf: str) -> int:
        """The opening clip: long enough to cover the next render, short enough that the first words come soon."""
        low, high = (self.first_min, self.first_min + FIRST_SPAN) if self.first_min else first_window()
        sentences = list(BOUNDARY.finditer(buf))
        for m in sentences:  # a sentence ending in the sweet spot
            if low <= m.start() <= high:
                return m.end()
        for m in CLAUSE.finditer(buf):  # else a clause ending there (a long opener, or a short one and the next words)
            if low <= m.start() <= high and m.end() < len(buf):
                return m.end()
        if self._closed and len(buf.strip()) <= high + 30:
            return len(buf)  # a short reply goes out whole: one clip, no seams
        if len(buf) <= high and not self._closed:
            return 0  # wait: the sweet spot may still come
        for m in sentences:  # past it: a short first sentence on its own (a brief, natural pause after it)
            if m.start() >= 12:
                return m.end()
        if self._closed:
            return len(buf)
        clause = next((m.end() for m in CLAUSE.finditer(buf) if m.start() >= CLAUSE_MIN), 0)
        if clause:
            return clause
        return (buf.rfind(" ", 0, MAX_CLIP) + 1 or MAX_CLIP) if len(buf) >= MAX_CLIP else 0

    def take(self) -> str:
        """The next clip to render, or "" to wait for more text."""
        buf = self._buffer
        if not buf.strip():
            return ""
        if not self.chunks:
            cut = self._first_cut(buf)
        else:
            ends = [m.end() for m in BOUNDARY.finditer(buf)]
            if self._closed:
                ends.append(len(buf))
            ends = sorted(set(e for e in ends if e <= MAX_CLIP)) or ends[:1]
            budget = self._budget()
            cut = 0
            if ends:
                cut = ends[0]
                for e in ends[1:]:  # as many whole sentences as will render before the queue runs dry
                    if estimate(len(buf[:e].strip())) <= budget:
                        cut = e
                    else:
                        break
                if estimate(cut) > budget + 1.0 and cut > CLAUSE_AFTER:
                    # a long sentence with little queued: speak up to a clause so the queue doesn't run dry
                    cut = self._clause_cut(buf[:cut], budget, 1) or cut
            elif len(buf) >= CLAUSE_AFTER:
                cut = self._clause_cut(buf, budget, 1)
                if not cut and len(buf) >= MAX_CLIP:
                    cut = buf.rfind(" ", 0, MAX_CLIP) + 1 or MAX_CLIP
        if not cut:
            return ""
        piece, self._buffer = buf[:cut].strip(), buf[cut:]
        return piece

    # ------------------------------------------------------------------ speaking
    async def _next(self) -> str | None:
        while True:
            if self.cancelled:
                return None
            if self._ack and not self.chunks:
                self._ack = ""
                return ACK
            if self._held and not self._unproven(self._held[0]):
                self._proven = True
                return self._held.pop(0)
            piece = self.take()
            if piece:
                return piece
            if self._closed:
                return None
            self._more.clear()
            await self._more.wait()

    async def _run(self) -> None:
        while True:
            piece = await self._next()
            if piece is None:
                return
            proven, self._proven = self._proven, False
            if not proven and (self._held or self._unproven(piece)):
                self._held.append(piece)  # a claim with nothing behind it yet: wait for a tool (or the end)
                continue
            piece = self._one_question(piece)
            if piece:
                await self._speak(piece)

    def _one_question(self, piece: str) -> str:
        """``piece`` without a second question, or an offer after a tool did the job; "" when nothing is left."""
        from . import othervoice

        kept = []
        for sentence in re.split(r"(?<=[.!?])\s+", piece):
            plain = without_delivery_tags(sentence)
            if othervoice.extra_ask(plain, self._asked, self.backed or self._told):
                self._asked = True
                continue
            self._asked = self._asked or plain.rstrip().endswith("?")
            self._told = self._told or (bool(plain.strip()) and not plain.rstrip().endswith("?"))
            kept.append(sentence)
        return " ".join(kept).strip()

    async def _speak(self, piece: str) -> None:
        from .pipeline import CURRENT_CLIENT

        # a delivery cue ("[amused]") is for the voice alone: what Basil is "saying" (the echo guards, the log)
        # is the words. A cut that left a cue on its own waits for the sentence it belongs to.
        piece = getattr(self, "_cue", "") + piece
        plain = without_delivery_tags(piece)
        if not plain:
            self._cue = piece.strip() + " "
            return
        self._cue = ""
        if plain != " ".join(piece.split()):
            log.info("voice: delivery cue %s", ", ".join(c.strip() for c in DELIVERY_TAG.findall(piece)))
        self.chunks.append(plain)
        try:
            started = self._now()
            key = (id(self.tts), f"{getattr(self.tts, 'name', '')}:{getattr(self.tts, 'voice', '')}")
            cached = _ACK_CLIPS.get(key) if piece == ACK else None
            speech = cached or await self.tts.render(piece)
            if piece == ACK and cached is None and speech.audio is not None:
                _ACK_CLIPS[key] = speech
            took = self._now() - started
            if speech.audio is None or self.cancelled:
                if not self.cancelled:
                    self.missed.append(plain)
                return
            if cached is None:
                learn(len(piece), took)
            seconds = clip_seconds(speech.audio, speech.mime, speech.text)
            now = self._now()
            gap = max(0.0, now - self._queued_until) if self.played else 0.0
            measure.mark(audible=True)
            await self.speakers.speak(self.room, speech.text, speech.audio, speech.mime, queue=True,
                                      client=CURRENT_CLIENT.get(),
                                      **({"volume": self.volume} if self.volume < 1 else {}))
            self._queued_until = max(now, self._queued_until) + seconds
            self.played += 1
            await self._music_until(self._queued_until - now)
            self.timeline.append({"chars": len(piece), "render_s": round(took, 2), "audio_s": round(seconds, 2),
                                  "gap_s": round(gap, 2)})
        except Exception:  # noqa: BLE001
            log.exception("speaking a clip failed")
            if not self.cancelled:
                self.missed.append(plain)

    async def finish(self) -> None:
        """No more text is coming: speak what's left and wait until every clip has been handed over."""
        if self._unsub is not None:
            self._unsub()
            self._unsub_stop()
            if self._unsub_tool is not None:
                self._unsub_tool()
                self._unsub_tool = None
            for unsub in self._unsub_call or ():
                unsub()
            self._unsub_call = None
            if self._unsub_turn is not None:
                self._unsub_turn()
                self._unsub_turn = None
            self._unsub = None
        self._closed = True
        self._more.set()
        if self._worker is not None:
            await self._worker
        if self._held and not self.cancelled:
            # the turn is over and no tool worked: the claim (and what came after it) is never said
            self.blocked = True
            said = " ".join(without_delivery_tags(p) for p in self._held)
            claims.log_blocked(said, "streamed")
            self._held.clear()
            await self._speak(claims.correction(said, self._ran, self.turn_text or ""))
        self._held.clear()
        if self.timeline:
            gaps = [c["gap_s"] for c in self.timeline[1:]]
            log.info("spoke %d clips, first %.1fs to render, longest gap %.1fs", len(self.timeline),
                     self.timeline[0]["render_s"], max(gaps) if gaps else 0.0)
