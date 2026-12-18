"""A rough voice fingerprint, to tell the user's follow-up lines from a TV's or a game chat's.

After a real wake the follow-up window could keep the fingerprint of the wake line and score each later line against
it (the speaker-verification-proxy idea from the Home Assistant forum, written natively: numpy only, no model, no
native dependency). It is a rough check, not identity: a mel-cepstral summary (the shape of the voice's spectrum) of the
louder frames, compared by cosine. The score is meant to be logged first so the threshold comes from the user's own
recordings (scripts/replay_followup.py and data/voice_tests), not from a guess.
"""
from __future__ import annotations

import io
import wave

import numpy as np

RATE = 16000
FRAME = 400  # 25 ms
HOP = 160  # 10 ms
BANDS = 24
COEFFS = 13
MIN_FRAMES = 12  # under ~120 ms of louder sound there is nothing to fingerprint


def pcm_from_wav(audio: bytes) -> tuple[np.ndarray, int]:
    """Mono float samples in [-1, 1] and the sample rate from a 16-bit WAV; empty on anything else."""
    try:
        with wave.open(io.BytesIO(audio)) as w:
            if w.getsampwidth() != 2:
                return np.zeros(0), RATE
            rate, channels = w.getframerate(), w.getnchannels()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768.0
    except (wave.Error, EOFError, ValueError):
        return np.zeros(0), RATE
    if channels > 1:
        data = data[: len(data) // channels * channels].reshape(-1, channels).mean(axis=1)
    return data, rate


def _mel(hz: np.ndarray | float) -> np.ndarray | float:
    return 2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0)


def _filterbank(rate: int) -> np.ndarray:
    bins = FRAME // 2 + 1
    edges = np.linspace(_mel(80.0), _mel(min(7600.0, rate / 2 - 1)), BANDS + 2)
    hz = 700.0 * (10 ** (edges / 2595.0) - 1.0)
    pos = np.floor((FRAME + 1) * hz / rate).astype(int)
    bank = np.zeros((BANDS, bins))
    for i in range(BANDS):
        lo, mid, hi = pos[i], pos[i + 1], pos[i + 2]
        for k in range(lo, min(mid, bins)):
            bank[i, k] = (k - lo) / max(mid - lo, 1)
        for k in range(mid, min(hi, bins)):
            bank[i, k] = (hi - k) / max(hi - mid, 1)
    return bank


def fingerprint(audio: bytes) -> np.ndarray | None:
    """The fingerprint of a WAV clip (mean and spread of its cepstra over the louder frames), or None when too little
    sound to tell (silence, a click, not a 16-bit WAV)."""
    samples, rate = pcm_from_wav(audio)
    if rate != RATE or len(samples) < FRAME + MIN_FRAMES * HOP:
        return None
    count = 1 + (len(samples) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(count)[:, None]
    frames = samples[idx]
    frames = np.diff(np.concatenate([frames[:, :1], frames], axis=1), axis=1) + 0.0  # pre-emphasis-ish: lifts the highs
    energy = (frames ** 2).mean(axis=1)
    keep = energy > max(np.median(energy), 1e-10)  # the louder half: speech over the gaps and the hiss
    if keep.sum() < MIN_FRAMES:
        return None
    spec = np.abs(np.fft.rfft(frames[keep] * np.hanning(FRAME), axis=1)) ** 2
    logmel = np.log(spec @ _filterbank(rate).T + 1e-10)
    n = np.arange(BANDS)
    dct = np.cos(np.pi / BANDS * (n[None, :] + 0.5) * np.arange(1, COEFFS)[:, None])  # c1..c12 (c0 is loudness)
    ceps = logmel @ dct.T
    return np.concatenate([ceps.mean(axis=0), ceps.std(axis=0)])


def similarity(a: np.ndarray | None, b: np.ndarray | None) -> float | None:
    """How alike two fingerprints are, -1 to 1 (cosine), or None when either clip had too little sound."""
    if a is None or b is None:
        return None
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0 or nb == 0:
        return None
    return float(np.dot(a, b) / (na * nb))


def score(wake_audio: bytes, line_audio: bytes) -> float | None:
    """The score of a follow-up line against the wake line it followed, for the log."""
    return similarity(fingerprint(wake_audio), fingerprint(line_audio))


class WakePrints:
    """The last wake line's fingerprint per room, so each follow-up there can be scored against it. Log only: the
    score never drops a line until the threshold has come from the user's own recordings (scripts/replay_followup.py)."""

    def __init__(self) -> None:
        self._prints: dict[str, np.ndarray] = {}

    def note(self, room: str, audio: bytes, is_wake: bool, follow_up: bool) -> float | None:
        """A wake line is kept; a follow-up line (no wake word in a follow-up window) is scored against the room's
        kept wake line. None when nothing to compare or too little sound; never raises."""
        try:
            if is_wake:
                fp = fingerprint(audio)
                if fp is not None:
                    self._prints[room] = fp
                return None
            if follow_up and room in self._prints:
                return similarity(self._prints[room], fingerprint(audio))
        except Exception:  # noqa: BLE001 - a log-only check never breaks a turn
            return None
        return None
