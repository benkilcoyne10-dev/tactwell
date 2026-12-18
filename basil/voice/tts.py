"""Text to speech: local piper-tts by default, ElevenLabs optionally, browser speech as a last resort.

"Basil" is said BAH-zil. Neural voices read the plain spelling as BAY-zil (the herb),
so every backend gets a respelled copy of the text from ``apply_pronunciations``.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import re
import time
import wave
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import aiohttp

from .allowance import routine
from ..brand import said
from . import supertonic

log = logging.getLogger(__name__)

# word -> respelling that piper and ElevenLabs both say the intended way
PRONUNCIATIONS = {
    "Basil": "Bahzil",
    "basil": "bahzil",
    "BASIL": "BAHZIL",
}


def apply_pronunciations(text: str, extra: dict[str, str] | None = None) -> str:
    table = {**PRONUNCIATIONS, **(extra or {})}
    for word, spoken in table.items():
        # a function, so a backslash in a "say it" value is spoken text, not a regex escape
        text = re.sub(rf"\b{re.escape(word)}\b", lambda _m: spoken, text)
    return text


_ISO_DATE = re.compile(r"(?<![\w./:-])(\d{4})-(\d{2})-(\d{2})(?![\w/:-]|\.\w)")


def _said_date(m: re.Match[str], today: date) -> str:
    try:
        day = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return m[0]
    suffix = "th" if 10 < day.day < 14 else {1: "st", 2: "nd", 3: "rd"}.get(day.day % 10, "th")
    year = "" if day.year == today.year else f", {day.year}"
    return f"{day:%B} {day.day}{suffix}{year}"


def clean_for_speech(text: str, today: date | None = None) -> str:
    """Strip markdown and links so the speaker doesn't read symbols aloud, and say "2026-12-21" as a date."""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.MULTILINE)
    text = _ISO_DATE.sub(lambda m: _said_date(m, today or date.today()), text)
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Speech:
    text: str  # what was meant
    spoken_text: str  # respelled text actually sent to the voice
    audio: bytes | None
    mime: str = "audio/wav"


class PiperTTS:
    name = "piper"

    def __init__(self, voice_path: str, voice_obj: Any = None, speed: float = 1.0) -> None:
        self.voice_path = voice_path
        self._voice = voice_obj
        self.speed = speed  # Piper's length_scale is 1/speed: smaller is faster

    @property
    def voice(self) -> Any:
        if self._voice is None:
            try:
                from piper import PiperVoice  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("piper-tts is not installed (pip install basil[voice])") from exc
            if not Path(self.voice_path).exists():
                raise FileNotFoundError(
                    f"Piper voice not found at {self.voice_path}. Download one with: "
                    "python -m piper.download_voices en_US-lessac-medium --data-dir voices")
            self._voice = PiperVoice.load(self.voice_path)
        return self._voice

    def _synth(self, text: str) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voice = self.voice
            if hasattr(voice, "synthesize_wav"):  # piper-tts >= 1.3
                try:
                    from piper import SynthesisConfig  # type: ignore[import-not-found]

                    voice.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=1 / max(0.5, self.speed)))
                except (ImportError, TypeError):  # a piper without speed control speaks at its own pace
                    voice.synthesize_wav(text, wav)
            else:  # older piper-tts
                voice.synthesize(text, wav)
        return buffer.getvalue()

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self._synth, text), "audio/wav"


# A delivery cue for a voice that can act: "[sighs]", "[laughs]", "[curious]", "[dry, amused]". Lower-case words in
# square brackets; a markdown link's "[text](url)" is gone before this is looked for (clean_for_speech).
DELIVERY_TAG = re.compile(r"\s*\[[a-z][a-z ,'-]{1,40}\]")


def without_delivery_tags(text: str) -> str:
    """The words alone: what the user reads on the HUD, and what a voice that can't act is given (Kokoro would say
    "sighs" out loud)."""
    return re.sub(r"\s+", " ", DELIVERY_TAG.sub("", text)).strip()


