"""Cheap scene-change detection so Claude Vision only runs when a picture actually changes."""
from __future__ import annotations

import io
import time

import numpy as np
from PIL import Image

SIZE = (96, 54)


def fingerprint(jpeg: bytes) -> np.ndarray:
    image = Image.open(io.BytesIO(jpeg)).convert("L").resize(SIZE)
    return np.asarray(image, dtype=np.float32) / 255.0


def change_score(a: np.ndarray, b: np.ndarray) -> float:
    """Share of pixels that changed noticeably, blended with the mean difference (0..1)."""
    diff = np.abs(a - b)
    moved = float((diff > 0.12).mean())
    return round(0.7 * moved + 0.3 * float(diff.mean()), 4)


class SceneChangeDetector:
    def __init__(self, threshold: float = 0.06, cooldown_s: float = 30.0, time_fn=time.monotonic) -> None:
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._time = time_fn
        self._last: dict[str, np.ndarray] = {}
        self._last_trigger: dict[str, float] = {}

    def reset(self, camera: str | None = None) -> None:
        if camera is None:
            self._last.clear()
            self._last_trigger.clear()
        else:
            self._last.pop(camera, None)
            self._last_trigger.pop(camera, None)

    def update(self, camera: str, jpeg: bytes, force: bool = False) -> tuple[bool, float]:
        """Feed a frame. Returns (should_analyze, score). The first frame is a baseline."""
        current = fingerprint(jpeg)
        previous = self._last.get(camera)
        self._last[camera] = current
        if previous is None:
            return (force, 0.0)
        score = change_score(previous, current)
        if not force and score < self.threshold:
            return (False, score)
        now = self._time()
        if not force and now - self._last_trigger.get(camera, -1e9) < self.cooldown_s:
            return (False, score)
        self._last_trigger[camera] = now
        return (True, score)
