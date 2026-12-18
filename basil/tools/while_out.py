"""What happened while the user was out: door and motion changes from Home Assistant's history, grouped by room.

Read-only. The house's own history is the only source, so when it can't be read (simulator, Home Assistant down,
nothing recorded) the answer says that plainly and never guesses "nothing happened".
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from urllib.parse import quote

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

MAX_TIMES = 6  # times listed per room or door; the count always covers all of them
_AGO = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(minute|min|hour|hr|day)s?\s*ago\s*$", re.I)
_UNIT = {"minute": "minutes", "min": "minutes", "hour": "hours", "hr": "hours", "day": "days"}


def parse_moment(text: str | None, now: datetime) -> datetime | None:
    """An ISO time ("2026-12-11T15:30", read as local when it has no zone) or "3 hours ago"; None if neither."""
    if not text:
        return None
    ago = _AGO.match(str(text))
    if ago:
        return now - timedelta(**{_UNIT[ago.group(2).lower()]: float(ago.group(1))})
    try:
        moment = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=now.tzinfo)


def watched(entity_map: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """entity id -> (kind, name) for every motion sensor and door contact in the entity map."""
    found: dict[str, tuple[str, str]] = {}
    for room, entities in (entity_map.get("rooms") or {}).items():
        if entities.get("motion"):
            found[entities["motion"]] = ("motion", room)
    for door, entity in (entity_map.get("doors") or {}).items():
        found[entity] = ("door", door)
    return found


def _time(stamp: str, tz: tzinfo) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz)
    except ValueError:
        return None


def summarize(history: list[list[dict[str, Any]]], entity_map: dict[str, Any], since: datetime, until: datetime,
              tz: tzinfo | None = None) -> dict[str, Any]:
    """Group the changes inside [since, until] by room: motion starts, doors opened and closed. Pure."""
    tz = tz or since.tzinfo or timezone.utc
    names = watched(entity_map)
    rooms: dict[str, dict[str, Any]] = {}
    for series in history:
        for row in series:
            kind_name = names.get(row.get("entity_id", ""))
            when = _time(str(row.get("last_changed") or ""), tz)
            if kind_name is None or when is None or not since <= when <= until:
                continue
            kind, name = kind_name
            state = row.get("state")
            if state not in ("on", "off"):  # unavailable and unknown are the sensor's trouble, not an event
                continue
            if kind == "motion" and state != "on":
                continue
            what = "motion" if kind == "motion" else ("opened" if state == "on" else "closed")
            room = rooms.setdefault(name, {"room": name.replace("_", " "), "events": {}})
            room["events"].setdefault(what, []).append(when)
    out = []
    for name, room in sorted(rooms.items(), key=lambda kv: min(min(t) for t in kv[1]["events"].values())):
        events = {}
        for what, times in room["events"].items():
            times.sort()
            events[what] = {"count": len(times), "times": [t.strftime("%H:%M") for t in times[:MAX_TIMES]],
                            "more": max(0, len(times) - MAX_TIMES)}
        out.append({"room": room["room"], "events": events})
    return {"rooms": out, "since": since.isoformat(timespec="minutes"), "until": until.isoformat(timespec="minutes"),
            "quiet": not out}


def say(result: dict[str, Any]) -> str:
    """One plain line per room, for voice or text."""
    if result.get("quiet"):
        return "Home Assistant recorded no door or motion changes in that time."
    lines = []
    for room in result["rooms"]:
        parts = []
        for what, e in room["events"].items():
            times = ", ".join(e["times"]) + (f" and {e['more']} more" if e["more"] else "")
            parts.append(f"{what} {e['count']}x ({times})")
        lines.append(f"{room['room'].capitalize()}: " + "; ".join(parts))
    return "\n".join(lines)


def register_while_out_tools(registry: ToolRegistry, hardware: Any, clock: Any = None) -> None:
    home = hardware.home

    async def what_happened(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        now = (clock.now() if clock is not None else datetime.now()).astimezone()
        since = parse_moment(args.get("since"), now)
        until = parse_moment(args.get("until"), now) or now
        if since is None:
            return {"status": "need_time", "message": "Say when the user left, like '3 hours ago' or '2026-12-11T15:30'."}
        if until <= since:
            return {"status": "need_time", "message": "The end of that window is before its start."}
        fetch = getattr(home, "_get", None)
        entity_map = getattr(home, "map", None)
        if getattr(home, "mode", "") != "live" or fetch is None or not entity_map:
            return {"status": "no_history", "message": "The house isn't connected to Home Assistant, so there's no "
                    "history to read. I won't guess."}
        ids = sorted(watched(entity_map))
        if not ids:
            return {"status": "no_history", "message": "No motion sensors or door contacts are set up to look at."}
        utc = timezone.utc
        path = (f"/api/history/period/{quote(since.astimezone(utc).strftime('%Y-%m-%dT%H:%M:%S+00:00'), safe='')}"
                f"?filter_entity_id={','.join(ids)}&end_time={quote(until.astimezone(utc).strftime('%Y-%m-%dT%H:%M:%S+00:00'), safe='')}"
                "&minimal_response&no_attributes")
        try:
            history = await fetch(path)
        except Exception as exc:  # Home Assistant down, token rejected, timeout: say so, never "nothing happened"
            return {"status": "no_history", "message": f"I couldn't read Home Assistant's history ({type(exc).__name__}), "
                    "so I can't say what happened."}
        if not history or not isinstance(history, list):
            return {"status": "no_history", "message": "Home Assistant has no history for those sensors in that time."}
        result = summarize(history, entity_map, since, until, now.tzinfo)
        return {"status": "ok", **result, "summary": say(result)}

    registry.register(Tool(
        "what_happened_while_out",
        "Door and motion changes at home between two times, grouped by room with times, from Home Assistant's history. "
        "Use for 'what happened while I was out?'. since: when the user left ('3 hours ago' or ISO time); until: optional.",
        obj_schema({"since": {"type": "string"}, "until": {"type": "string"}}, ["since"]),
        what_happened, category="house", skill_callable=True, timeout_s=30))
