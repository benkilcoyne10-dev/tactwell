"""openWakeWord "hey basil": fire only on two frames in a row, at a stricter default threshold (Dec 7, item 7).

The research's numbers for a custom openWakeWord model: threshold 0.65-0.85 and two 80 ms frames in a row above it,
so one stray frame of a near word ("basic", "hazel", "based on") doesn't wake Basil. The model itself is trained on
the PC (research\\jarvis-dec07); this is the gate's side of it.
"""
from __future__ import annotations

import numpy as np

from basil.config import Settings
from basil.voice.turns import WakeGate

FRAME = np.zeros(1280, np.float32)


class Scores:
    def __init__(self, *scores: float) -> None:
        self.scores = list(scores)

    def predict(self, frame):  # type: ignore[no-untyped-def]
        return {"hey_basil": self.scores.pop(0) if self.scores else 0.0}


def test_one_hot_frame_is_not_a_wake() -> None:
    gate = WakeGate("x.onnx", threshold=0.7, model=Scores(0.95, 0.1, 0.95, 0.2))
    assert not any(gate.feed(FRAME) for _ in range(4)) and not gate.armed()


def test_two_frames_in_a_row_are() -> None:
    gate = WakeGate("x.onnx", threshold=0.7, model=Scores(0.2, 0.8, 0.9))
    assert [gate.feed(FRAME) for _ in range(3)] == [False, False, True] and gate.armed()


def test_the_default_threshold_is_in_the_researched_range() -> None:
    assert 0.65 <= Settings.from_env({}, dotenv=None).wake_threshold <= 0.85
    assert WakeGate("x.onnx").frames == 2
