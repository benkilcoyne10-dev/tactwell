"""basil/voice/voiceprint.py: a rough, numpy-only voice fingerprint, tested on synthetic voices (no real audio)."""
from __future__ import annotations

import io
import wave

import numpy as np

from basil.voice import voiceprint as vp


def _wav(samples: np.ndarray, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def _voice(f0: float, formants: tuple[float, ...], seconds: float = 1.5, seed: int = 0) -> bytes:
    """A buzzing source at ``f0`` shaped by resonances at ``formants``, with a little noise and a wobbling pitch."""
    rng = np.random.default_rng(seed)
    n = int(16000 * seconds)
    t = np.arange(n) / 16000
    pitch = f0 * (1 + 0.03 * np.sin(2 * np.pi * 3 * t + rng.uniform(0, 6)))
    phase = 2 * np.pi * np.cumsum(pitch) / 16000
    out = np.zeros(n)
    for h in range(1, int(5000 / f0)):
        amp = sum(np.exp(-((h * f0 - f) / 180.0) ** 2) for f in formants) + 0.02
        out += amp * np.sin(h * phase)
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 2.5 * t) ** 2  # syllables
    out = out * env + 0.01 * rng.standard_normal(n)
    return _wav(0.4 * out / np.max(np.abs(out)))


MAN = (700.0, 1200.0, 2600.0)
TV = (350.0, 2200.0, 3300.0)


def test_same_voice_scores_higher_than_a_different_one() -> None:
    wake = _voice(110, MAN, seed=1)
    same = vp.score(wake, _voice(112, MAN, seconds=2.0, seed=2))
    other = vp.score(wake, _voice(210, TV, seconds=2.0, seed=3))
    assert same is not None and other is not None
    assert same > 0.9 and same > other + 0.1


def test_too_little_sound_gives_no_score() -> None:
    assert vp.fingerprint(_wav(np.zeros(16000))) is None
    assert vp.fingerprint(_wav(0.5 * np.sin(np.arange(1200) / 5.0))) is None  # a click's worth
    assert vp.fingerprint(b"not a wav") is None
    assert vp.score(b"nope", _voice(110, MAN)) is None
    assert vp.similarity(None, np.ones(3)) is None
    assert vp.similarity(np.zeros(3), np.ones(3)) is None


def test_wrong_rate_or_width_is_refused() -> None:
    assert vp.fingerprint(_wav(np.sin(np.arange(32000) / 7.0), rate=8000)) is None
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(16000)
        w.writeframes(bytes(range(256)) * 100)
    assert vp.fingerprint(buf.getvalue()) is None


def test_stereo_is_mixed_down() -> None:
    mono = _voice(110, MAN, seed=1)
    samples, _ = vp.pcm_from_wav(mono)
    stereo = np.stack([samples, samples], axis=1).reshape(-1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((stereo * 32767).astype("<i2").tobytes())
    assert vp.score(mono, buf.getvalue()) > 0.99


def test_wake_prints_score_follow_ups_against_the_room_wake_line() -> None:
    wp = vp.WakePrints()
    wake = _voice(110, MAN, seed=1)
    assert wp.note("desk", wake, is_wake=True, follow_up=False) is None
    same = wp.note("desk", _voice(112, MAN, seconds=2.0, seed=2), is_wake=False, follow_up=True)
    other = wp.note("desk", _voice(210, TV, seconds=2.0, seed=3), is_wake=False, follow_up=True)
    assert same is not None and other is not None and same > other
    assert wp.note("kitchen", wake, is_wake=False, follow_up=True) is None  # no wake kept in that room
    assert wp.note("desk", b"junk", is_wake=False, follow_up=True) is None
    assert wp.note("desk", wake, is_wake=False, follow_up=False) is None  # not a follow-up: no score