class DeliveryTagStream:
    """A spoken reply as it streams out of the brain, split in two: the words for the screen, the phone and Basil's
    memory, and the same words with their delivery cues for the voice. A cue can arrive in two halves ("[am",
    "used]"), so an open bracket that could still become one is held until it closes."""

    HOLD = 44  # longer than any cue: past this an open bracket is just text

    def __init__(self) -> None:
        self.held = ""

    def feed(self, piece: str) -> tuple[str, str]:
        """(shown, voiced) for this piece."""
        text, self.held = self.held + piece, ""
        i = text.rfind("[")
        if i != -1 and "]" not in text[i:] and len(text) - i <= self.HOLD and re.fullmatch(r"\[[a-z ,'-]*", text[i:]):
            while i > 0 and text[i - 1].isspace():
                i -= 1  # the space before the cue goes with it, or two spaces are left where it was
            text, self.held = text[:i], text[i:]
        # the cue and the space after it go; the space before it may already be on the screen
        return re.sub(r"\[[a-z][a-z ,'-]{1,40}\][ \t]*", "", text), text

    def rest(self) -> str:
        """What was still held when the reply ended: never a finished cue, so it's ordinary text."""
        text, self.held = self.held, ""
        return text


def voice_acts(settings: Any) -> bool:
    """Whether Basil's voice takes delivery cues: the cloud voice on a model that acts, fully set up."""
    return bool(getattr(settings, "tts_backend", "") == "elevenlabs"
                and getattr(settings, "elevenlabs_api_key", "") and getattr(settings, "elevenlabs_voice_id", "")
                and str(getattr(settings, "elevenlabs_model", "")).startswith(("eleven_v4", "eleven_v3")))


def pcm_to_wav_bytes(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm[:len(pcm) - (len(pcm) % 2)])
    return buf.getvalue()


