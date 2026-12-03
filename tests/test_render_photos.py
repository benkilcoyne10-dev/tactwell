"""Simulator cameras use real house photos when they exist, and still react to the house state."""
from __future__ import annotations

import io
from datetime import datetime

from PIL import Image

from basil.hal import render

STATE = {"rooms": {"porch": {"light": {"on": False}}}, "locks": {"front": {"locked": True}}, "garage": {"open": False}}


def _photo(tmp_path):
    img = Image.new("RGB", (1280, 853), (200, 120, 110))
    img.save(tmp_path / "front_exterior.jpg")
    render.set_photo_dir(tmp_path)


def _px(jpeg: bytes, xy):
    return Image.open(io.BytesIO(jpeg)).convert("RGB").getpixel(xy)


def test_drawings_without_photos(tmp_path):
    render.set_photo_dir(tmp_path)  # empty folder
    frame = render.render_scene("front_porch", STATE, {}, datetime(2026, 11, 26, 14))
    assert Image.open(io.BytesIO(frame)).size == (render.W, render.H)


def test_photo_frames_change_with_the_house(tmp_path):
    _photo(tmp_path)
    try:
        day = render.render_scene("front_porch", STATE, {}, datetime(2026, 11, 26, 14))
        night = render.render_scene("front_porch", STATE, {}, datetime(2026, 11, 26, 23))
        assert sum(_px(day, (320, 60))) > sum(_px(night, (320, 60))) + 150  # night is much darker
        with_package = render.render_scene("front_porch", STATE, {"package": True}, datetime(2026, 11, 26, 14))
        assert with_package != day
        closed = render.render_scene("garage", STATE, {}, datetime(2026, 11, 26, 14))
        opened = render.render_scene("garage", {**STATE, "garage": {"open": True}}, {}, datetime(2026, 11, 26, 14))
        cx, cy = render.W // 2, render.H // 2
        assert sum(_px(opened, (cx, cy))) < sum(_px(closed, (cx, cy))) - 200  # the open door is a dark hole
        # Cameras without a photo still draw
        assert Image.open(io.BytesIO(render.render_scene("gym", STATE, {}, datetime(2026, 11, 26, 14)))).size == (640, 360)
    finally:
        render.set_photo_dir(None)
