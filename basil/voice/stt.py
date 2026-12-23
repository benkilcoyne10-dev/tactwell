"""Speech to text, all on this PC: NVIDIA's Parakeet on onnxruntime (BASIL_STT=parakeet), with
faster-whisper as its backup and the default elsewhere."""
from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from ..addons import one_zip
from ..brand import INTERNAL, NAME, assistant, heard, not_internal
from ..localpack import own

log = logging.getLogger(__name__)

PARAKEET_MODEL = "nemo-parakeet-tdt-0.6b-v2"  # onnx-asr's name for it
PARAKEET_REPO = "istupakov/parakeet-tdt-0.6b-v2-onnx"  # its ONNX export on Hugging Face (int8 files: ~630 MB)
PARAKEET_FILES = ["config.json", "vocab.txt", "encoder-model.int8.onnx", "decoder_joint-model.int8.onnx"]
PARAKEET_THREADS = 8
PARAKEET_RETRY_S = 300.0  # a load that failed for a passing reason is tried again after this
# The one-click zip's own ears: a speech model next to its Python (scripts/build_release.py --stt-model), on
# onnxruntime through onnx-asr, both inside the zip. Nothing to install and nothing downloads.
BUNDLED_STT = Path(__file__).resolve().parents[2] / "runtime" / "stt" / "whisper-base.en"
BUNDLED_KIND, BUNDLED_QUANT = "whisper", "int8"  # onnx-asr's model type for that folder, and its files' quantization
BUNDLED_THREADS = 4  # most PCs have at least 4 fast cores; more threads gain little on clips this short


class STTUnavailable(RuntimeError):
    pass


# Words that are one language and not the other ("no", "a", "me", "he", "son", "come" and "van" are both, so
# they're in neither list). Spanish ones are written without accents: a hearing model may leave them out.
_SPANISH = frozenset("""el la los las un una unos unas y que de del en es esta estan estoy hay por para con mi tu su
lo le se yo nos hoy manana ayer ahora aqui alli luego tarde noche dia hora cuando donde como cual quien cuanto porque
pero muy mas menos bien gracias hola adios favor buenos buenas dias noches si tengo tienes tiene quiero quieres puedo
puedes necesito dime pon ponme apaga enciende prende sube baja abre cierra luz luces casa cocina sala cuarto musica
tiempo hace llama manda recuerdame despiertame cancion temporizador minutos""".split())
_ENGLISH = frozenset("""the and is are am was what when where who how why which my your his her our their it its this
that these those to of in on at for with from you i we they she can could would will should do does did turn set play
stop off light lights please thanks hello hey tell call text remind wake up down open close music weather today
tomorrow tonight morning night timer minutes some any not yes have has need want get got be of""".split())


def spoken_language(text: str) -> str:
    """"es" or "en" for a transcript (the hearing model doesn't say which). Anything short, mixed or unsure is
    "en": an English turn must never be answered in Spanish."""
    folded = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", folded)
    if words[:2] == ["hey", "basil"]:
        words = words[2:]
    spanish = sum(w in _SPANISH for w in words)
    english = any(w in _ENGLISH or "'" in w for w in words)
    return "es" if len(words) >= 3 and not english and spanish >= 2 and spanish * 2 >= len(words) else "en"


