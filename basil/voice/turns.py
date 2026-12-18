"""Hands-free listening helpers, both optional and off until their model files exist.

* ``SmartTurn``: end-of-turn detection with Pipecat's Smart Turn model
  (github.com/pipecat-ai/smart-turn, ONNX). At a short pause it asks "did they finish the
  thought?" so Basil stops cutting people off mid-sentence, then waits longer if not.
  Set ``BASIL_SMART_TURN_MODEL`` to the downloaded ``.onnx`` file.
* ``WakeGate``: a custom openWakeWord model for "basil" (trained with openwakeword-trainer or
  the openWakeWord Colab toolkit). Speech is transcribed only after the model fires, instead of
  transcribing everything and looking for the word. Set ``BASIL_WAKE_MODEL`` to the ``.onnx``.

Both run on onnxruntime, the same signed runtime Piper and onnx-whisper use.
"""
from __future__ import annotations

import json
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from ..brand import heard, spoken_forms

log = logging.getLogger(__name__)

RATE = 16000


# ------------------------------------------------------------------ Whisper log-mel features
@lru_cache(maxsize=1)
def _mel_filters(n_mels: int = 80, n_fft: int = 400, rate: int = RATE) -> np.ndarray:
    """Slaney-style mel filterbank, matching Whisper's feature extractor."""
    def hz_to_mel(f: np.ndarray) -> np.ndarray:
        f = np.asarray(f, dtype=np.float64)
        mel = f / (200.0 / 3)
        log_region = f >= 1000.0
        mel[log_region] = 15.0 + np.log(f[log_region] / 1000.0) / (np.log(6.4) / 27.0)
        return mel

    def mel_to_hz(m: np.ndarray) -> np.ndarray:
        m = np.asarray(m, dtype=np.float64)
        f = m * (200.0 / 3)
        log_region = m >= 15.0
        f[log_region] = 1000.0 * np.exp((np.log(6.4) / 27.0) * (m[log_region] - 15.0))
        return f

    fft_freqs = np.linspace(0, rate / 2, n_fft // 2 + 1)
    mel_pts = mel_to_hz(np.linspace(hz_to_mel(np.array([0.0]))[0], hz_to_mel(np.array([rate / 2]))[0], n_mels + 2))
    fdiff = np.diff(mel_pts)
    ramps = mel_pts[:, None] - fft_freqs[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper))
    weights *= (2.0 / (mel_pts[2:n_mels + 2] - mel_pts[:n_mels]))[:, None]
    return weights.astype(np.float32)


def log_mel(audio: np.ndarray, seconds: float = 8.0, n_mels: int = 80) -> np.ndarray:
    """Whisper-style normalised log-mel spectrogram of the last ``seconds`` of audio, (n_mels, frames)."""
    n = int(seconds * RATE)
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)[-n:]
    if audio.size < n:  # pad at the start so the end of speech lines up with the end of the window
        audio = np.concatenate([np.zeros(n - audio.size, dtype=np.float32), audio])
    n_fft, hop = 400, 160
    padded = np.pad(audio, n_fft // 2, mode="reflect")
    window = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(padded, n_fft)[::hop]
    power = np.abs(np.fft.rfft(frames * window, axis=1)) ** 2
    mel = _mel_filters(n_mels) @ power[:-1].T
    spec = np.log10(np.maximum(mel, 1e-10))
    spec = np.maximum(spec, spec.max() - 8.0)
    return ((spec + 4.0) / 4.0).astype(np.float32)


def _session(path: Path) -> Any:
    import onnxruntime as ort  # type: ignore[import-not-found]

    return ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])


# ------------------------------------------------------------------ Smart Turn
SMART_TURN_SECONDS = 8.0  # the window Smart Turn v3 reads: the end of the turn, padded with silence at the start


class SmartTurn:
    def __init__(self, model_path: str | Path, threshold: float = 0.5, session: Any = None) -> None:
        self.path = Path(model_path)
        self.threshold = threshold
        self._session = session

    @property
    def session(self) -> Any:
        if self._session is None:
            self._session = _session(self.path)
        return self._session

    def probability(self, audio: np.ndarray) -> float:
        # Smart Turn v3 was trained on Whisper's features of the last 8 s with the waveform first scaled to zero mean
        # and unit variance (WhisperFeatureExtractor do_normalize=True, as Pipecat's own v3 analyzer does). Without that,
        # a quiet mic and a loud one gave the model different pictures of the same sentence.
        n = int(SMART_TURN_SECONDS * RATE)
        x = np.asarray(audio, dtype=np.float32).reshape(-1)[-n:]
        if x.size < n:
            x = np.concatenate([np.zeros(n - x.size, dtype=np.float32), x])
        x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
        feats = log_mel(x, SMART_TURN_SECONDS)[None, ...]
        name = self.session.get_inputs()[0].name
        out = float(np.asarray(self.session.run(None, {name: feats})[0]).reshape(-1)[0])
        return out if 0.0 <= out <= 1.0 else float(1 / (1 + np.exp(-out)))

    def __call__(self, audio: np.ndarray) -> bool:
        """True when the speaker sounds finished."""
        try:
            return self.probability(audio) >= self.threshold
        except Exception:  # noqa: BLE001  (a broken model must never stop the mic)
            log.exception("Smart Turn failed; treating the pause as the end of the turn")
            return True


