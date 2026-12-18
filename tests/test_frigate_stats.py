"""The Frigate row on Systems, from mocked /api/stats payloads."""

import asyncio
from types import SimpleNamespace

from basil.cos.camerawatch import CameraWatch, stats_line


def payload(ms=9.4, skipped=0.0):
    return {"detectors": {"coral": {"inference_speed": ms, "pid": 7}},
            "cameras": {"front_porch": {"camera_fps": 5.1, "skipped_fps": skipped}},
            "cpu_usages": {"frigate.full_system": {"cpu": "12.4", "mem": "30"}}}


def test_a_healthy_frigate_shows_its_numbers() -> None:
    assert stats_line(payload()) == {"name": "Frigate", "ok": True,
                                     "detail": "coral 9 ms · front porch 5 fps · CPU 12%"}


def test_slow_detection_is_amber() -> None:
    line = stats_line(payload(ms=82))
    assert not line["ok"] and line["error"] == "detection is slow (coral 82 ms)"
    assert stats_line(payload(ms=50))["ok"]  # over 50, not at it


def test_a_camera_skipping_frames_is_amber() -> None:
    line = stats_line(payload(skipped=1.5))
    assert not line["ok"] and line["error"] == "front porch is skipping 1.5 frames a second"


def test_a_payload_missing_its_parts_does_not_crash() -> None:
    assert stats_line({}) == {"name": "Frigate", "ok": True, "detail": "no numbers yet"}
    assert stats_line({"detectors": {"x": None}, "cameras": {"y": {"camera_fps": "?"}}})["ok"]


def test_an_unreachable_frigate_says_so() -> None:
    watch = CameraWatch(None, SimpleNamespace(frigate_url="http://frigate.test"))

    async def down():
        raise OSError("refused")

    watch._stats = down
    line = asyncio.run(watch.systems_line())
    assert line["ok"] is False and line["error"] == "Frigate didn't answer"