class ElevenLabsTTS:
    """A voice that can act ("Its still SO robotic I need something that can envelope emotion if
    needed. JARVIS baby come on now"). Kokoro reads every line in one even tone and nothing local kept pace on this
    laptop (Chatterbox Turbo: 12 s for a 4.5 s reply), so this is the cloud voice; Kokoro stays as the fallback
    whenever the internet or the account doesn't answer (build_tts).

    The audio is asked for as 24 kHz PCM and handed on as WAV, like Kokoro's: the desk speaker (play_on_device), the
    echo guards and clip_seconds all read WAV, and none of them read MP3. eleven_v4_turbo is the real-time model
    that takes delivery tags ("[sighs]", "[laughs]"); the v2 and Flash models would read a tag's words aloud, so
    they aren't sent any (supports_tags)."""

    name = "elevenlabs"
    MAX_SPEED = 1.2  # the service's own ceiling
    cloud = True  # needs the internet: skipped while offline (SpeechEngine.offline_fn)
    RATE = 24000
    URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream?output_format=pcm_24000"
    TIMEOUT_S = 12.0  # then Kokoro says it instead: a slow answer is worse than a flat one
    QUIET_S = 600.0  # after this long unused, the next call is slow again (about 7 s for a voice's first, Nov 29)

    def __init__(self, api_key: str, voice_id: str, model: str = "eleven_v4_turbo",
                 session: aiohttp.ClientSession | None = None, url: str | None = None,
                 stability: float | None = None, style: float | None = None) -> None:
        if not api_key or not voice_id:
            raise ValueError("ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID are required for ElevenLabs")
        self.api_key = api_key
        self.voice_id = voice_id
        self.model = model
        self.speed = 1.0  # The user's talking-speed setting (SpeechEngine._apply_speed)
        self.stability = stability  # lower = a wider emotional range; None = the voice's own setting
        self.style = style
        self.chars = self.credits = 0  # spoken characters and what they cost, since this start
        self._called = float("-inf")  # monotonic time of the last call, for warm_up
        self._session = session
        self._own: aiohttp.ClientSession | None = None  # kept open: no new TLS handshake for every sentence
        self.url = url or self.URL
        self.guard: Any = None  # paid.Guard, set by the app

    @property
    def supports_tags(self) -> bool:
        return self.model.startswith(("eleven_v4", "eleven_v3"))

    def _settings(self) -> dict[str, float]:
        out = {"speed": max(0.7, min(self.MAX_SPEED, float(self.speed)))}  # the service's own limits
        if self.stability is not None:
            out["stability"] = max(0.0, min(1.0, float(self.stability)))
        if self.style is not None:
            out["style"] = max(0.0, min(1.0, float(self.style)))
        return out

    def _http(self) -> aiohttp.ClientSession:
        if self._session is not None:
            return self._session
        if self._own is None or self._own.closed:
            self._own = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.TIMEOUT_S))
        return self._own

    async def subscription(self) -> dict[str, Any]:
        """This month's used and allowed credits and when they renew (voice/allowance.py)."""
        async with self._http().get("https://api.elevenlabs.io/v1/user/subscription",
                                    headers={"xi-api-key": self.api_key}) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def voices(self) -> dict[str, str]:
        """The account's voices as {short lowercase name: voice id}, for the Settings choice. Free to ask."""
        async with self._http().get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": self.api_key}) as resp:
            resp.raise_for_status()
            rows = (await resp.json()).get("voices", [])
        out: dict[str, str] = {}
        for row in rows:
            name = str(row.get("name", "")).split(" - ")[0].strip().lower()
            if name and row.get("voice_id"):
                out.setdefault(name, str(row["voice_id"]))
        return out

    async def warm_up(self) -> bool:
        """After a quiet spell, ask for three characters and throw the audio away: the first real sentence then
        doesn't wait for the voice to load. Silent, and never an error. True when it made the call."""
        if time.monotonic() - self._called < self.QUIET_S:
            return False
        try:
            await self.synthesize("Hm.")
        except Exception:  # noqa: BLE001 - the real line has its own fallback
            log.debug("cloud voice warm-up failed", exc_info=True)
        return True

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        self._called = time.monotonic()  # set first: two wakes at once make one warm-up
        if self.guard is not None:
            self.guard.check()  # refused: the local voice says it
        body = {"text": text, "model_id": self.model, "voice_settings": self._settings()}
        async with self._http().post(self.url.format(voice=self.voice_id),
                                     headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
                                     json=body) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"ElevenLabs error {resp.status}: {(await resp.text())[:300]}")
            kind = str(resp.headers.get("Content-Type", "")).lower()
            audio = await resp.read()
            cost = str(resp.headers.get("character-cost", ""))
        if not audio:
            raise RuntimeError("ElevenLabs sent no audio")
        if cost.isdigit():
            self.chars += len(text)
            self.credits += int(cost)
        if audio[:4] == b"RIFF":
            return audio, "audio/wav"
        if "mpeg" in kind or audio[:3] == b"ID3":
            return audio, "audio/mpeg"  # not what was asked for; the HUD can still play it
        return pcm_to_wav_bytes(audio, self.RATE), "audio/wav"


class KokoroLocalTTS:
    """Kokoro-82M running in-process on onnxruntime (kokoro-onnx). Far more natural than Piper,
    still fully local. Voices: bm_george, bm_lewis, bm_daniel, bm_fable (British male), bf_emma,
    bf_isabella, bf_alice, bf_lily (British female), am_/af_ for American."""

    name = "kokoro"

    def __init__(self, model_path: str, voices_path: str, voice: str = "bm_george", speed: float = 1.0) -> None:
        self.model_path = model_path
        self.voices_path = voices_path
        self.voice = voice
        self.speed = speed
        self._engine: Any = None
        self._lock = __import__("threading").Lock()

    def _load(self) -> Any:
        if self._engine is None:
            from kokoro_onnx import Kokoro  # type: ignore[import-not-found]

            log.info("loading Kokoro voice %s from %s", self.voice, Path(self.model_path).name)
            self._engine = None
            if hasattr(Kokoro, "from_session"):
                try:
                    # 8 threads beat onnxruntime's default (every core) on the user's Core Ultra 7: a
                    # sentence rendered 12% faster and a short clip 23% faster (the low-power cores slow the rest)
                    import os

                    import onnxruntime as rt  # type: ignore[import-not-found]

                    opts = rt.SessionOptions()
                    opts.graph_optimization_level = rt.GraphOptimizationLevel.ORT_ENABLE_ALL
                    opts.intra_op_num_threads = min(8, os.cpu_count() or 8)
                    session = rt.InferenceSession(self.model_path, sess_options=opts,
                                                  providers=["CPUExecutionProvider"])
                    self._engine = Kokoro.from_session(session, self.voices_path)
                except Exception:  # noqa: BLE001 - any trouble: kokoro-onnx's own defaults
                    log.debug("tuned Kokoro session failed; using the defaults", exc_info=True)
                    self._engine = None
            if self._engine is None:
                self._engine = Kokoro(self.model_path, self.voices_path)
        return self._engine

    def warm(self) -> None:
        """Load the voice and run one throwaway render: onnxruntime's first inference is the slow one."""
        with self._lock:
            engine = self._load()
            try:
                engine.create("Ready.", voice=self.voice, speed=self.speed,
                              lang="en-gb" if self.voice[:1] == "b" else "en-us")
            except Exception:  # noqa: BLE001 - warming is best effort
                log.debug("Kokoro warm-up render failed", exc_info=True)

    def _synth(self, text: str) -> bytes:
        import numpy as np

        with self._lock:
            engine = self._load()
            lang = "en-gb" if self.voice[:1] == "b" else "en-us"
            samples, rate = engine.create(text, voice=self.voice, speed=self.speed, lang=lang)
        pcm = (np.clip(np.asarray(samples), -1.0, 1.0) * 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(rate))
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self._synth, text), "audio/wav"