class WhisperSTT:
    def __init__(self, model: str = "base.en", device: str = "cpu", compute_type: str | None = None,
                 model_obj: Any = None) -> None:
        self.model_name = model
        self.device = device
        self.compute_type = compute_type or ("float16" if device == "cuda" else "int8")
        self._model = model_obj

    @property
    def model(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel  # type: ignore[import-not-found]
            except ImportError as exc:
                raise STTUnavailable("faster-whisper is not installed (pip install basil[voice])") from exc
            log.info("loading Whisper model %s on %s", self.model_name, self.device)
            kwargs = {"device": self.device, "compute_type": self.compute_type}
            try:  # already downloaded: load it without asking huggingface.co anything
                self._model = WhisperModel(self.model_name, local_files_only=True, **kwargs)
            except Exception:  # noqa: BLE001 - not in the local cache yet: the one-time download (see docs/PRIVACY.md)
                self._model = WhisperModel(self.model_name, **kwargs)
        return self._model

    def warm(self) -> None:
        """Load the model at startup (called in the background) so the first voice turn doesn't wait."""
        _ = self.model

    def _transcribe(self, audio: bytes) -> str:
        # WAV (what the HUD sends) is decoded here, straight to 16 kHz float samples: faster-whisper's own
        # decoder goes through PyAV, whose API changed under it (open() lost metadata_errors) and broke every
        # voice turn. Other formats (a browser's webm/opus) still take the PyAV path.
        source: Any = io.BytesIO(audio)
        if audio[:4] == b"RIFF":
            try:
                samples, rate = _wav_to_float(audio)
            except STTUnavailable:
                samples, rate = None, 0  # not a WAV we can read: let faster-whisper try its own decoder
            if samples is not None:
                source = _to_16k(samples, rate)
        segments, _info = self.model.transcribe(
            source, language="en", beam_size=1, vad_filter=True,
            initial_prompt=f"{assistant()} is the home assistant.")
        return not_internal(" ".join(seg.text.strip() for seg in segments).strip())

    async def transcribe(self, audio: bytes) -> str:
        """``audio`` is WAV (or any format PyAV can decode, such as webm/opus from a browser)."""
        return unlooped(await asyncio.to_thread(self._transcribe, audio))


def _wav_to_float(audio: bytes) -> tuple[Any, int]:
    """Decode 8/16/32-bit PCM WAV bytes to mono float32 samples and the sample rate."""
    import wave

    import numpy as np

    try:
        with wave.open(io.BytesIO(audio)) as w:
            rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise STTUnavailable(f"expected WAV audio for the ONNX Whisper backend ({exc})") from exc
    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}.get(width)
    if dtype is None:
        raise STTUnavailable(f"unsupported WAV sample width: {width} bytes")
    samples = np.frombuffer(raw, dtype=dtype).astype(np.float32)
    if width == 1:
        samples = (samples - 128.0) / 128.0
    else:
        samples /= float(2 ** (8 * width - 1))
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


# Rates a real recording has (phone, telephone, browser, studio). A WAV header can say any rate: one that says 50 Hz
# would be stretched 320 times on the way to 16 kHz, so a 1 MB upload would take gigabytes. Outside these, refused.
MIN_RATE, MAX_RATE = 8000, 192000


def _to_16k(samples: Any, rate: int) -> Any:
    """What both models listen at. The PC mic and the tablet already send 16 kHz; anything else is interpolated."""
    import numpy as np

    if not MIN_RATE <= rate <= MAX_RATE:
        raise STTUnavailable(f"this clip's sample rate ({rate} Hz) isn't one a microphone records at. Reload the page "
                             "and try again.")
    if rate == 16000 or not len(samples):
        return samples
    pos = np.arange(0, len(samples), rate / 16000)
    return np.interp(pos, np.arange(len(samples)), samples).astype(np.float32)


_WAKE_PREFIX = re.compile(r"\b(hey|hay|hei|he|hee|heh|eh|ey|ay|hi|okay|ok|yo|hello)\b([,.!?]?\s+)([A-Za-z']+)",
                          re.IGNORECASE)
# Parakeet's "He Basil" (one Kokoro voice in four) and "Eh Basil" (the user at the desk, 14:12, over Basil's voice)
_HEY_SOUNDS = ("hay", "hei", "he", "hee", "heh", "eh", "ey", "ay")

