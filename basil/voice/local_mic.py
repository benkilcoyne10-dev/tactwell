"""Always-listening microphone on the PC (BASIL_LOCAL_MIC=true).

Audio is segmented with the energy VAD, each utterance is transcribed, and only ones that
start with the wake word (or follow within a few seconds of a reply) reach the brain.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import numpy as np

from .audio import EnergyVAD, pcm_to_wav
from .pipeline import listening_dip

log = logging.getLogger(__name__)


def session_on_screen() -> bool:
    """Is this Windows session on DUMMY's own screen? One that's been moved off it (another sign-in, a Remote Desktop
    session that ended) has no sound devices, and one in use over Remote Desktop has only the remote client's (Nov 29,
    10:27: The user on his phone, and three reopens failed with "Error querying device -1"), so reopening the mic would only
    fail. Windows calls a Remote Desktop session "active" too, so it's asked whether the session is remote as well.
    Anywhere else, or if Windows won't say: yes."""
    try:
        import ctypes
        from ctypes import wintypes

        wts = ctypes.WinDLL("wtsapi32")  # type: ignore[attr-defined]
        query = wts.WTSQuerySessionInformationW
        query.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
                          ctypes.POINTER(wintypes.DWORD)]
        query.restype = wintypes.BOOL

        def ask(info: int) -> int | None:
            """This server, this session, one WTS_INFO_CLASS: its first byte (a BOOL) or int (an enum)."""
            buf, size = ctypes.c_void_p(), wintypes.DWORD()
            if not query(None, 0xFFFFFFFF, info, ctypes.byref(buf), ctypes.byref(size)) or not buf.value:
                return None
            try:
                if size.value >= 4:
                    return int(ctypes.cast(buf, ctypes.POINTER(ctypes.c_int)).contents.value)
                return int(ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)).contents.value)
            finally:
                wts.WTSFreeMemory(buf)

        state = ask(8)  # WTSConnectState
        if state is None:
            return True
        if state != 0:  # not WTSActive: moved off the screen
            return False
        remote = ask(29)  # WTSIsRemoteSession
        if remote is None:
            remote = int(ctypes.windll.user32.GetSystemMetrics(0x1000))  # type: ignore[attr-defined]  # SM_REMOTESESSION
        return not remote
    except Exception:  # noqa: BLE001 - not Windows, or Windows won't say
        return True


def reread_sound_devices(sd: Any) -> None:
    """PortAudio lists Windows' sound devices once, when it starts: restart it so a session that came back to the
    screen gets the devices as they are now. Basil's speaker streams close first; his next sentence opens a new one."""
    from ..hal.simulator import close_standing_streams

    close_standing_streams()
    terminate, initialize = getattr(sd, "_terminate", None), getattr(sd, "_initialize", None)
    if callable(terminate) and callable(initialize):
        terminate()
        initialize()


def windows_outputs() -> list[str] | None:
    """Windows' speakers right now, in its own (MME) order; None when Windows won't say."""
    try:
        import ctypes
        from ctypes import wintypes

        class Caps(ctypes.Structure):
            _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                        ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                        ("wReserved1", wintypes.WORD), ("dwSupport", wintypes.DWORD)]

        winmm = ctypes.windll.winmm  # type: ignore[attr-defined]
        winmm.waveOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(Caps), wintypes.UINT]
        names = []
        for i in range(int(winmm.waveOutGetNumDevs())):
            caps = Caps()
            if winmm.waveOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                return None  # the list moved under us: look again next time
            names.append(str(caps.szPname))
        return names
    except Exception:  # noqa: BLE001 - not Windows
        return None


def outputs_shifted(sd: Any) -> list[str] | None:
    """Windows' speaker list when it's no longer the one PortAudio read at its start, else None. PortAudio opens an
    MME speaker by its place in that list, so once a speaker comes or goes a name plays on its neighbour (Nov 29,
    1:26 PM: "Speakers (EMEET" opened the EMEET's Bluetooth "Headphones", which had connected after the list was
    read; the LG's sound comes and goes with every display sleep)."""
    if getattr(sd, "__name__", "") != "sounddevice":
        return None  # a test's fake
    try:
        mme = next((i for i, a in enumerate(sd.query_hostapis()) if str(a.get("name", "")) == "MME"), None)
        if mme is None:
            return None
        read = [str(d.get("name", "")) for d in sd.query_devices()
                if d.get("hostapi") == mme and d.get("max_output_channels", 0) > 0
                and not str(d.get("name", "")).startswith("Microsoft Sound Mapper")]
    except Exception:  # noqa: BLE001 - PortAudio mid-restart
        return None
    now = windows_outputs()
    return now if now is not None and now != read else None


