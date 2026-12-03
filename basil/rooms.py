"""Room modes: an NFC sticker in the gym or kitchen opens the HUD as that room's control panel.

A tag holds a plain link, ``<Basil's address>/?room=gym``. Tapping the phone on it opens the installed HUD
full-screen in that room's mode: big one-tap tiles for what you do there (rest timers and a lift log in the gym,
cooking timers and the grocery list in the kitchen) and the timers already running. Nothing here acts on its
own: tiles either start a timer Basil already knows how to run, run a protocol the user already has, or start a chat
message for him to finish.

Timers can only be started from a room's own tiles (so a link can't set arbitrary ones), and no tile can touch
locks, the alarm or the garage.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

TILE_KINDS = ("timer", "ask", "protocol")
FORBIDDEN_PROTOCOLS = frozenset({"leaving", "lockdown", "home", "goodnight"})  # anything that moves locks or the garage

ROOMS: dict[str, dict[str, Any]] = {
    "gym": {
        "label": "Gym", "icon": "gym", "blurb": "Rest timers, lift log, music.",
        "tiles": [
            {"id": "rest60", "kind": "timer", "label": "Rest 1:00", "seconds": 60, "icon": "bell"},
            {"id": "rest90", "kind": "timer", "label": "Rest 1:30", "seconds": 90, "icon": "bell"},
            {"id": "rest180", "kind": "timer", "label": "Rest 3:00", "seconds": 180, "icon": "bell"},
            {"id": "lift", "kind": "ask", "label": "Log a lift", "prefill": "Log lift: ", "icon": "gym"},
            {"id": "music", "kind": "ask", "label": "Music", "prefill": "Put on my lifting music", "icon": "speaker"},
            {"id": "training", "kind": "protocol", "label": "Training mode", "protocol": "training", "icon": "focus"},
        ],
    },
    "kitchen": {
        "label": "Kitchen", "icon": "home", "blurb": "Cooking timers and lists.",
        "tiles": [
            {"id": "t3", "kind": "timer", "label": "3 min", "seconds": 180, "icon": "bell"},
            {"id": "t5", "kind": "timer", "label": "5 min", "seconds": 300, "icon": "bell"},
            {"id": "t10", "kind": "timer", "label": "10 min", "seconds": 600, "icon": "bell"},
            {"id": "t20", "kind": "timer", "label": "20 min", "seconds": 1200, "icon": "bell"},
            {"id": "grocery", "kind": "ask", "label": "Add to groceries", "prefill": "Add to the grocery list: ",
             "icon": "tasks"},
            {"id": "convert", "kind": "ask", "label": "Convert", "prefill": "Convert ", "icon": "spark"},
        ],
    },
}


def validate(rooms: dict[str, dict[str, Any]] = ROOMS) -> None:
    """Raise if a room config could start something it shouldn't (pinned by the tests)."""
    for key, room in rooms.items():
        ids = [t["id"] for t in room["tiles"]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{key}: duplicate tile ids")
        for tile in room["tiles"]:
            if tile["kind"] not in TILE_KINDS:
                raise ValueError(f"{key}/{tile['id']}: unknown kind {tile['kind']}")
            if tile["kind"] == "timer" and not 5 <= int(tile.get("seconds", 0)) <= 4 * 3600:
                raise ValueError(f"{key}/{tile['id']}: timer out of range")
            if tile["kind"] == "protocol" and tile.get("protocol") in FORBIDDEN_PROTOCOLS:
                raise ValueError(f"{key}/{tile['id']}: room tiles never run lock or garage protocols")


def tag_url(room: str, base: str = "") -> str:
    """What to write on the NFC sticker. With Basil's public address it's a full link; otherwise the path."""
    path = f"/?room={room}"
    return (base.rstrip("/") + path) if base.startswith(("http://", "https://")) else path


def room_list(base: str = "") -> list[dict[str, Any]]:
    return [{"key": k, "label": r["label"], "icon": r["icon"], "blurb": r["blurb"], "tag_url": tag_url(k, base)}
            for k, r in ROOMS.items()]


def room_state(key: str, reminders: Any, clock: Any, gym: Any = None, base: str = "") -> dict[str, Any]:
    room = ROOMS.get(key)
    if room is None:
        raise KeyError(f"no room mode called {key!r}")
    now = clock.now().timestamp()
    timers = [{"id": r["id"], "label": r["text"], "due_at": r["due_at"], "left_s": max(0, round(r["due_at"] - now))}
              for r in reminders.list() if r.get("kind") == "timer"]
    out: dict[str, Any] = {"key": key, **{k: v for k, v in room.items()}, "timers": timers,
                           "tag_url": tag_url(key, base)}
    if key == "gym" and gym is not None:
        try:
            active = gym.active()
        except Exception:  # noqa: BLE001
            active = None
        out["session"] = {"client": active.get("client", "")} if active else None
    return out


def start_tile_timer(key: str, tile_id: str, reminders: Any, clock: Any) -> dict[str, Any]:
    room = ROOMS.get(key)
    if room is None:
        raise KeyError(f"no room mode called {key!r}")
    tile = next((t for t in room["tiles"] if t["id"] == tile_id), None)
    if tile is None or tile["kind"] != "timer":
        raise ValueError("that tile isn't a timer")
    label = f"{room['label']} {tile['label'].lower()}" if tile["label"][0].isdigit() else tile["label"]
    return reminders.add(label, clock.now() + timedelta(seconds=int(tile["seconds"])), kind="timer")


validate()