class KokoroTTS:
    """Kokoro-82M through a local Kokoro-FastAPI server (github.com/remsky/Kokoro-FastAPI), which
    speaks the OpenAI ``/v1/audio/speech`` API. Keep the server on localhost; text never leaves
    the machine. British voices: bm_george, bm_lewis, bm_daniel, bm_fable; bf_emma, bf_isabella."""

    name = "kokoro"

    def __init__(self, url: str = "http://127.0.0.1:8880", voice: str = "bm_george", speed: float = 1.0,
                 session: aiohttp.ClientSession | None = None) -> None:
        self.url = url.rstrip("/") + "/v1/audio/speech"
        self.voice = voice
        self.speed = speed
        self._session = session

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        session = self._session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        try:
            async with session.post(self.url, json={"model": "kokoro", "input": text, "voice": self.voice,
                                                    "response_format": "wav", "speed": self.speed}) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"Kokoro error {resp.status}: {(await resp.text())[:300]}")
                return await resp.read(), "audio/wav"
        finally:
            if self._session is None:
                await session.close()


class BrowserTTS:
    """No local audio: the HUD speaks the respelled text with the browser's own voice."""

    name = "browser"

    async def synthesize(self, text: str) -> tuple[bytes | None, str]:
        return None, "text/plain"


class LineBank:
    """Lines the user recorded once in Basil's voice and stored on this PC (voices/lines): "Yes, sir. I'm listening.",
    "Done. Is there anything else you need?", the confirmation
    gate, quiet hours, each in English and Spanish. When Basil is about to say exactly one of them, the recording
    plays: no cloud call, no wait, the same take every time. Only while he speaks in the voice they were recorded
    in (``voice_id`` in lines.json); in any other voice a stored line would be a different man answering."""

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.voice_id = ""
        self._files: dict[str, Path] = {}
        self._audio: dict[str, bytes] = {}
        self.lines: list[dict[str, Any]] = []
        try:
            import json

            data = json.loads((self.folder / "lines.json").read_text(encoding="utf-8"))
            self.voice_id = str(data.get("voice_id", ""))
            self.lines = list(data.get("lines", []))
            for line in self.lines:
                path = self.folder / str(line.get("file", ""))
                if path.is_file() and line.get("text"):
                    self._files[self.key(str(line["text"]))] = path
        except Exception as exc:  # noqa: BLE001 - no bank, or a broken one: Basil just speaks every line live
            log.debug("no stored voice lines (%s)", exc)

    @staticmethod
    def key(text: str) -> str:
        """The words alone, so "Yes, sir - I'm listening" and "Yes, sir. I'm listening." are one line."""
        return " ".join(re.sub(r"[^\w' ]+", " ", text.lower(), flags=re.UNICODE).split())

    def text(self, slot: str, lang: str = "en") -> str:
        """The stored sentence for a moment ("wake", "task_done", "confirm_gate", "quiet_hours"), "" when there's
        none in that language."""
        return next((str(row["text"]) for row in self.lines
                     if row.get("slot") == slot and row.get("lang") == lang and self.key(str(row["text"])) in self._files),
                    "")

    def find(self, text: str) -> bytes | None:
        key = self.key(text)
        path = self._files.get(key)
        if path is None:
            return None
        if key not in self._audio:
            try:
                self._audio[key] = path.read_bytes()
            except OSError:
                self._files.pop(key, None)
                return None
        return self._audio[key]