def keep_clip(folder: Any, wav: bytes, info: dict[str, Any], keep: int) -> None:
    """Write one clip and its line in index.jsonl, then drop the oldest clips past ``keep`` (runs off the event loop)."""
    import json
    from pathlib import Path

    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = str(info.get("at", "")).replace(":", "").replace("-", "").replace(".", "-").replace("T", "-")
        name = f"{stamp}_{info.get('kind', 'clip')}.wav"
        (folder / name).write_bytes(wav)
        with (folder / "index.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({**info, "file": name}) + "\n")
        clips = sorted(folder.glob("*.wav"))
        for old in clips[:max(0, len(clips) - keep)]:
            old.unlink(missing_ok=True)
        index = folder / "index.jsonl"
        if index.stat().st_size > 400_000:  # the index keeps its newest lines too
            lines = index.read_text(encoding="utf-8").splitlines()[-keep * 4:]
            index.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        log.debug("keeping a mic clip failed", exc_info=True)


class LocalMicListener:
    def __init__(self, pipeline: Any, room: str = "living_room", rate: int = 16000,
                 vad: EnergyVAD | None = None, sd_module: Any = None, wake_gate: Any = None) -> None:
        self.pipeline = pipeline
        self.room = room
        self.rate = rate
        self.vad = vad or EnergyVAD(rate=rate, pre_roll_ms=450)
        self.wake_gate = wake_gate  # optional openWakeWord model: transcribe only after it fires
        self._sd = sd_module
        self._queue: asyncio.Queue[np.ndarray] = asyncio.Queue()
        self._stream: Any = None
        self._task: asyncio.Task[Any] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _callback(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        self._heard_at = time.monotonic()
        if status:
            log.debug("mic status: %s", status)
        chunk = np.asarray(indata, dtype=np.float32).reshape(-1).copy()
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, chunk)

    def _basil_talking(self, seconds: float = 0.0) -> bool:
        """This stretch of audio (the last ``seconds``) overlaps Basil's own voice from this PC's speaker (the
        Edifier): the mic (the EMEET, which can't cancel a speaker it isn't driving) hears it, and in the follow-up
        window it would pass for the user talking. Nov 28: checked only at the end of a clip, it let his reply through
        (a clip ends 0.7 s after the talking does) and he answered himself three times."""
        speakers = getattr(self.pipeline, "speakers", None)
        now = time.monotonic()
        until = getattr(speakers, "busy_until", 0.0)
        if isinstance(until, (int, float)) and now - seconds < until + self.ECHO_TAIL_S:
            return True
        # Basil on the EMEET itself, whose echo cancelling keeps him out of its own mic: only a sound that ended while
        # he was still talking is his. Nov 28: everything that overlapped his "Yes?" was dropped, so a question
        # started a beat early never reached him.
        conv = getattr(speakers, "conv_until", 0.0)
        since = getattr(speakers, "conv_since", 0.0)
        if not isinstance(since, (int, float)):
            since = 0.0
        # a sound that began after he started talking and ended before he stopped; the user's question that began first
        # (or ran past him) is the user's
        return isinstance(conv, (int, float)) and now < conv and now - seconds >= since - 0.2

    # Barge-in (Nov 29, the user: a "hey basil" while Basil is talking should stop him and listen). At 10:24 six stretches
    # of the user talking over Basil, 26 s in all, and two "hey basil"s were dropped as "his own voice". The EMEET's echo
    # cancelling keeps Basil out of its own mic (nothing was picked up during his answers when the user was quiet), so a
    # voice heard while he talks there is someone else's: The user.
    BARGE_IN_S = 0.6  # The user talking this long over Basil on the EMEET stops him...
    SETTLE_S = 0.5    # ...if he started at least this long after Basil did (the echo canceller settles meanwhile)
    _speech_began = 0.0  # when the VAD's current stretch of speech began; 0 when nobody is talking

    def _over_basil(self) -> bool:
        """Basil is saying something on the EMEET right now (words, not the wake tone: Vosk reports one "hey basil" on
        several chunks, and each would cut the tone short), and on no speaker the EMEET can't cancel (the Edifier)."""
        speakers = getattr(self.pipeline, "speakers", None)
        now = time.monotonic()
        conv, busy = getattr(speakers, "conv_until", 0.0), getattr(speakers, "busy_until", 0.0)
        if not isinstance(conv, (int, float)) or now >= conv or not (getattr(speakers, "conv_texts", None) or []):
            return False
        if not self._on_preferred():
            return False  # the EMEET is unplugged: no echo cancelling between Basil's voice and this mic
        return not (isinstance(busy, (int, float)) and now < busy + self.ECHO_TAIL_S)

    def _talked_over(self, seconds: float) -> str:
        """This utterance (the last ``seconds``) was someone talking over Basil on the EMEET, whose echo cancelling
        keeps his own voice out: "hey basil" when Vosk heard the wake in it, "talk" for a long enough stretch without
        one, "" otherwise. Not as he starts (the canceller settling), not while the Edifier plays (no cancelling for
        it), and with music near this mic only a "hey basil": sung vocals get through the EMEET's noise filter (the
        review of Nov 29: a song could cut him off mid-answer)."""
        if not self._over_basil():
            return ""
        since = getattr(getattr(self.pipeline, "speakers", None), "conv_since", 0.0)
        since = since if isinstance(since, (int, float)) else 0.0
        if time.monotonic() - seconds - since < self.SETTLE_S:
            return ""
        if self.wake_gate is not None and self.wake_gate.armed():
            return "hey basil"
        if seconds >= self.BARGE_IN_S and not self._music_near():
            return "talk"
        return ""

    def _talking_since(self) -> float:
        """When Basil's current stretch of talking on the EMEET began (0 if unknown)."""
        since = getattr(getattr(self.pipeline, "speakers", None), "conv_since", 0.0)
        return float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else 0.0

    def _says_his_name(self) -> bool:
        """What Basil is saying right now has "Basil" in it: a "hey basil" heard over it may be his own, leaking past the
        echo canceller ("say hey Basil when you need me"), so it doesn't stop him."""
        speakers = getattr(self.pipeline, "speakers", None)
        return any("basil" in str(t).lower() for t in (getattr(speakers, "conv_texts", None) or []))

    async def _barge_in(self, why: str, listen: bool = False, wake: bool = False) -> None:
        """The user talked over Basil: he stops mid-sentence (the rest of his answer is dropped) and listens. ``listen``: no
        wake word, so the follow-up window opens for what the user is saying (it's still checked for who it was meant for)."""
        interrupt = getattr(self.pipeline, "interrupt", None)
        if not callable(interrupt):
            return
        log.info("pc mic: %s over Basil: he stops and listens", why)
        mark = getattr(self.pipeline, "wake_cut", None)
        if wake and callable(mark):
            mark(self.room)  # the clip that follows is that wake or stop, never a "yes" to a call or text
        awake = getattr(self.pipeline, "_awake_until", None)
        if listen and isinstance(awake, dict):
            now = getattr(self.pipeline, "_time", time.time)()
            follow = float(getattr(self.pipeline, "follow_up_s", 8.0) or 8.0)
            awake[self.room] = max(float(awake.get(self.room, 0.0) or 0.0), now + follow)
        try:
            await interrupt(self.room)
        except Exception:  # noqa: BLE001 - never in the way of listening
            log.exception("stopping Basil for a barge-in failed")

    WAKE_AGAIN_S = 3.0  # Vosk reports one "hey basil" on several chunks: a fire this soon after the last is the same one
    WAKE_LEAD_S = 1.8   # the phrase began at most this long before Vosk's first chunk on it (it speaks up at "hey ba-")
    # ...and the question is over this long after it: with a loud song by the desk the clip never ends on its own (the VAD
    # hears no gap) and ran 10-13 s, the user's words buried in lyrics (Nov 29, 14:57-15:01)
    WAKE_TAIL_S = 8.0
    _woke_at = 0.0      # Vosk's first chunk on the latest "hey basil"
    _woke_sure = False  # ...and whether Vosk finished that one at a speaking voice
    _fired_at = 0.0     # its latest chunk: Vosk keeps reporting a phrase it still holds
    _confirmed_at = 0.0  # when Parakeet last heard "hey basil" in the lookback (_check_wake)
    _stopped_at = 0.0

    def _stop_for_wake(self) -> None:
        """A "hey basil" Vosk finished over Basil: he stops, the tone says the user was heard, and a song in this room goes
        down for what the user says next. The utterance itself still goes in as usual once it ends."""
        now = time.monotonic()
        if self._loop is None or now - self._stopped_at < self.CHECK_EVERY_S:
            return
        if self._talking_since() >= self._woke_at:
            # he began after this "hey basil" did: it's his answer to it ("Yes?"), and Vosk's finished word on the
            # phrase came late, after the turn had already been sent (the replay of the user's test, Nov 29)
            return
        self._stopped_at = now

        async def go() -> None:
            # listening afterwards: what the user says next is judged for who it was for, not dropped for a garbled name
            await self._barge_in('"hey basil" (finished)', listen=True, wake=True)
            self._chime()  # after the stop, so it isn't cut off with his answer

        self._loop.create_task(go())
        if self._music_near():
            self._music_down("finished, over Basil")

    _gate_pool: Any = None

    async def _gate_feed(self, chunk: np.ndarray) -> bool:
        """Vosk hears the chunk on its own thread, one chunk at a time and in order. On the event loop, its
        AcceptWaveform held up everything else for 90-380 ms whenever it finished a phrase (the loop watchdog, Nov 29,
        22:58 to 00:02: 11 of the pauses over 80 ms; the music downstairs and every answer wait on that loop)."""
        if self._gate_pool is None:
            from concurrent.futures import ThreadPoolExecutor

            self._gate_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wake-gate")
        return bool(await asyncio.get_running_loop().run_in_executor(self._gate_pool, self.wake_gate.feed, chunk))

    _sure_at = 0.0  # when Vosk last finished "hey basil" at a speaking voice (not over Basil)
    _sent_at = 0.0  # when a clip last went to the pipeline
    LATE_WAKE_S = 8.0  # a question begun this soon after a late-finished "hey basil" is taken (checked)

    PENDING_AFTER_S = 0.5  # a wake begun this long after his answer was started is a new one, not the question's own

    def _answer_pending(self) -> bool:
        """An answer for this room is still being worked out or spoken, and the latest "hey basil" began after it was
        started. Vosk can finish the question's own "hey basil" a beat after the turn went in (the replay of the user's
        test, Nov 29): that one must not cancel the answer it asked for."""
        since_fn = getattr(self.pipeline, "answering_since", None)
        if not callable(since_fn):
            return False
        try:
            since = float(since_fn(self.room) or 0.0)
        except Exception:  # noqa: BLE001 - never in the way of listening
            return False
        return bool(since) and self._woke_at - since >= self.PENDING_AFTER_S

    async def _stop_while_thinking(self, utterance: np.ndarray) -> str:
        """Basil is still working out an answer (nothing on the speaker yet) and Vosk heard no "hey basil" in this clip:
        it's heard anyway, and "hey basil" or a stop word in it stops the answer before its first word. Nov 29, 21:09:
        the stand-in's "Hey Basil, stop" set off no Vosk wake, was skipped unheard, and the whole story played. Other
        talk is left alone (skipped as before), so room talk doesn't cancel an answer. Returns "stop" (stopped, nothing
        more), "ask" (stopped; "hey basil" with a new question in it, to be sent) or ""."""
        since_fn = getattr(self.pipeline, "answering_since", None)
        stt = getattr(self.pipeline, "stt", None)
        if not callable(since_fn) or stt is None:
            return ""
        try:
            since = float(since_fn(self.room) or 0.0)
        except Exception:  # noqa: BLE001
            return ""
        began = time.monotonic() - len(utterance) / self.rate
        if not since or began - since < self.PENDING_AFTER_S or len(utterance) / self.rate > self.STOP_CLIP_MAX_S:
            return ""
        try:
            text = str(await asyncio.wait_for(stt.transcribe(pcm_to_wav(utterance, self.rate)), 3.0) or "")
        except Exception:  # noqa: BLE001 - can't tell: the answer goes on
            return ""
        from .pipeline import stop_now

        wake = getattr(self.pipeline, "wake", None)
        named = bool(wake is not None and wake.match(text)[0])
        stop = stop_now(text)
        if not (named or stop):
            return ""
        log.info("pc mic: %r while Basil was still thinking: he stops", text[:60])
        await self._barge_in("a stop (no Vosk wake)", listen=not stop, wake=True)
        self._chime()
        return "stop" if stop else "ask"

    YES_CLIP_MAX_S = 2.5  # "yes", "Basil, yes", "no": short; a longer clip over Basil isn't checked for one

    async def _yes_over_basil(self, utterance: np.ndarray, loudest: float) -> dict[str, Any] | None:
        """A call or text is waiting for the user's yes at this station and he says "yes" or "no" over Basil's prompt (or
        the music): it counts the moment he says it, Basil stops, and it goes in. The user, Nov 30 09:35: three "yes"es over
        the prompt were skipped as Basil's own voice. Only a bare yes/no at a speaking voice counts: any other words
        are skipped as before, so his own audio or a song can't confirm anything (and the prompt doesn't say "yes")."""
        awaiting = getattr(self.pipeline, "awaiting_yes", None)
        stt = getattr(self.pipeline, "stt", None)
        if not callable(awaiting) or stt is None or awaiting(self.room) is None:
            return None
        if len(utterance) / self.rate > self.YES_CLIP_MAX_S or loudest < getattr(self.vad, "start_rms", 0.02):
            return None
        try:
            text = str(await asyncio.wait_for(stt.transcribe(pcm_to_wav(utterance, self.rate)), 3.0) or "")
        except Exception:  # noqa: BLE001 - can't tell: skipped as before
            return None
        from .pipeline import bare_answer

        if not bare_answer(text):
            return None
        log.info("pc mic: %r over Basil with a call or text waiting: he stops and takes it", text[:30])
        await self._barge_in(f"{text.strip()!r} (a call or text was waiting)")
        return await self._send(utterance, False, False)

    STOP_CLIP_MAX_S = 4.0  # "Hey Basil, stop" is short; longer talk while he thinks isn't heard for a stop

    def _just_cut_off(self) -> bool:
        fn = getattr(self.pipeline, "just_cut_off", None)
        try:
            return bool(fn(self.room)) if callable(fn) else False
        except Exception:  # noqa: BLE001
            return False

    WAKE_INSIDE_S = 0.6  # Vosk's first word on "hey basil" this far into an utterance: the phrase is in it

    def _wake_inside(self, utterance: np.ndarray) -> bool:
        """Vosk spoke up on "hey basil" inside this utterance, not before it began (a "Hey Basil," held over, then the
        question)."""
        if not self._woke_at:
            return False
        return self._woke_at - (time.monotonic() - len(utterance) / self.rate) >= self.WAKE_INSIDE_S

    def _from_the_wake(self, utterance: np.ndarray) -> np.ndarray:
        """The utterance from just before "hey basil" on. Nov 29, 14:11: a second and a half of song ahead of the user's
        "Hey Basil." and Parakeet heard nothing at all in the clip; cut there, it heard "Hey Basil." A wake that came
        before this utterance began (the gate a beat behind a piece held over) cuts nothing."""
        if not self._woke_at:
            return utterance
        seconds = len(utterance) / self.rate
        began = time.monotonic() - seconds
        lead = self._woke_at - began - self.WAKE_LEAD_S
        end = self._woke_at - began + self.WAKE_TAIL_S  # ...and the song that runs on after the question (15:01)
        if lead < 0.3 and end > seconds - 0.5:
            return utterance
        lead, end = max(0.0, lead if lead >= 0.3 else 0.0), min(seconds, end)
        log.info("pc mic: kept %.1f-%.1f s of %.1f s of sound around \"hey basil\"", lead, end, seconds)
        return utterance[int(lead * self.rate):int(end * self.rate)]

    ECHO_TAIL_S = 0.8
    # "Hey Basil, what time is it?" can arrive as two utterances split at the comma, and the gate may only fire
    # after the first has gone by (Nov 28: the PC heard just "what time is it?" and stayed quiet). A piece the
    # gate skipped is kept, and joined to the next one when that starts within this long after it ended.
    JOIN_GAP_S = 1.5
    _held: tuple[float, np.ndarray] | None = None

    LEVELS_EVERY_S = 60.0
    _levels_at = 0.0
    _quietest = 1.0
    _loudest = 0.0

    def _levels(self, chunk: np.ndarray) -> None:
        """Once a minute, a line with the mic's quietest and loudest 100 ms, to tune the speech line against."""
        level = float(np.sqrt(np.mean(np.square(chunk)))) if len(chunk) else 0.0
        self._quietest, self._loudest = min(self._quietest, level), max(self._loudest, level)
        now = time.monotonic()
        if not self._levels_at:
            self._levels_at = now
        elif now - self._levels_at >= self.LEVELS_EVERY_S:
            log.info("pc mic levels: quietest %.4f, loudest %.4f in the last minute (speech starts at %.3f)",
                     self._quietest, self._loudest, getattr(self.vad, "start_rms", 0.0))
            self._levels_at, self._quietest, self._loudest = now, 1.0, 0.0

    DUCK_FOR_S = 8.0     # music down this long after "hey basil" (Basil's own answer keeps it down after that)
    DUCK_EVERY_S = 10.0  # at most one dip per wake
    _ducked_at = 0.0
    # The user, Nov 29, 11:08: "basil keeps turning my music down with whatever it's doing and I'm not talking to it. I
    # just want to listen to music man". Six times from 10:29 to 10:36 a song set off Vosk's "hey basil", the music
    # dropped to a tenth for 8 s, and then the words had no wake word in them. Now the last couple of seconds go
    # through Parakeet first (~0.15 s): the music moves only if "hey basil" is really in them.
    LOOKBACK_S = 2.0
    CHECK_AFTER_S = 0.7  # Vosk speaks up at "hey ba-": wait for the rest of the phrase before checking it
    CHECK_EVERY_S = 4.0  # Vosk reports one "hey basil" on several chunks in a row: checked once
    _checked_at = 0.0
    _lookback: Any = None  # the last LOOKBACK_S of audio, chunk by chunk

    def _check_wake(self, why: str, chime: bool = False) -> None:
        """A wake from Vosk is a guess (a song's "hey baby", someone across the room). 0.7 s later the last couple of
        seconds go through Parakeet, and only a real "hey basil" stops Basil mid-answer (barge-in) and turns the music
        down. Nothing else moves either one. ``chime``: the "I heard you" tone waits for this check too (Nov 29, 13:59:
        a line of a song set off Vosk and the tone played on the EMEET before the check found no "hey basil")."""
        stt = getattr(self.pipeline, "stt", None)
        now = time.monotonic()
        if stt is None or self._loop is None or not self._lookback or now - self._checked_at < self.CHECK_EVERY_S:
            return
        duck = getattr(self.pipeline, "duck", None)
        music = duck is not None and self._music_near() and now - self._ducked_at >= self.DUCK_EVERY_S
        if not music and not chime and not self._over_basil() and not self._answer_pending():
            return  # nothing to stop, no music to move, no tone waiting: the turn itself checks its words
        self._checked_at = now

        async def go() -> None:
            from .turns import wake_phrase

            await asyncio.sleep(self.CHECK_AFTER_S)
            clip = np.concatenate(list(self._lookback))  # the phrase, whole, by now
            try:
                text = await asyncio.wait_for(stt.transcribe(pcm_to_wav(clip, self.rate)), 3.0)
            except Exception:  # noqa: BLE001 - can't tell: Basil and the music stay as they are
                log.debug("checking a wake failed", exc_info=True)
                return
            wake = getattr(self.pipeline, "wake", None)
            if not (wake_phrase(text) or (wake is not None and wake.match(text)[0])):
                log.info("pc mic: \"hey basil\" (%s) isn't in what was said: Basil and the music stay as they are", why)
                return
            self._confirmed_at = time.monotonic()
            # only what he was already saying when the user spoke: not his answer to this very wake (a "Yes?" begun since)
            if self._over_basil() and not self._says_his_name() and self._talking_since() < min(now, self._woke_at or now):
                await self._barge_in('"hey basil"', wake=True)  # he stops; what the user says is a new turn
            elif self._answer_pending():
                await self._barge_in('"hey basil" (while he was thinking)', listen=True, wake=True)
            if chime:
                self._chime()  # after the stop: the tone isn't cut off with the answer
            if music:
                self._music_down(why)

        self._loop.create_task(go())

    def _song_on(self) -> bool:
        """A song playing on DUMMY right now (Spotify, as last seen): a "hey basil" Vosk finished can still be a lyric."""
        playing = getattr(self.pipeline, "song_playing", None)
        try:
            return bool(callable(playing) and playing())
        except Exception:  # noqa: BLE001 - no music info: as before
            return False

    def _music_down(self, why: str) -> None:
        """"Hey Basil" with Spotify on the Edifier: the music drops the moment he's heard, the way a smart speaker
        does it, so the question that follows comes through clean and the end of it is heard (Nov 28: lyrics kept
        every recording going and Whisper missed the wake word under them). Back up on its own if nothing follows."""
        duck = getattr(self.pipeline, "duck", None)
        now = time.monotonic()
        if duck is None or now - self._ducked_at < self.DUCK_EVERY_S or self._loop is None or not self._music_near():
            return
        self._ducked_at = now
        log.info("pc mic: \"hey basil\" (%s): music down", why)

        async def go() -> None:
            try:
                await asyncio.wait_for(duck.prepare(), 1.5)
                await asyncio.wait_for(listening_dip(duck)(self.DUCK_FOR_S), 1.5)  # a tenth: his question is next
            except Exception:  # noqa: BLE001 - never in the way of listening
                log.debug("turning the music down for a wake failed", exc_info=True)

        self._loop.create_task(go())

    def _music_near(self) -> bool:
        """Is the Edifier in this mic's room (Basil → Settings, "Edifier's room")? If not, its song plays on."""
        near = getattr(self.pipeline, "music_near_station", None)
        return True if not callable(near) else bool(near(self.STATION))

    _was_speaking = False  # the VAD's state on the last chunk: an answer starting is the moment it turns on

    def _in_conversation(self) -> bool:
        """Basil is waiting on the user: the question after a bare "Hey Basil", or the follow-up window after an answer."""
        now = getattr(self.pipeline, "_time", time.time)()
        awake = getattr(self.pipeline, "_awake_until", {})
        return bool(self._awaiting) or (isinstance(awake, dict) and awake.get(self.room, 0) > now)

    def _basil_asked(self) -> bool:
        """Basil is waiting for the user's answer: the question after a bare "Hey Basil.", after his "Yes?", or after a reply
        of his that asked something, inside its window. Just any talk after an answer isn't that (the music stays): Nov
        29, someone else talking right after Basil answered dipped the song for 8 s."""
        if self._awaiting:
            return True
        now = getattr(self.pipeline, "_time", time.time)()
        awake = getattr(self.pipeline, "_awake_until", {})
        if not (isinstance(awake, dict) and awake.get(self.room, 0) > now):
            return False
        invited, last = getattr(self.pipeline, "_invited", {}), getattr(self.pipeline, "_last_reply", {})
        if isinstance(invited, dict) and invited.get(self.room, 0) > now:
            return True
        return isinstance(last, dict) and str(last.get(self.room, "")).rstrip().endswith("?")

    def _music_hold(self) -> None:
        """The user started talking inside a conversation with Spotify on the Edifier: the music stays down while he talks,
        so Whisper hears him rather than the song (Nov 29: an answer heard over the music came out as "Let's skid claw
        to work"). Unlike the wake's dip there's no limit on how often: each answer keeps it down."""
        duck = getattr(self.pipeline, "duck", None)
        if duck is None or self._loop is None or not self._music_near():
            return

        async def go() -> None:
            try:
                await asyncio.wait_for(duck.prepare(), 1.5)
                await asyncio.wait_for(listening_dip(duck)(self.DUCK_FOR_S), 1.5)
            except Exception:  # noqa: BLE001 - never in the way of listening
                log.debug("keeping the music down while the user answers failed", exc_info=True)

        self._loop.create_task(go())

    CHIME_EVERY_S = 4.0  # one tone per wake: Vosk reports the same phrase on several chunks in a row
    _chimed_at = 0.0

    def _chime(self) -> None:
        """The tone that says "I heard you" on the PC's EMEET, once per wake (the speakers do the playing)."""
        speakers = getattr(self.pipeline, "speakers", None)
        chime = getattr(speakers, "chime", None)
        now = time.monotonic()
        if not callable(chime) or now - self._chimed_at < self.CHIME_EVERY_S:
            return
        self._chimed_at = now
        try:
            chime()
        except Exception:  # noqa: BLE001 - never in the way of listening
            log.debug("the wake tone failed", exc_info=True)

    # A phone call through Phone Link plays on this EMEET (basil/telephony.py, Nov 29): while it's on, the mic hears the
    # call, so nothing it hears wakes Basil or gets answered, and the music stays down if it's in this room.
    _on_call = False
    CALL_MUSIC_EVERY_S = 5.0

    async def on_phone_call(self, event: Any) -> None:
        """``phone.call`` on the bus: {"state": "started" | "ended"}."""
        state = str((getattr(event, "data", None) or {}).get("state") or "")
        if state == "started" and not self._on_call:
            self._on_call = True
            log.info("pc mic: a phone call is on: not listening for \"hey basil\" until it ends")
            if self._loop is not None and getattr(self.pipeline, "duck", None) is not None and self._music_near():
                self._loop.create_task(self._music_for_the_call(), name="pc-mic-call-music")
        elif state == "ended" and self._on_call:
            self._on_call = False
            if self.wake_gate is not None:
                self.wake_gate.disarm()
            self._held, self._awaiting = None, 0.0
            log.info("pc mic: the call ended: listening for \"hey basil\" again")

    async def _music_for_the_call(self) -> None:
        duck = getattr(self.pipeline, "duck", None)
        while self._on_call and duck is not None:
            try:
                await asyncio.wait_for(duck.prepare(), 1.5)
                await asyncio.wait_for(listening_dip(duck)(self.CALL_MUSIC_EVERY_S * 2), 1.5)
            except Exception:  # noqa: BLE001 - never in the way of the call
                log.debug("keeping the music down for a call failed", exc_info=True)
            await asyncio.sleep(self.CALL_MUSIC_EVERY_S)

    STATION = "pc"  # this mic's name among the stations that can hear the same "hey basil"
    arbiter: Any = None  # the app's StationArbiter: the station that heard the wake louder answers
    _recent_levels: list[float] | None = None

    async def feed(self, chunk: np.ndarray) -> list[dict[str, Any]]:
        """Process one chunk of audio; returns the results of any finished utterances."""
        results = []
        self._levels(chunk)
        if self._on_call:  # the call's own talk: the VAD keeps moving, and nothing it hears is sent or answered
            self.vad.feed(chunk)
            self._was_speaking, self._speech_began = bool(getattr(self.vad, "speaking", False)), 0.0
            return results
        level = float(np.sqrt(np.mean(np.square(chunk)))) if len(chunk) else 0.0
        recent = self._recent_levels = (self._recent_levels or [])[-5:] + [level]  # the last 600 ms
        if self._lookback is None:
            from collections import deque

            self._lookback = deque(maxlen=max(1, int(self.LOOKBACK_S * self.rate / max(1, len(chunk) or 1600))))
        self._lookback.append(chunk)
        if self.wake_gate is not None and await self._gate_feed(chunk):
            # a finished phrase, or a guess heard well over the room (a voice, not the song): turn the music down
            # and tell the other stations how loud "hey basil" was here
            now = time.monotonic()
            # new only after a quiet gap since the last report: counted from the first, a report 3 s on read as a
            # second wake mid-question and cut off what came before (review, Nov 30)
            fired, self._fired_at = max(self._fired_at, self._woke_at), now
            if now - fired > self.WAKE_AGAIN_S:
                self._woke_at, self._woke_sure = now, False  # the first chunk of this wake: the phrase began just before
            sure = bool(getattr(self.wake_gate, "confirmed", lambda: False)())
            floor = self.vad.floor() if hasattr(self.vad, "floor") else 0.0
            # (the EMEET sends pure digital silence in a quiet room: a floor of 0 means any voice-level sound counts)
            # a voice in the last 2 s, not just the last 600 ms: Vosk finishes the phrase after the pause that ends it,
            # when the newest chunks are quiet (Nov 29, 15:16: so the music never went down for the user's finished wakes)
            loudest = max((float(np.sqrt(np.mean(np.square(c)))) for c in self._lookback), default=max(recent))
            voice = loudest >= max(2.5 * floor, getattr(self.vad, "start_rms", 0.02))
            # Vosk finished "hey basil" at a speaking voice: from 14:53 to 15:17, through 25 minutes of loud rap, every one
            # of those was the user; the songs only ever set off guesses
            self._woke_sure = self._woke_sure or (sure and voice)
            if sure and voice and self._over_basil() and not self._says_his_name():
                # Vosk finished "hey basil", at a speaking voice, while Basil talks on the EMEET: he stops now. Parakeet
                # can't judge it here: over his voice it heard the user's "Hey Basil, stop" as "Yeah." (Nov 29, 14:12)
                self._stop_for_wake()
            elif sure and voice and self._answer_pending() and not self._song_on():
                # ...or while he's still working out an answer he hasn't started saying (a long story): it's dropped
                # before its first word. Nov 29, 20:38 and 20:41: "Hey Basil, stop" came then and the whole story played.
                self._stop_for_wake()
            elif sure and voice and not self._over_basil() and not self._song_on():
                # with a song on, even a finished phrase waits for Parakeet (the branch below): Nov 30, 10:42-11:09,
                # rap at volume 93 dipped the music and got a "Yes?" on lyrics Vosk finished as "hey basil"
                self._sure_at = now
                # a finished "hey basil" at a speaking voice is as sure as this gets (Nov 29: 11 all day, at least two of
                # them the user, against 85 guesses set off by songs): the tone and the music go now, so the question isn't
                # sung over (15:01: with the song at full volume the user's words were buried in 10-13 s of lyrics)
                self._chime()
                self._music_down("finished")
                if self.arbiter is not None:
                    self.arbiter.woke(self.STATION, max(recent))
            elif sure or level >= max(2.5 * floor, getattr(self.vad, "start_rms", 0.02)):
                # the tone at once only for a phrase Vosk finished with no song on; otherwise once Parakeet agrees
                tone_now = sure and not self._song_on()
                self._check_wake("finished" if sure else "over the music", chime=not tone_now)  # barge-in, music
                if tone_now:
                    self._chime()
                if self.arbiter is not None:
                    self.arbiter.woke(self.STATION, max(recent))
        # a bare "Hey Basil." came back a moment ago and no question has started: now Basil says "Yes?"
        if (self._awaiting and not getattr(self.vad, "speaking", False)
                and time.monotonic() - self._awaiting > self.PARK_S):
            self._awaiting = 0.0
            await self._acknowledge()
        utterances = self.vad.feed(chunk)
        speaking = bool(getattr(self.vad, "speaking", False))
        if speaking and not self._was_speaking:
            self._speech_began = time.monotonic()
            if self._basil_asked():
                self._music_hold()  # The user started answering Basil: the song stays down while he talks
        elif not speaking:
            self._speech_began = 0.0
        self._was_speaking = speaking
        for utterance in utterances:
            seconds = len(utterance) / self.rate
            loudest = float(np.sqrt(np.mean(np.square(utterance)))) if len(utterance) else 0.0
            if self._basil_talking(seconds):
                over = self._talked_over(seconds)
                if over:
                    # The user (or someone) talked over Basil on the EMEET: no longer thrown away as "his own voice"
                    # (Nov 29, 10:24: 26 s of the user's words were). His "hey basil" in it must be in Parakeet's words;
                    # without it, the words must read as meant for Basil (the follow-up check: his mom, Sam, a
                    # song are not). Only then does Basil stop and answer.
                    log.info("pc mic: %.1f s of sound (level %.3f) over Basil (%s): checking it was for him",
                             seconds, loudest, over)
                    wake = over == "hey basil"
                    if wake and self.wake_gate is not None:
                        self.wake_gate.disarm()
                    # always checked for who it was for: a "hey basil" in the words passes at once, and an open
                    # follow-up window no longer waves a garbled one through (Nov 29: "Hey, Bob." was answered)
                    results.append(await self._send(utterance, wake, True))
                    continue
                answered = await self._yes_over_basil(utterance, loudest)
                if answered is not None:
                    results.append(answered)
                    continue
                log.info("pc mic: %.1f s of sound while Basil was talking (his own voice): skipped", seconds)
                continue  # it was Basil, heard through his own speaker
            if self._awaiting:  # the question after a bare "Hey Basil.": asked for, so it goes straight in
                self._awaiting = 0.0
                if self.wake_gate is not None:
                    self.wake_gate.disarm()
                log.info("pc mic: %.1f s of sound after a bare \"hey basil\": the question, sending", seconds)
                results.append(await self._send(utterance, False, False))
                continue
            wake_needed = True
            implicit = False  # words in the follow-up window with no wake word of their own
            if self.wake_gate is not None:
                now = getattr(self.pipeline, "_time", time.time)()
                # judged by when he started talking: a question begun inside the window but finished after it
                # still counts (Nov 28, 10:49 PM: dropped by half a second)
                follow_up = getattr(self.pipeline, "_awake_until", {}).get(self.room, 0) > now - seconds
                heard_now = (await self._stop_while_thinking(utterance)
                             if not self.wake_gate.armed() and not follow_up else "")
                if heard_now == "stop":
                    continue
                if heard_now == "ask":  # "Hey Basil, <a new question>": he dropped the old answer; this one goes in
                    results.append(await self._send(utterance, False, False))
                    continue
                began = time.monotonic() - seconds
                if (not self.wake_gate.armed() and not follow_up and self._sure_at and self._sent_at < self._sure_at
                        and 0.0 <= began - self._sure_at < self.LATE_WAKE_S):
                    # Vosk finished "hey basil" only after its own clip had gone in (and been turned away as "Me
                    # bandasaw."), so the question that followed ran past the armed window and was skipped (Nov 30,
                    # 06:32, the out-loud battery). It goes in now, checked for who it was meant for.
                    self._sure_at = 0.0
                    log.info("pc mic: %.1f s of sound after a late-finished \"hey basil\": the question, checking it",
                             seconds)
                    results.append(await self._send(utterance, False, True))
                    continue
                if not self.wake_gate.armed() and not follow_up:
                    log.info("pc mic: %.1f s of sound (level %.3f), no \"hey basil\" in it: skipped", seconds, loudest)
                    self._held = (time.monotonic(), utterance)  # may be "Hey Basil," with the gate a beat behind
                    continue  # no wake word heard: don't even transcribe it
                other = self.arbiter.louder(self.STATION) if self.arbiter is not None and self.wake_gate.armed() else ""
                if other:
                    wakes = getattr(self.arbiter, "_wakes", {})
                    log.info("pc mic: the %s heard \"hey basil\" louder (%.3f vs %.3f here): left to it", other,
                             wakes.get(other, (0, 0.0))[1], wakes.get(self.STATION, (0, 0.0))[1])
                    self.wake_gate.disarm()
                    self._held = None
                    continue  # The user is nearer the other station: it answers
                # in the follow-up window every clip is checked for who it was meant for, a guessed "hey basil"
                # included (a real one passes at once): Nov 29, a song's next verse right after Basil answered set off
                # Vosk, and with neither check it was answered
                implicit = follow_up
                why = ("after a finished \"hey basil\"" if getattr(self.wake_gate, "confirmed", lambda: False)()
                       else "after \"hey basil\"" if self.wake_gate.armed() else "in the follow-up window")
                log.info("pc mic: %.1f s of sound (level %.3f) %s: sending", seconds, loudest, why)
                # a gate that only saves work (Vosk) still wants the wake word in the transcript, unless it heard
                # the whole phrase itself (Whisper sometimes drops a short "Hey Basil" from a short clip)
                sure = bool(getattr(self.wake_gate, "confirmed", lambda: False)())
                wake_needed = bool(getattr(self.wake_gate, "confirm", False)) and not follow_up and not sure
                # ...and a phrase it heard whole is checked anyway when the words lack "hey basil": Vosk hears a song's
                # "hey baby" whole too (Nov 29). Parakeet, unlike Whisper, keeps a short "Hey Basil" in its words.
                wake_check = bool(getattr(self.wake_gate, "confirm", False)) and not follow_up and sure
                armed = self.wake_gate.armed()
                self.wake_gate.disarm()
                if armed and self._wake_inside(utterance) and (sure or not follow_up):
                    # "hey basil" is in this one: whatever came before it is left out, and so is a piece held over
                    # (Nov 29, 14:11: a held line of the song joined in front, and Parakeet heard nothing at all).
                    # Not for a half-heard one while he's answering Basil: Nov 30, 13:42, a guess mid-sentence cut
                    # the first 3.2 s off his question
                    utterance, self._held = self._from_the_wake(utterance), None
                if self._held is not None:
                    held_end, held = self._held
                    started = time.monotonic() - len(utterance) / self.rate
                    if started - held_end < self.JOIN_GAP_S:
                        utterance = np.concatenate([held, utterance])  # one sentence, split at a pause
                self._held = None
                sure_voice = armed and self._woke_sure  # the everyday checks for its words, even with a song on
                if self.PARK_S > 0 and armed and not follow_up and callable(getattr(self.pipeline, "acknowledge", None)):
                    # a wake: if Whisper hears "Hey Basil." and nothing else, Basil waits a moment for the question
                    # instead of saying "Yes?" over it (Nov 28: the question was then dropped as his own voice)
                    result = await self._send(utterance, wake_needed, False, hold=True, wake_check=wake_check,
                                              sure_voice=sure_voice)
                    if result.get("handled_by") == "wake_only":
                        log.info("pc mic: a bare \"hey basil\": waiting %.0f s for the question", self.PARK_S)
                        self._awaiting = time.monotonic()
                    else:
                        self._after_lost_wake(result, sure or sure_voice, sure_voice)
                    results.append(result)
                    continue
                result = await self._send(utterance, wake_needed, implicit, wake_check=wake_check, sure_voice=sure_voice)
                if armed and result.get("handled_by") != "wake_only":
                    # a "Hey Basil," heard in a follow-up window comes back empty just the same (15:16:29, right after
                    # another session's typed turns)
                    self._after_lost_wake(result, sure or sure_voice, sure_voice)
                results.append(result)
                continue
            results.append(await self._send(utterance, wake_needed, implicit))
        return results

    # How long a bare "Hey Basil." waits for the question to start before Basil says "Yes?" (a question that starts
    # inside this is taken whole, however long it runs). The user pauses after "Hey Basil" (Nov 28, 10:47-10:49 PM).
    PARK_S = 2.0
    _awaiting = 0.0  # when a bare "Hey Basil." came back from the pipeline; 0 when not waiting
    CONFIRMED_FOR_S = 5.0  # Parakeet's "hey basil" in the lookback vouches for the clip that follows this long
    WAKE_GRACE_S = 4.0  # after a real wake whose own words were lost, what the user says this soon is judged, not skipped

    def _after_lost_wake(self, result: dict[str, Any], sure: bool, sure_voice: bool = False) -> None:
        """A real wake whose own clip didn't make it: empty, Basil waits for the question as after "Hey Basil." alone;
        heard but turned away, the next few seconds are listened to."""
        if result.get("handled_by") != "ignored":
            return
        if self._just_cut_off() and not str(result.get("heard") or "").strip():
            # that wake stopped him a moment ago, and its words ("stop") were lost: no "Yes?" on top of the stop
            # (Nov 29, 20:41: "Hey Basil, stop" came back empty and he said "Yes?"). Anything the user adds is still heard.
            self._grace(lenient=sure_voice)
            return
        if self._wake_without_words(result, sure, sure_voice):
            # a wake we're sure of, and the clip came back empty (Nov 29, 14:11: "Hey Basil." and "What time is it?"
            # both lost): the question that follows is taken, as after "Hey Basil." alone
            log.info("pc mic: a sure \"hey basil\" came back with no words: waiting %.0f s for the question", self.PARK_S)
            park = getattr(self.pipeline, "park_wake", None)
            if callable(park):
                park(self.room)
            self._awaiting = time.monotonic()
        elif sure or time.monotonic() - self._confirmed_at < self.CONFIRMED_FOR_S:
            # words heard and turned away over a song were likely the song: they don't earn the everyday checks next
            self._grace(lenient=sure_voice and not (self._song_on() and str(result.get("heard") or "").strip()))

    def _grace(self, lenient: bool = False) -> None:
        """Vosk was sure of "hey basil" (or Parakeet heard it a moment ago), but the clip's words didn't carry it: under
        a song Parakeet heard the user's "Hey Basil." as nothing, "No time." or "Section till it's paid by" however the clip
        was cut (Nov 29, 14:11, line 1 of his test). What he says in the next few seconds goes in as a follow-up, judged
        for who it was for (strictly, with a song on), instead of being skipped for want of the name."""
        awake = getattr(self.pipeline, "_awake_until", None)
        if not isinstance(awake, dict):
            return
        now = getattr(self.pipeline, "_time", time.time)()
        awake[self.room] = max(float(awake.get(self.room, 0.0) or 0.0), now + self.WAKE_GRACE_S)
        open_lenient = getattr(self.pipeline, "open_lenient", None)
        if lenient and callable(open_lenient):
            open_lenient(self.room, self.WAKE_GRACE_S)  # Vosk finished it at his voice: the everyday checks
        log.info("pc mic: a real \"hey basil\" whose words were lost: the next %.0f s are listened to", self.WAKE_GRACE_S)

    def _wake_without_words(self, result: dict[str, Any], sure: bool, sure_voice: bool = False) -> bool:
        """The clip after a wake came back with no words at all, and the wake was real: Vosk finished it at the user's voice,
        or with no song on, or Parakeet heard "hey basil" in the last couple of seconds."""
        if str(result.get("heard") or "").strip():
            return False
        song = self._song_on()  # over a song only Parakeet's own "hey basil" earns a "Yes?" (Nov 30, 10:42)
        return ((sure_voice and not song) or (sure and not song)
                or time.monotonic() - self._confirmed_at < self.CONFIRMED_FOR_S)

    async def _acknowledge(self) -> None:
        """Nobody followed "Hey Basil." with a question: Basil says "Yes?" on the EMEET and listens."""
        ack = getattr(self.pipeline, "acknowledge", None)
        if ack is None:
            return
        from ..hal.simulator import PC_MIC_CLIENT
        from .pipeline import CURRENT_CLIENT

        log.info("pc mic: no question after \"hey basil\": \"Yes?\"")
        token = CURRENT_CLIENT.set(PC_MIC_CLIENT)
        try:
            await ack(self.room)
        except Exception:  # noqa: BLE001 - never in the way of listening
            log.exception("the \"Yes?\" after a bare wake failed")
        finally:
            CURRENT_CLIENT.reset(token)

    async def _send(self, utterance: np.ndarray, wake_needed: bool, implicit: bool,
                    hold: bool = False, wake_check: bool = False, sure_voice: bool = False) -> dict[str, Any]:
        """Hand one utterance to the pipeline; the answer plays where it was heard (the PC's EMEET)."""
        self._sent_at = time.monotonic()
        from ..hal.simulator import PC_MIC_CLIENT
        from .pipeline import CURRENT_CLIENT, DETACH_ANSWER

        token = CURRENT_CLIENT.set(PC_MIC_CLIENT)
        detach = DETACH_ANSWER.set(self.detach_answers)  # the live loop: Basil answers on the side, the mic listens on
        try:
            kw: dict[str, Any] = {}
            if implicit:
                kw["implicit"] = True  # a follow-up: was it meant for Basil?
            if hold:
                kw["hold_wake"] = True  # a bare "Hey Basil.": no "Yes?" yet, the question may be on its way
            if wake_check:
                kw["wake_check"] = True  # a whole "hey basil" with no name in the words: a song's "hey baby"?
            if sure_voice:
                kw["sure_voice"] = True  # ...finished at the user's speaking voice: the everyday check, even over a song
            result = await self.pipeline.handle_audio(pcm_to_wav(utterance, self.rate), room=self.room,
                                                      require_wake=wake_needed, **kw)
        finally:
            DETACH_ANSWER.reset(detach)
            CURRENT_CLIENT.reset(token)
        out = result.to_dict()
        self._keep(utterance, "wake" if (wake_needed or wake_check or hold) else "follow" if implicit else "clip", out)
        return out

    # The newest clips sent to Basil, kept on this PC (data/voice_tests/live, with index.jsonl: when, what kind, how loud,
    # what was heard, what Basil did), to hear what the mic really got when the user says "it didn't hear me" (Nov 29: three
    # of his tries came back with no words and there was nothing left to listen to). 0 keeps none.
    KEEP_CLIPS = 80
    clip_dir: Any = None  # set by the app

    def _keep(self, utterance: np.ndarray, kind: str, result: dict[str, Any]) -> None:
        if not self.clip_dir or self.KEEP_CLIPS <= 0 or self._loop is None:
            return
        from datetime import datetime

        info = {"at": datetime.now().isoformat(timespec="milliseconds"), "kind": kind,
                "seconds": round(len(utterance) / self.rate, 2),
                "level": round(float(np.sqrt(np.mean(np.square(utterance)))) if len(utterance) else 0.0, 4),
                "heard": str(result.get("heard") or "")[:200], "handled_by": str(result.get("handled_by") or "")}
        self._loop.run_in_executor(None, keep_clip, self.clip_dir, pcm_to_wav(utterance, self.rate), info,
                                   self.KEEP_CLIPS)

    # The live loop hands answers off (pipeline.DETACH_ANSWER): before, it waited out each whole answer, deaf to "hey
    # basil, stop" (Nov 29, 14:12). Tests that call feed() themselves keep the answer inline, to check it.
    detach_answers = False

    async def _run(self) -> None:
        self.detach_answers = True
        while True:
            chunk = await self._queue.get()
            try:
                await self.feed(chunk)
            except Exception:  # noqa: BLE001
                log.exception("voice turn from the mic failed")

    # Windows takes the microphone away from a session that leaves the screen (a sign-in that opens a session of its
    # own, switching user, Remote Desktop) and PortAudio never says so: the callbacks just stop. Nov 29: The user's password
    # sign-in moved his session off DUMMY's screen at 07:26 for 90 s, and the EMEET never sent another sound until
    # Basil restarted at 07:32. A mic that's gone this quiet is reopened once the session is back on a screen.
    STALL_S = 3.0  # no callback this long: the stream is dead (a quiet room still sends silence every 100 ms)
    WATCH_EVERY_S = 1.0
    REOPEN_AFTER_S = (3.0, 10.0, 30.0)  # the wait after each try at reopening; the last one repeats
    _heard_at = 0.0  # the mic's last callback
    _opened_at = 0.0  # when the stream was (re)opened: a new one gets STALL_S to start sending
    _watcher: asyncio.Task[Any] | None = None

    def _sd_module(self) -> Any:
        if self._sd is None:
            try:
                import sounddevice as sd  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("sounddevice is not installed (pip install basil[voice])") from exc
            self._sd = sd
        return self._sd

    # The mic Basil listens on when it's there (the EMEET: BASIL_CONVERSATION_SPEAKER), whatever Windows' default is.
    # Nov 29, 11:39: the EMEET was unplugged, the watchdog reopened on the new default (the laptop's own mic array,
    # which heard nothing), and plugging the EMEET back wouldn't have moved it back: that stream never stalls.
    preferred = ""
    PREFERRED_EVERY_S = 30.0  # on another mic: look for the preferred one again this often
    SHIFT_EVERY_S = 2.0  # compare Windows' speaker list with the one PortAudio read this often
    device = ""  # the mic the stream is open on

    def _input_device(self) -> tuple[Any, str]:
        """The preferred mic's index and name if it's connected, else (None, Windows' default input's name)."""
        sd = self._sd_module()
        try:
            devices = list(sd.query_devices())
        except Exception:  # noqa: BLE001 - a fake, or PortAudio mid-restart: the default
            return None, ""
        want = self.preferred.lower()
        if want:
            for i, d in enumerate(devices):
                name = str(d.get("name", ""))
                # the EMEET's own (USB) mic, never a Bluetooth hands-free one: Nov 29 it was on DUMMY's Bluetooth too,
                # and a hands-free link is a narrow phone-call mic that also cuts the speaker's sound to phone quality
                if (d.get("max_input_channels", 0) > 0 and want in name.lower()
                        and not re.search(r"hands-?free|headset", name, re.I)):
                    return i, name
        try:
            default = sd.default.device[0]
            return None, str(devices[default].get("name", "")) if isinstance(default, int) and default >= 0 else ""
        except Exception:  # noqa: BLE001
            return None, ""

    def _open(self) -> None:
        idx, name = self._input_device()
        kw: dict[str, Any] = {} if idx is None else {"device": idx}
        self._stream = self._sd_module().InputStream(samplerate=self.rate, channels=1, dtype="float32",
                                                     blocksize=int(self.rate * 0.1), callback=self._callback, **kw)
        self._opened_at = time.monotonic()
        self._stream.start()
        if name and name != self.device:
            log.info("pc mic: listening on %s", name)
        self.device = name

    def _on_preferred(self) -> bool:
        return not self.preferred or self.preferred.lower() in self.device.lower()

    async def _watch(self) -> None:
        stalled_at = 0.0  # the last sound before the stream went quiet; 0 while it sends
        tries, next_try, told = 0, 0.0, False
        looked_at, missing_told = time.monotonic(), False
        shift_at, shift_seen, shift_done = time.monotonic(), None, None
        while True:
            await asyncio.sleep(self.WATCH_EVERY_S)
            now = time.monotonic()
            if now - max(self._heard_at, self._opened_at) < self.STALL_S:
                if stalled_at and self._heard_at > stalled_at:
                    log.info("pc mic: hearing again after %.0f s without sound", now - stalled_at)
                    stalled_at, tries, next_try, told = 0.0, 0, 0.0, False
                # on another mic than the EMEET (it was unplugged): look for it again now and then
                if not self._on_preferred() and now - looked_at >= self.PREFERRED_EVERY_S and not self._basil_talking():
                    looked_at = now
                    if not missing_told:
                        log.warning("pc mic: the %s isn't connected; listening on %s until it's back", self.preferred,
                                    self.device or "the default mic")
                        missing_told = True
                    await self._reopen(quietly=True)
                    if self._on_preferred():
                        log.info("pc mic: the %s is back: listening on it again", self.preferred)
                        missing_told = False
                # a speaker came or went since PortAudio read the list: re-read it, or names open the wrong speaker.
                # Twice the same (the list has settled), and once per change.
                if now - shift_at >= self.SHIFT_EVERY_S and not self._basil_talking():
                    shift_at = now
                    # on a thread: Windows' speaker list (waveOutGetDevCaps) held the event loop 1.1 s once (Nov 30
                    # 10:06), every 2 s it's asked; the PortAudio re-read below stays on this thread
                    shifted = await asyncio.to_thread(outputs_shifted, self._sd_module())
                    if shifted is None or shifted == shift_done:
                        shift_seen = None
                    elif shifted != shift_seen:
                        shift_seen = shifted
                    else:
                        shift_seen, shift_done = None, shifted
                        log.info("pc mic: Windows' speakers changed (%s): re-reading the sound devices",
                                 ", ".join(shifted))
                        await self._reopen(quietly=True)
                continue
            if not stalled_at:
                stalled_at = self._heard_at or self._opened_at
                log.warning("pc mic: the microphone stopped sending sound %.0f s ago", now - stalled_at)
            if not session_on_screen():
                if not told:
                    log.info("pc mic: this session is off DUMMY's screen (Remote Desktop, another sign-in): the mic "
                             "reopens when it's back")
                    told = True
                continue
            if told:  # back on the screen: try now, not at the end of a backoff (Nov 29: 31 s back at the desk)
                log.info("pc mic: the session is back on DUMMY's screen: reopening the microphone")
                tries, next_try, told = 0, 0.0, False
            if now < next_try:
                continue
            tries += 1
            await self._reopen(quietly=tries > 3)
            next_try = time.monotonic() + self.REOPEN_AFTER_S[min(tries, len(self.REOPEN_AFTER_S)) - 1]

    async def _reopen(self, quietly: bool = False) -> None:
        """Close the dead stream, have PortAudio re-read Windows' sound devices (unless Basil is talking: his speaker
        stream would close mid-sentence), and open the mic again."""
        warn, info = (log.debug, log.debug) if quietly else (log.warning, log.info)
        old, self._stream = self._stream, None
        stuck = False
        if old is not None:
            def shut() -> None:
                for step in ("abort", "close"):
                    try:
                        getattr(old, step)()
                    except Exception:  # noqa: BLE001 - it's dead already
                        pass

            try:
                await asyncio.wait_for(asyncio.to_thread(shut), 5.0)
            except TimeoutError:
                stuck = True  # left behind; PortAudio can't restart under it
                warn("pc mic: the dead stream wouldn't close; leaving it")
        reread = not stuck and not self._basil_talking()
        if reread:
            try:
                reread_sound_devices(self._sd_module())  # on this thread, where PortAudio started
            except Exception as exc:  # noqa: BLE001
                warn("pc mic: re-reading the sound devices failed: %s", exc)
        try:
            self._open()
        except Exception as exc:  # noqa: BLE001
            self._stream = None
            warn("pc mic: reopening the microphone failed: %s", exc)
            return
        info("pc mic: reopened the microphone%s", " (sound devices re-read)" if reread else "")

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        try:
            self._open()
        except RuntimeError:
            raise  # sounddevice isn't installed: the app turns the PC mic off and says so
        except Exception as exc:  # noqa: BLE001 - PortAudioError isn't a RuntimeError
            # No sound device right now: Basil (re)started while Windows had this session off the screen (Remote
            # Desktop left disconnected, another sign-in; the nightly builder restarts him at any hour). Basil still
            # starts, and the watchdog opens the mic once the session is back on a screen (Nov 29, from the admin
            # helper session: the error used to escape app.start() and the supervisor restarted him in a loop).
            self._stream = None
            self._opened_at = time.monotonic()
            log.warning("pc mic: the microphone didn't open (%s); it opens once Windows gives the session its "
                        "sound devices back", exc)
        self._task = self._loop.create_task(self._run(), name="local-mic")
        self._watcher = self._loop.create_task(self._watch(), name="local-mic-watch")
        log.info("listening on the default microphone for the wake word")

    async def stop(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)
            self._watcher = None
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
