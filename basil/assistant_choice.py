"""The assistant's chosen name and look: asked on the first run, changeable in Settings."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import brand
from .feedback import TOLD_KEY
from .voice.wakeword import for_name

# drawn by the HUD (hud/src/components/Avatar.tsx); "mark" is the product's own
AVATARS = ("mark", "leaf", "orbit", "house", "wave", "sprout", "lantern", "owl", "moon", "kite", "pebble", "acorn")


def read(app: Any) -> dict[str, Any]:
    name = brand.assistant()
    avatar = app.db.get_setting("assistant.avatar", "mark")
    own_model = Path(app.settings.wake_model).suffix.lower() == ".onnx" if app.settings.wake_model else False
    note = ("Your own wake-word model only knows the word it was trained on. A new name does not "
            "change that.") if own_model else ""
    return {"name": name, "product": brand.NAME, "avatar": avatar if avatar in AVATARS else "mark",
            "avatars": list(AVATARS), "asked": bool(app.db.get_setting("assistant.asked")),
            "wake_phrase": f"Hey {name}", "wake_note": note,
            "wake_words": list(brand.spoken_forms()),  # as a phone's own speech model writes the name
            "max_length": brand.NAME_MAX}


def save(app: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Everything is checked before anything is written, so a refused request changes nothing."""
    name = brand.check_name(data["name"]) if "name" in data else None
    avatar = data.get("avatar")
    if "avatar" in data and avatar not in AVATARS:
        raise ValueError("Pick one of the built-in avatars.")
    if name is None and avatar is None and data.get("skip") is not True:
        raise ValueError("Send a name, an avatar, or skip.")
    if name is not None:
        app.db.set_setting("assistant.name", brand.set_assistant(name))
        app.voice.wake = for_name(brand.assistant(), bool(getattr(app.settings, "wake_by_name", False)))
    if avatar is not None:
        app.db.set_setting("assistant.avatar", avatar)
    if data.get("install_count_told") is True:  # the welcome card named the count; in one request, as the page reloads next
        app.db.set_setting(TOLD_KEY, "1")
    app.db.set_setting("assistant.asked", "1")
    return read(app)
