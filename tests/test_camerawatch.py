from datetime import datetime, timedelta
from types import SimpleNamespace

from basil.cos.camerawatch import CameraWatch, watch

START = datetime(2026, 12, 10, 12, 0)


def at(seen, minutes, fps):
    return watch(seen, {"cameras": {"front_porch": {"camera_fps": fps}}}, START + timedelta(minutes=minutes))


def test_a_dropped_camera_is_named_after_two_minutes_and_again_when_back() -> None:
    seen, items = at({}, 0, 0)
    assert not items
    seen, items = at(seen, 1, 0)
    assert not items
    seen, down = at(seen, 3, 0)
    assert down[0]["text"] == "The front porch camera has sent no video since 12:00 PM."
    seen, again = at(seen, 30, 0)
    assert again[0]["key"] == down[0]["key"]  # the same line, so it is said once
    seen, back = at(seen, 40, 5)
    assert back[0]["text"] == "The front porch camera is sending video again, as of 12:40 PM."
    seen, later = at(seen, 50, 5)
    assert later[0]["key"] == back[0]["key"]
    seen, tomorrow = at(seen, 60 * 24, 5)
    assert not tomorrow and not seen


def test_a_blip_and_a_healthy_camera_say_nothing() -> None:
    seen, _ = at({}, 0, 0)
    seen, items = at(seen, 1, 5)
    assert not items and not seen


def test_a_second_drop_is_a_new_line() -> None:
    seen, _ = at({}, 0, 0)
    seen, _ = at(seen, 5, 5)
    seen, items = at(seen, 10, 0)
    assert not items
    seen, items = at(seen, 13, 0)
    assert "12:10 PM" in items[0]["text"]


async def test_no_frigate_means_no_call() -> None:
    assert await CameraWatch(None, SimpleNamespace(frigate_url="")).heads_up(START) == []