class ClipCache:
    """Short lines the cloud voice has already spoken, kept on this PC: saying one again costs no credits and no
    wait. The most recently used KEEP stay, so what Basil says most is what's stored. Keyed by the exact words and
    voice settings, so another voice or speed renders afresh."""

    KEEP = 200
    MAX_CHARS = 90  # longer replies rarely repeat word for word

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def _path(self, spoken: str, backend: Any) -> Path:
        how = repr((backend.voice_id, backend.model, sorted(backend._settings().items()), spoken))
        return self.folder / f"{hashlib.sha1(how.encode('utf-8')).hexdigest()}.wav"

    def get(self, spoken: str, backend: Any) -> bytes | None:
        path = self._path(spoken, backend)
        try:
            audio = path.read_bytes()
            path.touch()  # used again: the last to be dropped
        except OSError:
            return None
        return audio or None

    def put(self, spoken: str, backend: Any, audio: bytes) -> None:
        if len(spoken) > self.MAX_CHARS:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._path(spoken, backend).write_bytes(audio)
            for old in sorted(self.folder.glob("*.wav"), key=lambda f: f.stat().st_mtime, reverse=True)[self.KEEP:]:
                old.unlink()
        except OSError as exc:  # a full or locked disk never silences Basil
            log.warning("couldn't keep this line's audio (%s)", exc)


