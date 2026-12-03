"""Draw simulated camera frames from the virtual house state with Pillow.

These are deliberately simple illustrations, but they change when the house
changes (garage opens, a package lands on the porch), so the real vision
pipeline and Claude Vision can be exercised end to end without a camera.
"""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

W, H = 640, 360

# Real photos of the house (data/home_photos), when present, replace the drawings for the cameras
# that can see what the photo shows. Coordinates are in the photo's own pixels (1280 x 853 listing shot).
PHOTO_DIR: Path | None = None
CAMERA_PHOTOS: dict[str, dict[str, Any]] = {
    "front_porch": {"file": "front_exterior.jpg", "crop": (330, 270, 790, 610),
                    "door": (585, 383, 640, 497), "light": (437, 398), "step": (560, 500)},
    "garage": {"file": "front_exterior.jpg", "crop": (650, 250, 1250, 650),
               "door": (760, 365, 1090, 505)},
}


def set_photo_dir(path: str | Path | None) -> None:
    global PHOTO_DIR
    PHOTO_DIR = Path(path) if path else None
    _photo.cache_clear()


from functools import lru_cache  # noqa: E402


@lru_cache(maxsize=8)
def _photo(name: str) -> Image.Image | None:
    if PHOTO_DIR is None or not (PHOTO_DIR / name).is_file():
        return None
    try:
        return Image.open(PHOTO_DIR / name).convert("RGB")
    except OSError:
        return None


