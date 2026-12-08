"""Turn ending that hears a voice, not just loudness (Dec 7, fix list item 9).

The energy VAD starts and ends an utterance on loudness alone, so a song by the desk started clips and kept them open
to the 15 s cap. With Silero VAD (an optional 2 MB ONNX model, BASIL_SILERO_VAD_MODEL) a clip starts only when the
loud frame is a voice, and loud frames that aren't a voice count as the pause that ends a turn. Smart Turn (already
wired) then decides whether that pause is the end of the thought.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from basil.voice.audio import EnergyVAD
from basil.voice.turns import SileroVAD, build_silero_vad

RATE = 16000


def tone(seconds: float, amp: float = 0.2, hz: float = 440.0) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class Scripted:
    """A voice check that says "voice" for the first ``voice_s`` seconds of frames it sees."""

    def __init__(self, voice_s: float) -> None:
        self.voice_s, self.seen = voice_s, 0

    def __call__(self, frame: np.ndarray) -> bool:
        self.seen += len(frame)
        return self.seen <= self.voice_s * RATE


def test_loud_sound_that_isnt_a_voice_never_starts_a_clip() -> None:
    vad = EnergyVAD(floor_start=0, voice_check=lambda f: False)
    assert vad.feed(tone(3.0)) == [] and not vad.speaking


def test_a_voice_then_music_ends_the_turn_at_the_pause_not_the_cap() -> None:
    vad = EnergyVAD(floor_start=0, voice_check=Scripted(1.5))
    done = vad.feed(tone(6.0))  # loud the whole time: a voice for 1.5 s, then a song at the same level
    assert len(done) == 1 and len(done[0]) / RATE < 3.0  # ended ~0.7 s after the voice stopped, not at 15 s
    plain = EnergyVAD(floor_start=0)
    assert plain.feed(tone(6.0)) == []  # loudness alone: still "talking" after 6 s


class FakeSession:
    def __init__(self, probs: list[float]) -> None:
        self.probs, self.calls = list(probs), []

    def get_inputs(self) -> list[Any]:
        return []

    def run(self, _out: Any, feeds: dict[str, Any]) -> list[Any]:
        self.calls.append({k: np.array(v) for k, v in feeds.items()})
        p = self.probs.pop(0) if self.probs else 0.0
        return [np.array([[p]], dtype=np.float32), feeds["state"] + 1]


def test_silero_runs_512_sample_windows_with_64_of_context_and_carries_its_state() -> None:
    session = FakeSession([0.9, 0.9, 0.4])
    vad = SileroVAD("unused.onnx", session=session)
    frame = np.full(480, 0.1, dtype=np.float32)  # the energy VAD's 30 ms frame
    results = [vad(frame) for _ in range(4)]  # 1920 samples: three whole windows
    assert len(session.calls) == 3
    assert all(c["input"].shape == (1, 576) for c in session.calls)  # 64 context + 512
    assert session.calls[1]["state"][0, 0, 0] == 1 and session.calls[2]["state"][0, 0, 0] == 2
    assert int(session.calls[0]["sr"]) == 16000
    assert results[1] is True and results[-1] is True  # 0.4 is under the on line but above the off line (hysteresis)
    session.probs = [0.1]
    assert vad(np.full(512, 0.1, dtype=np.float32)) is False


def test_a_broken_model_never_stops_the_mic() -> None:
    class Broken(FakeSession):
        def run(self, _out: Any, feeds: dict[str, Any]) -> list[Any]:
            raise RuntimeError("bad model")

    vad = SileroVAD("unused.onnx", session=Broken([]))
    assert vad(np.full(1024, 0.1, dtype=np.float32)) is True  # unsure: the energy VAD decides, as before


def test_build_is_off_without_a_model_file(tmp_path: Path) -> None:
    assert build_silero_vad("") is None and build_silero_vad(str(tmp_path / "missing.onnx")) is None


@pytest.mark.skipif(not os.environ.get("SILERO_VAD_TEST_MODEL"), reason="the real Silero model isn't here")
def test_the_real_model_hears_no_voice_in_a_tone() -> None:
    vad = SileroVAD(os.environ["SILERO_VAD_TEST_MODEL"])
    audio = tone(2.0, hz=1000.0)
    said = [vad(audio[i:i + 480]) for i in range(0, len(audio), 480)]
    assert not any(said[10:])