# The user's names as Parakeet hears them (scripts/bench_stt.py --owner): "desk mic" as "E-Me", "eme", "emi"; Claude as
# "Quaid", "Card"; "desk speaker" as "edifying". Each fix is tied to the words around it, so ordinary speech stays as said
# ("the car is busy", "to edify").
_DESK_MIC = r"(?:e-?me|eme|emi|emy|emit|e-?meet|desk mic|hemeek|emeek)"
_CLAUDE = r"(?:cloud|clod|clawed|claud|clawd|quaid|klaud)"
_NAMES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"\b{_DESK_MIC}\b(?=[\s,]+(?:device|speaker|speakerphone|mic|microphone|luna|connected|plugged)\b)",
                re.IGNORECASE), "desk mic"),
    (re.compile(rf"\b(the|my|this|that|your|both)\s+{_DESK_MIC}s?\b", re.IGNORECASE), r"\1 desk mic"),
    (re.compile(r"\be-?mail\s+(device|speaker|speakerphone)\b", re.IGNORECASE), r"desk mic \1"),  # Whisper's, 10:2x
    (re.compile(r"\b(the|my|this|that)\s+(?:edifying|edify|edify\s+her|edifire|edifyer|edifer|desk speaker)\b",
                re.IGNORECASE), r"\1 desk speaker"),
    (re.compile(rf"\b(tell|ask|asked|told|ping|message)\s+{_CLAUDE}\b", re.IGNORECASE), r"\1 Claude"),
    (re.compile(rf"\b{_CLAUDE}\s+code\b", re.IGNORECASE), "Claude Code"),
    (re.compile(rf"\bkeep\s+(?:card|car|calling|club|quad|quaid|{_CLAUDE})\s+busy\b", re.IGNORECASE),
     "keep Claude busy"),  # Whisper heard "Just keep club busy"
    (re.compile(r"\bclaude\b"), "Claude"),
]
_NAMES += [(re.compile(p, f), r) for p, f, r in own("stt.names", [])]  # the private build: the owner's street


LOOP_MIN = 4  # the same word or short phrase this many times in a row is the model stuck, not the user
_DIGITS = {"zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", *"0123456789"}
DIGITS_MAX = 12  # repeated digits up to this many words are a PIN or a number; past it the model is stuck


def unlooped(text: str) -> str:
    """A transcript stuck on one word or short phrase, said once. Whisper can do it ("Yeah." about 100 times): on a
    clip that's mostly room noise it repeats its last word to the end of its 30 s window. Three in a row
    stays as said ("no, no, no")."""
    words = text.split()
    keys = [re.sub(r"[^\w']+", "", w).lower() for w in words]
    for n in (1, 2, 3, 4):
        out_w: list[str] = []
        out_k: list[str] = []
        i = 0
        while i < len(words):
            phrase = keys[i:i + n]
            times = 1
            while len(phrase) == n and all(phrase) and keys[i + times * n:i + (times + 1) * n] == phrase:
                times += 1
            number = n * times <= DIGITS_MAX and all(k in _DIGITS for k in phrase)
            loop = times >= LOOP_MIN and not number
            step = n * times if loop else 1
            keep = n if loop else 1
            out_w += words[i:i + keep]
            out_k += keys[i:i + keep]
            i += step
        words, keys = out_w, out_k
    fixed = " ".join(words)
    if fixed != text.strip():
        log.info("stt: a stuck transcript (%d words) cut to %d", len(text.split()), len(words))
    return heard(fixed)


def names_spelled(text: str) -> str:
    """Names spelled the way they are meant: desk mic, desk speaker, Claude, Maple (Basil: basil_spelled)."""
    for pattern, fixed in _NAMES:
        text = pattern.sub(fixed, text)
    return heard(text)
_FIRST_WORD = re.compile(r"^(\W*)([A-Za-z']+)")


def _sounds_like_basil(word: str) -> bool:
    """B, then S or Z, then L, whatever the vowels: Basel, Bazzle, Bassel, Biazole (Parakeet's "Hay Biazole")."""
    w = word.lower().strip("'")
    from .wakeword import NOT_NAMES

    if w in NOT_NAMES:
        return False  # "Hey, bezel thickness…" is the word itself
    skeleton = re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouyhw']", "", w))
    # ...and B-G-L: under a song Parakeet hears the user's "Basil" as "Baggle", "Bogle", "Boggle"
    return len(w) >= 4 and skeleton in ("bsl", "bzl", "bgl")


def basil_spelled(text: str) -> str:
    """Whisper had "Basil" in its prompt; Parakeet takes no prompt, so "Hey Basel", "Okay, Bazil" or "Hay Biazole" come
    back now and then, and the wake checks want "hey basil" spelled right (WakeWordMatcher, turns.wake_phrase). A
    Basil-sounding word right after a wake word becomes Basil ("hay" becomes "Hey"); a known misspelling as the very
    first word does too. Anywhere else words stay as heard ("my basal rate")."""
    from .wakeword import DEFAULT_VARIANTS, WakeWordMatcher

    matcher = WakeWordMatcher()

    def after_wake(m: re.Match[str]) -> str:
        prefix, gap, word = m.groups()
        if not (word.lower() == "basil" or _sounds_like_basil(word) or matcher.is_wake(word.lower())):
            return m.group(0)  # "hey, man": not him
        return ("Hey" if prefix.lower() in _HEY_SOUNDS else prefix) + gap + "Basil"

    def first(m: re.Match[str]) -> str:
        word = m.group(2)
        return m.group(1) + ("Basil" if word.lower() in DEFAULT_VARIANTS and word.lower() != "basil" else word)

    return _FIRST_WORD.sub(first, _WAKE_PREFIX.sub(after_wake, text), count=1)