def _from_photo(camera_id: str, state: dict[str, Any], scene: dict[str, Any], moment: datetime,
                night: bool) -> Image.Image | None:
    spec = CAMERA_PHOTOS.get(camera_id)
    if spec is None:
        return None
    photo = _photo(spec["file"])
    if photo is None:
        return None
    x0, y0, x1, y1 = spec["crop"]
    image = photo.crop((x0, y0, x1, y1)).resize((W, H), Image.LANCZOS)
    sx, sy = W / (x1 - x0), H / (y1 - y0)

    def at(px: float, py: float) -> tuple[int, int]:
        return int((px - x0) * sx), int((py - y0) * sy)

    if night:  # a dark, blue, slightly noisy night frame like a real camera's
        image = ImageEnhance.Brightness(image).enhance(0.22)
        image = ImageEnhance.Color(image).enhance(0.35)
        tint = Image.new("RGB", (W, H), (20, 30, 60))
        image = Image.blend(image, tint, 0.25)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    height = (spec.get("door", (0, 0, 0, 120))[3] - spec.get("door", (0, 0, 0, 0))[1]) * sy  # people are ~door height

    if camera_id == "front_porch":
        lx, ly = at(*spec["light"])
        if state["rooms"].get("porch", {}).get("light", {}).get("on", False):
            rings = ((150, 40), (90, 60), (40, 110), (12, 230)) if night else ((22, 50), (9, 200))
            for radius, alpha in rings:
                draw.ellipse([lx - radius, ly - radius, lx + radius, ly + radius], fill=(255, 220, 150, alpha))
        dx0, dy0, dx1, dy1 = spec["door"]
        kx, ky = at(dx1 - 8, (dy0 + dy1) / 2)
        locked = state["locks"].get("front", {}).get("locked", True)
        draw.ellipse([kx - 4, ky - 4, kx + 4, ky + 4], fill=(220, 200, 60, 255) if locked else (230, 80, 60, 255))
        stx, sty = at(*spec["step"])
        if scene.get("package"):
            w = int(height * 0.38)
            draw.rectangle([stx - w // 2, sty - int(w * 0.66), stx + w // 2, sty], fill=(176, 128, 72, 255), outline=(90, 60, 30, 255), width=2)
            draw.line([stx, sty - int(w * 0.66), stx, sty], fill=(230, 210, 150, 255), width=4)
        if scene.get("courier"):
            _person_scaled(draw, stx - int(height * 0.5), sty + 4, height, vest=(240, 120, 20))
        if scene.get("visitor"):
            _person_scaled(draw, stx - int(height * 0.35), sty + 4, height, color=(70, 90, 140))
        label = "FRONT PORCH"
    else:  # garage
        gx0, gy0 = at(spec["door"][0], spec["door"][1])
        gx1, gy1 = at(spec["door"][2], spec["door"][3])
        if state["garage"].get("open"):
            draw.rectangle([gx0, gy0 + int((gy1 - gy0) * 0.12), gx1, gy1], fill=(18, 18, 22, 255))
            draw.rectangle([gx0 + 20, gy1 - int((gy1 - gy0) * 0.45), gx1 - 20, gy1], fill=(48, 50, 56, 255))  # gym gear in the dark
        if scene.get("garage_intruder"):
            _person_scaled(draw, (gx0 + gx1) // 2, gy1, height, color=(20, 20, 20))
        label = "GARAGE"
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    if night:
        image = image.filter(ImageFilter.GaussianBlur(0.6))
    _stamp(ImageDraw.Draw(image), label, moment)
    return image


def _person_scaled(draw: ImageDraw.ImageDraw, x: int, feet: int, height: float, color=(40, 40, 60), vest=None) -> None:
    h = max(40, int(height))
    head = int(h * 0.13)
    body_top, legs_top = feet - int(h * 0.86), feet - int(h * 0.42)
    draw.ellipse([x - head, body_top - head * 2, x + head, body_top], fill=(220, 180, 150, 255))
    draw.rectangle([x - int(h * 0.17), body_top, x + int(h * 0.17), legs_top], fill=(*(vest or color), 255))
    draw.rectangle([x - int(h * 0.14), legs_top, x - int(h * 0.02), feet], fill=(30, 30, 50, 255))
    draw.rectangle([x + int(h * 0.02), legs_top, x + int(h * 0.14), feet], fill=(30, 30, 50, 255))


def _sky(draw: ImageDraw.ImageDraw, night: bool) -> None:
    top = (12, 16, 40) if night else (135, 185, 235)
    draw.rectangle([0, 0, W, H // 2], fill=top)
    draw.rectangle([0, H // 2, W, H], fill=(40, 48, 40) if night else (96, 140, 80))


def _stamp(draw: ImageDraw.ImageDraw, label: str, moment: datetime) -> None:
    draw.rectangle([0, H - 22, W, H], fill=(0, 0, 0))
    draw.text((8, H - 18), f"{label}  {moment.strftime('%Y-%m-%d %H:%M:%S')}", fill=(230, 230, 230))


def _person(draw: ImageDraw.ImageDraw, x: int, y: int, color=(40, 40, 60), vest=None) -> None:
    draw.ellipse([x - 16, y - 120, x + 16, y - 88], fill=(220, 180, 150))
    draw.rectangle([x - 26, y - 88, x + 26, y - 20], fill=vest or color)
    draw.rectangle([x - 22, y - 20, x - 4, y + 30], fill=(30, 30, 50))
    draw.rectangle([x + 4, y - 20, x + 22, y + 30], fill=(30, 30, 50))


def _package(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    draw.rectangle([x, y, x + 90, y + 60], fill=(176, 128, 72), outline=(90, 60, 30), width=3)
    draw.line([x + 45, y, x + 45, y + 60], fill=(230, 210, 150), width=6)
    draw.text((x + 8, y + 22), "PARCEL", fill=(60, 40, 20))


def render_scene(camera_id: str, state: dict[str, Any], scene: dict[str, Any], moment: datetime) -> bytes:
    night = moment.hour >= 20 or moment.hour < 6
    real = _from_photo(camera_id, state, scene, moment, night)
    if real is not None:
        buffer = io.BytesIO()
        real.save(buffer, format="JPEG", quality=85)
        return buffer.getvalue()
    image = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(image)
    _sky(draw, night)
    if camera_id == "front_porch":
        porch_light = state["rooms"].get("porch", {}).get("light", {}).get("on", False)
        draw.rectangle([180, 60, 460, 300], fill=(150, 120, 100))
        door_color = (90, 40, 30)
        draw.rectangle([280, 120, 360, 300], fill=door_color)
        locked = state["locks"].get("front", {}).get("locked", True)
        draw.ellipse([345, 205, 355, 215], fill=(220, 200, 60) if locked else (230, 80, 60))
        if porch_light:
            draw.ellipse([300, 70, 340, 100], fill=(255, 240, 170))
        if scene.get("package"):
            _package(draw, 380, 240)
        if scene.get("courier"):
            _person(draw, 230, 300, vest=(240, 120, 20))
        if scene.get("visitor"):
            _person(draw, 250, 300, color=(70, 90, 140))
        _stamp(draw, "FRONT PORCH", moment)
    elif camera_id == "garage":
        draw.rectangle([120, 60, 520, 310], fill=(170, 170, 175))
        if state["garage"].get("open"):
            draw.rectangle([170, 120, 470, 310], fill=(25, 25, 30))
            draw.rectangle([200, 230, 440, 300], fill=(60, 60, 70))
            draw.text((240, 140), "GARAGE OPEN", fill=(255, 90, 90))
        else:
            for row in range(120, 310, 24):
                draw.rectangle([170, row, 470, row + 20], fill=(215, 215, 220), outline=(150, 150, 155))
        if scene.get("garage_intruder"):
            _person(draw, 300, 300, color=(20, 20, 20))
        _stamp(draw, "GARAGE", moment)
    elif camera_id == "backyard":
        locked = state["locks"].get("back", {}).get("locked", True)
        draw.rectangle([60, 80, 300, 300], fill=(160, 130, 110))
        draw.rectangle([140, 150, 210, 300], fill=(120, 70, 40) if locked else (40, 20, 10))
        if not locked:
            draw.text((120, 130), "DOOR UNLOCKED", fill=(255, 90, 90))
        if scene.get("animal"):
            draw.ellipse([420, 250, 500, 290], fill=(120, 90, 60))
            draw.ellipse([490, 240, 515, 262], fill=(120, 90, 60))
        _stamp(draw, "BACKYARD", moment)
    elif camera_id == "gym":
        draw.rectangle([0, 0, W, H], fill=(55, 55, 60))
        draw.rectangle([0, 280, W, H], fill=(25, 25, 25))  # rubber mats
        draw.rectangle([80, 120, 100, 280], fill=(120, 120, 130))  # rack
        draw.rectangle([220, 120, 240, 280], fill=(120, 120, 130))
        draw.line([60, 160, 260, 160], fill=(200, 200, 210), width=6)
        if scene.get("gym_people"):
            _person(draw, 380, 300, color=(30, 120, 80))
            _person(draw, 470, 300, color=(120, 40, 40))
        _stamp(draw, "HOME GYM", moment)
    else:
        draw.text((20, 20), camera_id, fill=(255, 255, 255))
        _stamp(draw, camera_id.upper(), moment)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()
