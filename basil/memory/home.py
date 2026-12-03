"""The home map: floors, rooms, doors and what's next to what (data/home_layout.json).

Basil gets a compact text version in its system prompt so it can reason about the house
("the bedroom is upstairs, so…", "the back door is off the kitchen"), and the HUD draws it.
The file is personal and git-ignored. Rooms carry ``device_room`` when a light or motion
sensor in the hardware layer belongs to them.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def load_home_layout(path: str | Path) -> dict[str, Any] | None:
    p = Path(path)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("home layout %s is unreadable: %s", p, exc)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("floors"), list):
        log.warning("home layout %s has no floors list; ignoring it", p)
        return None
    return data


def layout_prompt(layout: dict[str, Any] | None) -> str:
    """A short description of the house for the system prompt."""
    if not layout:
        return ""
    names: dict[str, str] = {}
    lines = [f"The house ({layout.get('name', 'home')}):"]
    for key, value in (layout.get("facts") or {}).items():
        lines.append(f"- {key}: {value}")
    for floor in layout["floors"]:
        parts = []
        for room in floor.get("rooms", []):
            names[room["id"]] = room["name"]
            if room.get("kind") == "building":
                continue
            bits = [room["name"]]
            if room.get("size"):
                bits.append(f"{room['size']} ft")
            if room.get("notes"):
                bits.append(room["notes"])
            if room.get("device_room"):
                bits.append(f"devices: {room['device_room']}")
            parts.append(" (".join([bits[0], "; ".join(bits[1:])]) + ")" if len(bits) > 1 else bits[0])
        lines.append(f"- {floor['name']}: " + ", ".join(parts))
    doors = [f"{d['name']} ({' to '.join(names.get(b, b) for b in d.get('between', []))})" for d in layout.get("doors", [])]
    if doors:
        lines.append("- doors: " + "; ".join(doors))
    adjacent = [f"{names.get(a, a)}-{names.get(b, b)}" for a, b in layout.get("adjacent", [])]
    if adjacent:
        lines.append("- connected: " + ", ".join(adjacent))
    lines.append("Room sizes come from the listing; room positions are approximate.")
    return "\n".join(lines)