def spelled(raw: str) -> str:
    """What Parakeet wrote, with the names put right. Basil's spellings are mended only when that is the name."""
    return names_spelled(basil_spelled(raw) if assistant() == INTERNAL else not_internal(raw))


def _load_parakeet() -> Any:
    """From the Hugging Face cache only: Basil never downloads a model by himself."""
    try:
        import onnx_asr  # type: ignore[import-not-found]
        from huggingface_hub import snapshot_download  # type: ignore[import-not-found]
    except ImportError as exc:
        raise STTUnavailable("onnx-asr isn't installed") from exc
    try:  # only the int8 files: the cache holds no others, and asking for the whole repo fails as "incomplete"
        path = snapshot_download(PARAKEET_REPO, local_files_only=True, allow_patterns=PARAKEET_FILES)
    except Exception as exc:  # noqa: BLE001 - not in the cache (LocalEntryNotFoundError), or the cache is unreadable
        raise STTUnavailable(f"Parakeet isn't downloaded ({PARAKEET_REPO})") from exc
    import onnxruntime as rt  # type: ignore[import-not-found]

    # this PC's Core Ultra has 6 fast cores, 8 efficient ones and 2 slow ones. onnxruntime's default (a thread per core,
    # each spinning while it waits) was six times slower: 0.25 s per second of speech against 0.04 with 8 threads
    # that sleep when idle, and it fought Kokoro (Basil's voice, same process) for the CPU (measured).
    options = rt.SessionOptions()
    options.intra_op_num_threads = PARAKEET_THREADS
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    log.info("loading Parakeet TDT 0.6B v2 (int8) on onnxruntime, %d threads", PARAKEET_THREADS)
    return onnx_asr.load_model(PARAKEET_MODEL, path, quantization="int8", sess_options=options)


def _silero() -> Any:
    """The Silero VAD faster-whisper ships (its vad_filter): samples -> the stretches with a voice in them. None when
    faster-whisper won't load here; Parakeet then hears the whole clip."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - ImportError, or a DLL Windows refused
        return None
    options = VadOptions(min_silence_duration_ms=2000, speech_pad_ms=400)  # Whisper's own vad_filter defaults
    return lambda samples: get_speech_timestamps(samples, options)


class ParakeetSTT:
    """NVIDIA Parakeet TDT 0.6B v2 (int8) on onnxruntime, through onnx-asr: Basil's ears.

    Through a pretend