class SpeechEngine:
    NET_REST_S = 60.0  # after a timeout or a dropped connection, the cloud voice is left alone this long

    def __init__(self, backend: Any, fallback: Any = None) -> None:
        self.backend = backend
        self.fallback = fallback or BrowserTTS()
        self.lines: LineBank | None = None  # stored recordings in this voice (build_tts)
        self.clips: ClipCache | None = None  # short lines the cloud voice has already said (build_tts)
        # async (out: bool): the cloud voice refused for its monthly allowance (True), or answered again (False)
        self.on_quota: Any = None
        self.last_error: str | None = None
        self.speed = 1.0  # how fast Basil talks (1.2 = 20% faster), set by the app from the user's setting
        self.pronounce: Any = None  # () -> {term: respelling}: the user's glossary, so "SGB" is said their way
        # () -> bool: offline mode (the line watch). Offline a cloud voice isn't tried at all: each line sat through
        # its timeout (or the DNS wait) before the local voice said it (Dec 7 research, round 2)
        self.offline_fn: Any = None
        self._net_down_until = 0.0  # monotonic; a dead network cost its whole timeout before every sentence
        # () -> bool: the month's credits are running short (voice/allowance.CreditSaver): confirmations stay local
        self.saver: Any = None
        self.backup_ok: bool | None = None  # check_backup's answer; None until it ran, or with no cloud voice

    async def check_backup(self) -> bool | None:
        """Render a word with the local backup voice (its model, voice file and chosen voice), so a broken one is
        known before the cloud voice runs out. None: there is no cloud voice to back up."""
        if not getattr(self.backend, "cloud", False):
            return None
        audio = None
        if self.has_local():
            try:
                audio = (await self.fallback.synthesize("Ready."))[0]
            except Exception as exc:  # noqa: BLE001
                log.warning("the backup voice doesn't load (%s: %s)", type(exc).__name__, exc)
        self.backup_ok = audio is not None
        return self.backup_ok

    def has_local(self) -> bool:
        return getattr(self.fallback, "name", "browser") != "browser"

    def _saving(self, meant: str) -> bool:
        if self.saver is None or not getattr(self.backend, "cloud", False):
            return False
        short = self.saver()  # asked on every cloud line, so the answer is fresh by the first confirmation
        return short and routine(meant) and self.has_local()

    def _apply_speed(self) -> None:
        for engine in (self.backend, getattr(self.fallback, "piper", None), self.fallback):
            if engine is not None and hasattr(engine, "speed"):
                engine.speed = self.speed

    @property
    def name(self) -> str:
        return getattr(self.backend, "name", "unknown")

    async def warm_up(self) -> None:
        """Get a cold cloud voice ready (Basil started, or the wake word was heard). Not tried offline."""
        warm = getattr(self.backend, "warm_up", None)
        if warm is not None and not (self.offline_fn is not None and self.offline_fn()):
            await warm()

    async def render(self, text: str) -> Speech:
        cleaned = clean_for_speech(said(text))
        meant = without_delivery_tags(cleaned)  # delivery cues are for the voice, never for the screen
        acted = cleaned if getattr(self.backend, "supports_tags", False) else meant
        stored = self.lines.find(meant) if self.lines is not None else None
        if stored is not None:
            return Speech(meant, meant, stored, "audio/wav")  # The user's own take of this line, from this PC
        extra = None
        if self.pronounce is not None:
            try:
                extra = self.pronounce()
            except Exception:  # noqa: BLE001 - a glossary hiccup never silences Basil
                log.debug("glossary pronunciations failed", exc_info=True)
        spoken = apply_pronunciations(acted, extra)
        self._apply_speed()
        if self.clips is not None:
            kept = self.clips.get(spoken, self.backend)
            if kept is not None:
                return Speech(meant, spoken, kept, "audio/wav")  # said before: no call, no credits, works offline
        offline = self.offline_fn is not None and self.offline_fn()
        if getattr(self.backend, "cloud", False) and (offline or time.monotonic() < self._net_down_until):
            spoken = without_delivery_tags(spoken)  # offline: the local voice at once, no timeout first
            audio, mime = await self._local(spoken)
        elif self._saving(meant):
            spoken = without_delivery_tags(spoken)
            audio, mime = await self._local(spoken)
        else:
            try:
                audio, mime = await self.backend.synthesize(spoken)
                if getattr(self.backend, "cloud", False):
                    if self.clips is not None and mime == "audio/wav":
                        self.clips.put(spoken, self.backend, audio)
                    await self._quota(False)
            except Exception as exc:  # noqa: BLE001
                if "quota_exceeded" in str(exc):
                    await self._quota(True)
                if getattr(self.backend, "cloud", False) and isinstance(exc, (TimeoutError, aiohttp.ClientError)):
                    self._net_down_until = time.monotonic() + self.NET_REST_S  # a refusal (RuntimeError) isn't this
                self.last_error = f"{type(exc).__name__}: {exc}"  # a timeout has no words of its own: the type says it
                log.warning("TTS backend %s failed (%s); %s says this one instead", self.name, self.last_error,
                            getattr(self.fallback, "name", "the fallback"))
                spoken = without_delivery_tags(spoken)  # the fallback can't act: it would read the cue's words aloud
                audio, mime = await self._local(spoken)
        if audio is None and self.name != "browser":  # never silent, but never unnoticed either
            log.warning("no server voice for this line: the screen's own browser voice reads it")
        return Speech(meant, spoken, audio, mime)

    async def _quota(self, out: bool) -> None:
        if self.on_quota is None:
            return
        try:
            await self.on_quota(out)
        except Exception:  # noqa: BLE001 - a notice that fails never silences Basil
            log.warning("couldn't note the cloud voice allowance", exc_info=True)

    async def _local(self, spoken: str) -> tuple[bytes | None, str]:
        """The fallback voice. If it fails too there's no clip, and the screen's own browser voice reads the words:
        before, the error left through render() and the whole turn ended in silence."""
        try:
            return await self.fallback.synthesize(spoken)
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("the fallback voice %s failed too (%s)", getattr(self.fallback, "name", "?"), self.last_error)
            return await BrowserTTS().synthesize(spoken)


def fast_model(model: Path, enabled: bool = True) -> Path:
    """kokoro-v1.0.int8.onnx beside the configured model, when it's there: the same voice from the same release,
    rendered about 30% faster on the user's laptop (a first clip 2.46 s -> 1.65 s). KOKORO_FAST=false
    keeps the full-size model."""
    if not enabled or ".int8" in model.name:
        return model
    candidate = model.with_name(f"{model.stem}.int8{model.suffix}")
    return candidate if candidate.is_file() else model


