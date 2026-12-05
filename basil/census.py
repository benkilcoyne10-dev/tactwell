"""House census: what Home Assistant has, by room, and what needs a look. Read-only.

Plain code over HA's own states and areas, no model. It shows under Connections, Going live, answers "what did Home
Assistant find?", and is said once, on the day Home Assistant first answers. Nothing here comes from the simulator:
without a Home Assistant address and token there is no census.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

KEY = "census.first"
DEVICES = ("light", "switch", "lock", "cover", "climate", "binary_sensor", "camera", "media_player", "fan", "vacuum")
CONTROLS = ("light", "lock", "cover", "climate")  # what Basil's device map can hold, plus motion sensors
MOTION = ("motion", "occupancy", "presence")
LOW_BATTERY = 20
# an unnamed device still carries a radio address or a hex serial in its name
_SERIAL = re.compile(r"0x[0-9a-f]{6,}|(?<![0-9a-z])(?=[a-f]*\d)[0-9a-f]{6,}(?![0-9a-z])", re.I)


def read_map(path: str | Path) -> dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mapped(value: Any) -> set[str]:
    if isinstance(value, dict):
        return {e for k, v in value.items() if not str(k).startswith("_") for e in _mapped(v)}
    if isinstance(value, list):
        return {e for v in value for e in _mapped(v)}
    return {value} if isinstance(value, str) else set()


def census(states: list[dict[str, Any]], areas: list[list[Any]] | None,
           entity_map: dict[str, Any] | None = None) -> dict[str, Any]:
    """``areas`` is ``[[area name, [entity ids]]]``, or None when Home Assistant wouldn't list them."""
    room_of = {eid: str(name) for name, ids in areas or [] for eid in ids}
    mapped = _mapped(entity_map or {})
    out: dict[str, Any] = {"devices": 0, "rooms": {}, "no_room": [], "unnamed": [], "unavailable": [],
                           "low_battery": [], "unmapped": [], "areas_read": areas is not None}
    for s in sorted(states, key=lambda s: str(s.get("entity_id", ""))):
        eid = str(s.get("entity_id", ""))
        domain = eid.split(".", 1)[0]
        attrs = s.get("attributes") or {}
        state, kind = str(s.get("state", "")), attrs.get("device_class")
        friendly = str(attrs.get("friendly_name") or "")
        name = friendly or eid
        if kind == "battery" and domain in ("sensor", "binary_sensor"):
            try:
                low = state == "on" if domain == "binary_sensor" else float(state) <= LOW_BATTERY
            except ValueError:
                low = False
            if low:
                out["low_battery"].append(name if domain == "binary_sensor" else f"{name} ({float(state):.0f}%)")
            if state == "unavailable":
                out["unavailable"].append(name)
            continue  # a battery reading belongs to a device, it isn't one
        if domain not in DEVICES:
            continue
        out["devices"] += 1
        if eid in room_of:
            out["rooms"].setdefault(room_of[eid], []).append(name)
        else:
            out["no_room"].append(name)
        if not friendly or _SERIAL.search(friendly):
            out["unnamed"].append(name)
        if state == "unavailable":
            out["unavailable"].append(name)
        if (domain in CONTROLS or (domain == "binary_sensor" and kind in MOTION)) and eid not in mapped:
            out["unmapped"].append(name)
    return out


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def summary(c: dict[str, Any]) -> str:
    where = f" in {_n(len(c['rooms']), 'room')}" if c["areas_read"] else ""
    text = f"Home Assistant has {_n(c['devices'], 'device')}{where}"
    notes = [f"{len(c[key])} {words}" for key, words in
             (("unnamed", "without a clear name"), ("unavailable", "unavailable"), ("low_battery", "low on battery"),
              ("unmapped", "not in Basil's map")) if c[key]]
    return text + (": " + ", ".join(notes) if notes else "") + "."


def rows(c: dict[str, Any]) -> list[dict[str, str]]:
    """The census as Going live rows: the groups that need a look first (an empty one doesn't show), then rooms."""
    def row(id_: str, title: str, status: str, names: list[str], how: str = "") -> dict[str, str]:
        listed = ", ".join(names)
        return {"id": f"census_{id_}", "title": title, "status": status, "detail": listed,
                "how": f"{how} {listed}".strip()}

    out = [{"id": "census_all", "title": "What Home Assistant has", "status": "info", "detail": summary(c),
            "how": "" if c["areas_read"] else "Basil couldn't read Home Assistant's areas, so rooms aren't listed."}]
    for key, title, how in (("unnamed", "Needs a clear name", "Rename these in Home Assistant:"),
                            ("unavailable", "Unavailable", "Not answering right now:"),
                            ("low_battery", "Low battery", ""),
                            ("unmapped", "Not in Basil's map", "Basil can't use these by room yet:")):
        if c[key]:
            out.append(row(key, f"{title} ({len(c[key])})", "warn", c[key], how))
    for room in sorted(c["rooms"]):
        out.append(row(f"room_{room}", f"{room} ({len(c['rooms'][room])})", "info", c["rooms"][room]))
    if c["no_room"] and c["areas_read"]:
        out.append(row("no_room", f"No room yet ({len(c['no_room'])})", "info", c["no_room"]))
    return out


async def live(settings: Any) -> dict[str, Any] | None:
    """The census from Home Assistant right now; None when it isn't set up. Raises when it doesn't answer."""
    from . import setup

    if not (settings.ha_url and settings.ha_token):
        return None
    states = await setup.ha_states(settings.ha_url, settings.ha_token)
    try:
        areas = await setup.ha_areas(settings.ha_url, settings.ha_token)
    except Exception:  # noqa: BLE001  (a non-admin token can't render templates; the rest still stands)
        areas = None
    return census(states, areas, read_map(settings.ha_entity_map))


class FirstCensus:
    """One heads-up on the day Home Assistant first answers, then silent for good."""

    def __init__(self, db: Any, settings: Any) -> None:
        self.db, self.settings = db, settings

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        try:
            first = json.loads(self.db.get_setting(KEY, "") or "null")
        except ValueError:
            first = None
        if not first:
            c = await live(self.settings)
            if not c or not c["devices"]:
                return []
            first = {"day": now.date().isoformat(), "text": summary(c)}
            self.db.set_setting(KEY, json.dumps(first))
        if first.get("day") != now.date().isoformat():
            return []
        text = f"{first['text']} The list is under Connections, Going live."
        return [{"key": "census:first", "kind": "house", "icon": "home", "tone": "glow", "text": text,
                 "short": "Home Assistant answered", "urgent": False, "rank": 5, "say": f"Heads up: {text}"}]