office (scripts/bench_stt.py) Parakeet got 1.7% of words wrong where Whisper got 5.1%, and 7.6% against 15% with
    music 10 dB under the voice, in a quarter of the time: it hears the clip as long as it is, where Whisper pads every
    clip to 30 s. Silence and room noise are cut first with faster-whisper's Silero VAD, like Whisper's vad_filter, so
    a clip with no voice in it still comes back empty. Whisper stays as the backup, for audio that isn't WAV (a
    browser's webm) and in case Parakeet won't load."""

    name = "parakeet"

    def __init__(self, fallback: Any = None, model_obj: Any = None, speech: Any = None) -> None:
        self.fallback = fallback
        self._model = model_obj
        self._speech = speech  # samples -> [{"start", "end"}, ...]; None: Silero, looked up on first use
        self._speech_looked = speech is not None
        self._lock = threading.Lock()
        self.broken = ""  # why Parakeet didn't load; Whisper listens meanwhile
        self._retry_at: float | None = None  # None: not installed or downloaded, so no second try

    @property
    def model(self) -> Any:
        with self._lock:
            if self._model is None:
                self._model = _load_parakeet()
            return self._model

    def _usable(self) -> bool:
        if self.broken and (self._retry_at is None or time.monotonic() < self._retry_at):
            return False
        try:
            _ = self.model
        except Exception as exc:  # noqa: BLE001 - STTUnavailable, or onnxruntime refusing the file
            self.broken = str(exc) or type(exc).__name__
            self._retry_at = None if isinstance(exc, STTUnavailable) else time.monotonic() + PARAKEET_RETRY_S
            log.warning("Parakeet didn't load (%s): Whisper is listening instead", self.broken)
            return False
        self.broken = ""
        return True

    def warm(self) -> None:
        """Load the model and the VAD at startup and run them once, so the user's first sentence isn't the slow one."""
        import numpy as np

        if not self._usable():
            warm = getattr(self.fallback, "warm", None)
            if callable(warm):
                warm()
            return
        # the first run is the slow one (5 s, measured): spend it now, on a clip as long as a long sentence
        self.model.recognize(np.zeros(16000 * 8, np.float32), sample_rate=16000)
        self._voiced(np.zeros(16000, np.float32))

    def _voiced(self, samples: Any) -> Any:
        import numpy as np

        if not self._speech_looked:
            self._speech, self._speech_looked = _silero(), True
        if self._speech is None:
            return samples
        stamps = self._speech(samples)
        if not stamps:
            return np.zeros(0, np.float32)
        return np.concatenate([samples[s["start"]:s["end"]] for s in stamps]).astype(np.float32)

    def _transcribe(self, audio: bytes) -> str:
        if audio[:4] != b"RIFF" or not self._usable():
            if self.fallback is None:
                raise STTUnavailable(self.broken or "Parakeet needs WAV audio")
            return str(self.fallback._transcribe(audio))
        samples, rate = _wav_to_float(audio)
        samples = _to_16k(samples, rate)
        if samples.size < 16000 * 0.25:
            return ""
        voiced = self._voiced(samples)
        if voiced.size < 16000 * 0.1:
            return ""  # no voice in it: room noise, a door, a cough
        return spelled(str(self.model.recognize(voiced, sample_rate=16000)).strip())

    async def transcribe(self, audio: bytes) -> str:
        return unlooped(await asyncio.to_thread(self._transcribe, audio))  # the Whisper backup's loops too

    def _transcribe_unfiltered(self, audio: bytes) -> str:
        if audio[:4] != b"RIFF" or not self._usable():
            return self._transcribe(audio)
        samples, rate = _wav_to_float(audio)
        samples = _to_16k(samples, rate)
        if samples.size < 16000 * 0.25:
            return ""
        return spelled(str(self.model.recognize(samples, sample_rate=16000)).strip())

    async def transcribe_unfiltered(self, audio: bytes) -> str:
        """The whole clip, without Silero's cut: a second look at a clip the mic woke for, where a voice under a loud
        song may not read as speech to Silero (three of the user's tries came back with no words)."""
        return unlooped(await asyncio.to_thread(self._transcribe_unfiltered, audio))


class OnnxWhisperSTT:
    """Whisper on onnxruntime (via onnx-asr). Same signed runtime Piper uses, so it loads on
    Windows machines where Smart App Control blocks faster-whisper's ctranslate2 library."""

    name = "onnx-whisper"
    SUPPORTED_RATES = (8000, 16000, 22050, 24000, 32000, 44100, 48000)

    def __init__(self, model: str = "whisper-base", model_obj: Any = None) -> None:
        self.model_name = model if not model.startswith(("base", "tiny", "small")) else "whisper-base"
        self._model = model_obj
        self._lock = __import__("threading").Lock()

    @property
    def model(self) -> Any:
        with self._lock:
            if self._model is None:
                try:
                    import onnx_asr  # type: ignore[import-not-found]
                except ImportError as exc:
                    raise STTUnavailable("onnx-asr is not installed (pip install 'onnx-asr[hub]')") from exc
                log.info("loading %s on onnxruntime", self.model_name)
                self._model = onnx_asr.load_model(self.model_name)
            return self._model

    def warm(self) -> None:
        _ = self.model

    def _transcribe(self, audio: bytes) -> str:
        samples, rate = _wav_to_float(audio)
        if rate not in self.SUPPORTED_RATES:
            raise STTUnavailable(f"unsupported sample rate {rate} Hz")
        if samples.size < rate * 0.25:
            return ""
        return str(self.model.recognize(samples, sample_rate=rate, language="en")).strip()

    async def transcribe(self, audio: bytes) -> str:
        return unlooped(await asyncio.to_thread(self._transcribe, audio))


CANT_START = (f"Voice input couldn't start on this PC, so {NAME} can't hear the mic yet. Typing works. Installing "
              f"{NAME} again from its one-click zip repairs it and keeps your data.")
NOT_SET_UP = (f"Voice input isn't part of this copy of {NAME}, so it can't hear the mic. Typing works. The one-click "
              f"Windows zip has it built in; for this copy, see Voice in the README.")


def bundled_stt_present(folder: Path | None = None) -> bool:
    return (folder or BUNDLED_STT).is_dir() and importlib.util.find_spec("onnx_asr") is not None


NO_SPEECH = 0.8  # Whisper's own "no speech" odds above this: nothing said. Silence and hum scored 0.92-0.95, speech
# at most 0.6, on 47 clips from a real desk mic (Dec 2026).


def _whisper_rules(folder: Path) -> tuple[list[int], Any, Any, int, int | None]:
    """From a Hugging Face Whisper folder: the prompt (start token, then the forced ones: for an English-only model just
    "no timestamps"), the tokens never to write, the tokens never to start with, the end token, and the "no speech"
    token (<|nocaptions|> in English-only models, <|nospeech|> in later ones)."""
    import json

    import numpy as np

    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    added = json.loads((folder / "added_tokens.json").read_text(encoding="utf-8"))
    prompt = [int(cfg["decoder_start_token_id"])] + [int(t) for _, t in sorted(cfg.get("forced_decoder_ids") or [])]
    silent = added.get("<|nocaptions|>", added.get("<|nospeech|>"))
    return (prompt, np.array(cfg.get("suppress_tokens") or [], dtype=np.int64),
            np.array(cfg.get("begin_suppress_tokens") or [], dtype=np.int64), int(cfg["eos_token_id"]),
            None if silent is None else int(silent))


class BundledSTT:
    """The speech model the one-click zip ships (BUNDLED_STT: Whisper base.en, int8, 77 MB) on onnxruntime, which is
    signed by Microsoft and loads where Smart App Control blocks other native libraries. Chosen Dec 2026 over Whisper
    tiny.en, small.en (249 MB) and Canary 180M (213 MB) for size. On 48 computer-voice commands in a pretend office:
    5.7% word errors in quiet, 9.4% with music 20 dB under, 43% with a sung track 10 dB under (small.en 0.9% and 21%,
    Parakeet 0.6B at 661 MB 0.7% and 35%); about half a second a clip on 4 threads.

    It decodes with the prompt and token rules in the model's own config.json, not onnx-asr's: onnx-asr gives every
    Whisper a language and task token, which English-only models never saw, and lets the first token end the text.
    With onnx-asr's decoding it heard nothing, or "[Music]", in a third of real desk-mic clips, and 46% of words were
    wrong with music 20 dB under."""

    name = "whisper"

    def __init__(self, folder: Path | None = None, model_obj: Any = None) -> None:
        self.folder = folder or BUNDLED_STT
        self._model = model_obj
        self._rules: tuple[list[int], Any, Any, int, int | None] | None = None
        self._lock = threading.Lock()

    @property
    def model(self) -> Any:
        with self._lock:
            if self._model is None or self._rules is None:
                try:
                    self._rules = self._rules or _whisper_rules(self.folder)
                    if self._model is None:
                        import onnx_asr  # type: ignore[import-not-found]
                        import onnxruntime as rt  # type: ignore[import-not-found]

                        options = rt.SessionOptions()
                        options.intra_op_num_threads = BUNDLED_THREADS
                        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
                        self._model = onnx_asr.load_model(BUNDLED_KIND, self.folder, quantization=BUNDLED_QUANT,
                                                          sess_options=options)
                except Exception as exc:  # noqa: BLE001 - a missing or damaged file, or a DLL Windows refused
                    log.warning("the built-in speech model didn't load from %s: %s", self.folder, exc)
                    raise STTUnavailable(CANT_START) from exc
                log.info("speech to text: the built-in %s on onnxruntime, %d threads", self.folder.name,
                         BUNDLED_THREADS)
            return self._model

    def warm(self) -> None:
        _ = self.model

    def _recognize(self, samples: Any) -> str:
        """Greedy decoding as the model's config.json asks (shortcut: uses onnx-asr 0.12's WhisperHf internals, which the
        zip pins; tests/test_bundled_stt.py checks they are there)."""
        import numpy as np

        asr = self.model.asr
        assert self._rules is not None
        prompt, suppress, begin, eos, silent = self._rules
        encoded = asr._encode(samples[None, :], np.array([samples.size], dtype=np.int64))
        tokens = np.array([prompt], dtype=np.int64)
        state = asr._create_state()
        for step in range(min(224, int(samples.size / 16000 * 8) + 12)):  # English runs ~4 tokens a second
            logits, state = asr._decode(tokens, state, encoded)
            if step == 0 and silent is not None:  # the guess right after the start token: is anyone speaking?
                first = np.array(logits[0, 0], dtype=np.float64)
                odds = np.exp(first - first.max())
                if odds[silent] / odds.sum() > NO_SPEECH:
                    return ""  # else silence comes back as "you" or "Thank you."
            scores = np.array(logits[0, -1], dtype=np.float32)
            scores[suppress] = -np.inf
            if step == 0:
                scores[begin] = -np.inf  # no empty answer, no leading space
            token = int(scores.argmax())
            if token == eos:
                break
            tokens = np.hstack((tokens, [[token]]))
        return str(asr._decode_tokens(tokens[0, len(prompt):]).text)

    def _transcribe(self, audio: bytes) -> str:
        if audio[:4] != b"RIFF":
            raise STTUnavailable(f"{NAME} hears WAV audio and this clip was in another format. Reload the page and "
                                 "try again.")
        samples, rate = _wav_to_float(audio)
        # shortcut: Whisper hears 30 s at a time and longer input fails to load, so only the first 30 s count; a
        # spoken request is far shorter. Upgrade to 30 s chunks if long dictation is ever wanted. Cut before
        # resampling, so a long upload is never stretched whole.
        samples = _to_16k(samples[: max(int(rate), 0) * 30], rate)[: 16000 * 30]
        if samples.size < 16000 * 0.25:
            return ""
        return not_internal(self._recognize(samples).strip())

    async def transcribe(self, audio: bytes) -> str:
        return unlooped(await asyncio.to_thread(self._transcribe, audio))


def _faster_whisper_loads() -> bool:
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
    except Exception as exc:  # noqa: BLE001  (ImportError, or a DLL the OS refused to load)
        log.info("faster-whisper unavailable (%s)", exc)
        return False
    return True


class NullSTT:
    """Used when no STT backend is configured; voice input then needs typed text."""

    def __init__(self, reason: str = "") -> None:
        # the one-click zip always has its model: missing, the install is damaged; elsewhere it was never added
        self.reason = reason or (CANT_START if one_zip() else NOT_SET_UP)

    async def transcribe(self, audio: bytes) -> str:
        raise STTUnavailable(self.reason)


def build_stt(backend: str, model: str, device: str) -> Any:
    """Parakeet (with Whisper as its backup) for BASIL_STT=parakeet. For faster-whisper (the default): the one-click
    zip's built-in model when it is there, so voice needs no setting; else faster-whisper when it loads; otherwise
    Whisper on onnxruntime when onnx-asr is installed."""
    if backend == "parakeet":
        backup = build_stt("faster-whisper", model, device)
        if importlib.util.find_spec("onnx_asr") is None:
            log.warning("onnx-asr isn't installed: Whisper is listening instead of Parakeet")
            return backup
        return ParakeetSTT(fallback=backup)
    if backend in ("onnx-whisper", "onnx"):
        return OnnxWhisperSTT(model)
    if backend in ("faster-whisper", "whisper"):
        if bundled_stt_present():
            return BundledSTT()
        if _faster_whisper_loads():
            return WhisperSTT(model, device)
        if importlib.util.find_spec("onnx_asr") is not None:
            log.warning("faster-whisper can't load here; using Whisper on onnxruntime instead")
            return OnnxWhisperSTT(model)
        return NullSTT()  # an optional package that isn't installed reads as off, not as a failure
    return NullSTT()