def _piper_ready(voice: str) -> bool:
    """Piper is a GPL extra (requirements-voice-gpl.txt) and not in the default install; without the package or the
    voice file the browser voice speaks instead."""
    import importlib.util

    return importlib.util.find_spec("piper") is not None and Path(voice).is_file()


def build_tts(settings: Any) -> SpeechEngine:
    backend: Any
    fallback: Any = None
    if settings.tts_backend == "elevenlabs" and settings.elevenlabs_api_key and settings.elevenlabs_voice_id:
        backend = ElevenLabsTTS(settings.elevenlabs_api_key, settings.elevenlabs_voice_id, settings.elevenlabs_model,
                                stability=getattr(settings, "elevenlabs_stability", None),
                                style=getattr(settings, "elevenlabs_style", None))
        # the internet, the account or the month's characters gone: Basil keeps talking in his local voice
        local_model = fast_model(Path(getattr(settings, "kokoro_model", "voices/kokoro/kokoro-v1.0.onnx")),
                                 bool(getattr(settings, "kokoro_fast", True)))
        local_voices = Path(getattr(settings, "kokoro_voices", "voices/kokoro/voices-v1.0.bin"))
        piper_first = getattr(settings, "offline_voice", "") == "piper" and Path(settings.piper_voice).is_file()
        if local_model.is_file() and local_voices.is_file() and not piper_first:
            fallback = KokoroLocalTTS(str(local_model), str(local_voices), getattr(settings, "kokoro_voice", "bm_george"),
                                      float(getattr(settings, "kokoro_speed", 1.0)))
        elif Path(settings.piper_voice).is_file():  # BASIL_OFFLINE_VOICE=piper: starts in ~0.2 s on a laptop CPU
            fallback = _PiperThenBrowser(PiperTTS(settings.piper_voice))
    elif settings.tts_backend == "kokoro":
        local_model = fast_model(Path(getattr(settings, "kokoro_model", "voices/kokoro/kokoro-v1.0.onnx")),
                                 bool(getattr(settings, "kokoro_fast", True)))
        local_voices = Path(getattr(settings, "kokoro_voices", "voices/kokoro/voices-v1.0.bin"))
        if local_model.is_file() and local_voices.is_file():
            backend = KokoroLocalTTS(str(local_model), str(local_voices), settings.kokoro_voice,
                                     float(getattr(settings, "kokoro_speed", 1.0)))
        else:  # no local model files: talk to a Kokoro-FastAPI server instead
            backend = KokoroTTS(settings.kokoro_url, settings.kokoro_voice)
        # If the Kokoro server isn't running, keep a real local voice rather than the browser's.
        if Path(settings.piper_voice).is_file():
            fallback = _PiperThenBrowser(PiperTTS(settings.piper_voice))
    elif settings.tts_backend == "piper" and _piper_ready(settings.piper_voice):
        backend = PiperTTS(settings.piper_voice)
    elif settings.tts_backend in ("piper", "supertonic") and supertonic.ready(
            getattr(settings, "supertonic_dir", "voices/supertonic")):  # "piper" is the default: no Piper, use this
        backend = supertonic.SupertonicTTS(settings.supertonic_dir, settings.supertonic_voice)
    else:
        backend = BrowserTTS()
    engine = SpeechEngine(backend, fallback)
    bank = LineBank(getattr(settings, "voice_lines", "voices/lines"))
    if bank.voice_id and bank.voice_id == getattr(backend, "voice_id", None):
        engine.lines = bank  # recorded in the voice he's speaking with now
    if isinstance(backend, ElevenLabsTTS) and getattr(settings, "data_dir", None):
        engine.clips = ClipCache(Path(settings.data_dir) / "voice_cache")
    return engine


class _PiperThenBrowser:
    name = "piper"

    def __init__(self, piper: PiperTTS) -> None:
        self.piper = piper

    async def synthesize(self, text: str) -> tuple[bytes | None, str]:
        try:
            return await self.piper.synthesize(text)
        except Exception:  # noqa: BLE001
            return await BrowserTTS().synthesize(text)