# ------------------------------------------------------------------ Silero VAD
class SileroVAD:
    """Is this a voice? Silero VAD (github.com/snakers4/silero-vad, MIT, ONNX, ~2 MB) on 16 kHz audio, fed the
    energy VAD's frames. The energy VAD alone hears loudness: a song by the desk started clips and kept them open to
    the cap (Dec 7, fix list item 9). With this, a clip starts only on a voice, and loud frames that aren't one count
    as the pause that ends a turn. Set ``BASIL_SILERO_VAD_MODEL`` to silero_vad.onnx."""

    WINDOW = 512   # what the 16 kHz model takes
    CONTEXT = 64   # samples carried over from the window before (as Silero's own wrapper does)

    def __init__(self, model_path: str | Path, on: float = 0.5, off: float = 0.35, session: Any = None) -> None:
        self.path = Path(model_path)
        self.on, self.off = on, off
        self._session = session
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros(self.CONTEXT, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._voice: bool | None = None

    @property
    def session(self) -> Any:
        if self._session is None:
            self._session = _session(self.path)
        return self._session

    def __call__(self, frame: np.ndarray) -> bool:
        """Feed a frame; True while the latest window sounds like a voice (and before the first whole window, or
        when the model fails: then the energy VAD decides alone, as before)."""
        self._pending = np.concatenate([self._pending, np.asarray(frame, dtype=np.float32).reshape(-1)])
        while self._pending.size >= self.WINDOW:
            window, self._pending = self._pending[:self.WINDOW], self._pending[self.WINDOW:]
            x = np.concatenate([self._context, window])[None, :]
            try:
                out, self._state = self.session.run(None, {"input": x, "state": self._state,
                                                           "sr": np.array(RATE, dtype=np.int64)})
            except Exception:  # noqa: BLE001  (a broken model must never stop the mic)
                log.exception("Silero VAD failed; loudness alone decides")
                self._voice = None
                return True
            self._context = window[-self.CONTEXT:]
            p = float(np.asarray(out).reshape(-1)[0])
            self._voice = p >= (self.off if self._voice else self.on)
        return True if self._voice is None else self._voice


def build_silero_vad(path: str) -> SileroVAD | None:
    if path and Path(path).is_file():
        return SileroVAD(path)
    if path:
        log.warning("Silero VAD model %s not found; turns end on loudness alone", path)
    return None


# ------------------------------------------------------------------ wake word gate
class WakeGate:
    """Feed 16 kHz float audio; ``armed()`` is True for ``window_s`` after the wake model fires."""

    FRAME = 1280  # 80 ms, what openWakeWord expects

    def __init__(self, model_path: str | Path, threshold: float = 0.7, window_s: float = 6.0,
                 model: Any = None, clock: Any = time.monotonic, frames: int = 2) -> None:
        self.path = Path(model_path)
        self.threshold = threshold
        # this many 80 ms frames in a row above the threshold: one stray frame of a near word ("basic", "hazel")
        # isn't a wake (Dec 7, fix list item 7)
        self.frames = max(1, int(frames))
        self._run = 0
        self.window_s = window_s
        self._model = model
        self._clock = clock
        self._pending = np.zeros(0, dtype=np.float32)
        self._armed_until = 0.0

    @property
    def model(self) -> Any:
        if self._model is None:
            try:
                from openwakeword.model import Model  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("openwakeword is not installed (pip install openwakeword)") from exc
            self._model = Model(wakeword_models=[str(self.path)], inference_framework="onnx")
        return self._model

    def feed(self, chunk: np.ndarray) -> bool:
        """Returns True if the wake word fired in this chunk."""
        fired = False
        self._pending = np.concatenate([self._pending, np.asarray(chunk, dtype=np.float32).reshape(-1)])
        while self._pending.size >= self.FRAME:
            frame, self._pending = self._pending[:self.FRAME], self._pending[self.FRAME:]
            scores = self.model.predict((np.clip(frame, -1, 1) * 32767).astype(np.int16))
            self._run = self._run + 1 if max(scores.values(), default=0.0) >= self.threshold else 0
            if self._run >= self.frames:
                fired = True
                self._armed_until = self._clock() + self.window_s
        return fired

    def armed(self) -> bool:
        return self._clock() < self._armed_until

    def disarm(self) -> None:
        self._armed_until = 0.0


def build_smart_turn(path: str) -> SmartTurn | None:
    if path and Path(path).is_file():
        return SmartTurn(path)
    if path:
        log.warning("Smart Turn model %s not found; using plain silence detection", path)
    return None


def wake_phrase(text: str) -> bool:
    """Both wake words ("hey basil", "okay basil"), never "basil" on its own: the same rule as the Basil app's
    Wake.java, which stopped the tablet waking at room noise."""
    t = " " + " ".join("".join(c if c.isalpha() or c == " " else " " for c in (text or "").lower()).split()) + " "
    return any(f" {w} basil " in t for w in ("hey", "okay", "ok"))


class VoskWakeGate:
    """The tablet's wake word on the PC (BASIL_WAKE_MODEL pointing at a Vosk model folder): the small English model
    the Basil app ships, listening only for "hey basil" / "okay basil", so Whisper transcribes what follows a wake
    instead of every conversation and song in the room. ``confirm``: the transcript must still carry the wake word,
    so the gate only saves the PC its work and Whisper has the last say."""

    FRAME = 1600  # 100 ms at 16 kHz
    confirm = True

    def __init__(self, model_dir: str | Path, window_s: float = 6.0, recognizer: Any = None,
                 clock: Any = time.monotonic) -> None:
        self.path = Path(model_dir)
        self.window_s = window_s
        self._rec = recognizer
        self._clock = clock
        self._pending = np.zeros(0, dtype=np.float32)
        self._armed_until = 0.0
        self._confirmed_until = 0.0
        self._grammar = "" if recognizer is None else self.grammar()

    @staticmethod
    def grammar() -> str:
        """"hey <name>" / "okay <name>" for the assistant's current name."""
        return json.dumps([f"{hi} {form}" for form in spoken_forms() for hi in ("hey", "okay")] + ["[unk]"])

    @property
    def recognizer(self) -> Any:
        if self._rec is None or self._grammar != self.grammar():  # first use, or the assistant was renamed
            try:
                from vosk import KaldiRecognizer, Model, SetLogLevel  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("vosk is not installed (pip install vosk)") from exc
            SetLogLevel(-1)
            self._grammar = self.grammar()
            self._rec = KaldiRecognizer(Model(str(self.path)), 16000, self._grammar)
        return self._rec

    def feed(self, chunk: np.ndarray) -> bool:
        """Returns True if "hey <name>" was heard in this chunk."""
        fired = False
        self._pending = np.concatenate([self._pending, np.asarray(chunk, dtype=np.float32).reshape(-1)])
        while self._pending.size >= self.FRAME:
            frame, self._pending = self._pending[:self.FRAME], self._pending[self.FRAME:]
            data = (np.clip(frame, -1, 1) * 32767).astype(np.int16).tobytes()
            rec = self.recognizer
            final = rec.AcceptWaveform(data)
            try:
                said = json.loads(rec.Result() if final else rec.PartialResult())
            except (TypeError, ValueError):
                said = {}
            if wake_phrase(heard(str(said.get("text") or said.get("partial") or ""))):
                fired = True
                self._armed_until = self._clock() + self.window_s
                if final:  # the whole phrase, then a pause: as sure as this model gets (it never finished "hey
                    self._confirmed_until = self._armed_until  # basil" on room talk with "basil" in it)
        return fired

    def armed(self) -> bool:
        return self._clock() < self._armed_until

    def confirmed(self) -> bool:
        """Vosk finished "hey basil" (not just guessed it mid-word): the transcript needn't repeat it. Whisper's
        small model drops a short first phrase from a short clip now and then ("What time is it?")."""
        return self._clock() < self._confirmed_until

    def disarm(self) -> None:
        self._armed_until = 0.0
        self._confirmed_until = 0.0


def build_wake_gate(path: str, threshold: float = 0.7) -> WakeGate | VoskWakeGate | None:
    """An openWakeWord .onnx file, or a Vosk model folder (the one the Basil app ships)."""
    try:  # loaded here, once: a damaged model used to raise on every chunk and leave the mic deaf
        if path and Path(path).is_file():
            gate = WakeGate(path, threshold)
            gate.model
            return gate
        if path and Path(path).is_dir() and (Path(path) / "am").is_dir():
            vosk_gate = VoskWakeGate(path)
            vosk_gate.recognizer
            return vosk_gate
    except Exception:  # noqa: BLE001
        log.warning("wake word model %s didn't load; matching the wake word in transcripts instead", path, exc_info=True)
        return None
    if path:
        log.warning("wake word model %s not found; matching the wake word in transcripts instead", path)
    return None
