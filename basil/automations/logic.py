"""When a rule fires and whether its conditions hold (D16-7). Pure functions over plain data, so the live engine
and the 14-day dry run use exactly the same code.

A "world" is what a condition needs: the moment, the house state ({rooms, locks, garage, thermostat, mode}), the
presence state and the weather location. Every check answers with a reason in plain words for the history.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

from .rule import DAYS, clock
from .sun import FALLBACK_TEXT, is_dark, sun_event, sun_times


@dataclass
class World:
    moment: datetime
    house: Mapping[str, Any] = field(default_factory=dict)
    presence: str = "unknown"
    lat: float | None = None
    lon: float | None = None
    rooms: Mapping[str, str] = field(default_factory=dict)


def _hm_minutes(hm: str) -> int:
    return int(hm[:2]) * 60 + int(hm[3:])


def time_text(moment: datetime) -> str:
    return clock(moment.strftime("%H:%M"))


def _known(value: Any, yes: str, no: str) -> str | None:
    """A lock or garage that can't be read is neither state, so it never starts a rule or meets a condition."""
    return yes if value is True else no if value is False else None


def device_state(kind: str, ident: str, house: Mapping[str, Any]) -> str | None:
    """The state a rule compares ("on", "locked", "heat" ...), or None when the house doesn't have that device."""
    rooms = house.get("rooms") or {}
    if kind == "light":
        if ident == "all":
            lights = [r.get("light") for r in rooms.values() if isinstance(r.get("light"), Mapping)]
            return None if not lights else "on" if any(bool(li.get("on")) for li in lights) else "off"
        light = (rooms.get(ident) or {}).get("light")
        return None if not isinstance(light, Mapping) else "on" if light.get("on") else "off"
    if kind == "motion":
        room = rooms.get(ident)
        return None if room is None else "on" if room.get("motion") else "off"
    if kind == "door":
        lock = (house.get("locks") or {}).get(ident)
        return None if not isinstance(lock, Mapping) else _known(lock.get("locked"), "locked", "unlocked")
    if kind == "garage":
        garage = house.get("garage")
        return None if not isinstance(garage, Mapping) else _known(garage.get("open"), "open", "closed")
    if kind == "thermostat":
        t = house.get("thermostat")
        return None if not isinstance(t, Mapping) else str(t.get("mode") or "") or None
    if kind == "house_mode":
        return str(house.get("mode") or "") or None
    if kind == "contact":
        door = (house.get("doors") or {}).get(ident)
        return None if not isinstance(door, Mapping) else _known(door.get("open"), "open", "closed")
    if kind == "plug":
        plug = (house.get("switches") or {}).get(ident)
        return None if not isinstance(plug, Mapping) else _known(plug.get("on"), "on", "off")
    if kind == "pc":
        return str(house.get("pc") or "") or None
    return None


def from_device_event(data: Mapping[str, Any]) -> tuple[str, str, str] | None:
    """A ``device.changed`` payload as (rule kind, id, state), or None for kinds rules don't watch."""
    kind, ident, state = str(data.get("kind") or ""), str(data.get("id") or ""), data.get("state") or {}
    if not isinstance(state, Mapping):
        return None
    if kind == "light" and "on" in state:
        return "light", ident, "on" if state.get("on") else "off"
    if kind == "motion" and "motion" in state:
        return "motion", ident, "on" if state.get("motion") else "off"
    if kind == "lock":
        seen = _known(state.get("locked"), "locked", "unlocked")
        return ("door", ident, seen) if seen else None
    if kind == "garage":
        seen = _known(state.get("open"), "open", "closed")
        return ("garage", "garage", seen) if seen else None
    if kind == "thermostat" and state.get("mode"):
        return "thermostat", "thermostat", str(state["mode"])
    if kind == "house_mode" and state.get("mode"):
        return "house_mode", "house", str(state["mode"])
    if kind == "door":  # a contact sensor; Home Assistant says "door" for it and "lock" for a lock
        seen = _known(state.get("open"), "open", "closed")
        return ("contact", ident, seen) if seen else None
    if kind == "switch":
        seen = _known(state.get("on"), "on", "off")
        return ("plug", ident, seen) if seen else None
    if kind == "pc" and "active" in state:
        return "pc", "pc", "active" if state["active"] else "idle"
    return None


def apply_device(house: dict[str, Any], kind: str, ident: str, state: str) -> None:
    """Change a rebuilt house state (the dry run's) the way a ``device.changed`` would."""
    rooms = house.setdefault("rooms", {})
    if kind == "light":
        rooms.setdefault(ident, {}).setdefault("light", {})["on"] = state == "on"
    elif kind == "motion":
        rooms.setdefault(ident, {})["motion"] = state == "on"
    elif kind == "door":
        house.setdefault("locks", {}).setdefault(ident, {})["locked"] = state == "locked"
    elif kind == "garage":
        house["garage"] = {"open": state == "open"}
    elif kind == "thermostat":
        house.setdefault("thermostat", {})["mode"] = state
    elif kind == "house_mode":
        house["mode"] = state
    elif kind == "contact":
        house.setdefault("doors", {}).setdefault(ident, {})["open"] = state == "open"
    elif kind == "plug":
        house.setdefault("switches", {}).setdefault(ident, {})["on"] = state == "on"
    elif kind == "pc":
        house["pc"] = state


def compact_house(house: Mapping[str, Any]) -> dict[str, Any]:
    """Only what rules read: small enough to log once a day for the dry run."""
    out: dict[str, Any] = {"rooms": {}, "locks": {}, "mode": house.get("mode")}
    for key, room in (house.get("rooms") or {}).items():
        light = room.get("light") if isinstance(room, Mapping) else None
        out["rooms"][key] = {"motion": bool(room.get("motion")) if isinstance(room, Mapping) else False}
        if isinstance(light, Mapping):
            out["rooms"][key]["light"] = {"on": bool(light.get("on"))}
    for key, lock in (house.get("locks") or {}).items():
        if isinstance(lock, Mapping):
            out["locks"][key] = {"locked": lock.get("locked")}
    for part, field_ in (("doors", "open"), ("switches", "on")):
        for key, item in (house.get(part) or {}).items():
            if isinstance(item, Mapping):
                out.setdefault(part, {})[key] = {field_: item.get(field_)}
    if isinstance(house.get("garage"), Mapping):
        out["garage"] = {"open": house["garage"].get("open")}
    if isinstance(house.get("thermostat"), Mapping):
        out["thermostat"] = {"mode": house["thermostat"].get("mode")}
    return out


# ------------------------------------------------------------------ triggers
def device_hit(trigger: Mapping[str, Any], kind: str, ident: str, state: str, before: str | None) -> bool:
    """A device trigger fires on the change into its state, not on a repeat of the same state."""
    if trigger.get("type") != "device" or trigger.get("kind") != kind or trigger.get("to") != state:
        return False
    if trigger.get("id") not in (ident, "all") and kind not in ("garage", "thermostat", "house_mode", "pc"):
        return False
    return before != state


def presence_hit(trigger: Mapping[str, Any], state: str, before: str) -> bool:
    """A real change only: after a restart the first sighting comes from "unknown", and nobody has just come home."""
    return trigger.get("type") == "presence" and trigger.get("to") == state and before != state \
        and before in ("home", "away")


def _day_ok(days: list[int], moment: datetime) -> bool:
    return not days or moment.weekday() in days


def minute_hit(trigger: Mapping[str, Any], minute: datetime, lat: float | None, lon: float | None,
               events: Sequence[Mapping[str, Any]] | None = None) -> str | None:
    """For time, sun and calendar triggers: why the rule is due at this minute, or None."""
    kind = trigger.get("type")
    hm = minute.strftime("%H:%M")
    if kind == "time":
        return f"it was {clock(trigger['at'])}" if hm == trigger["at"] and _day_ok(trigger["days"], minute) else None
    if kind == "sun":
        if not _day_ok(trigger["days"], minute):
            return None
        event = sun_event(minute.date(), trigger["event"], lat, lon, minute.tzinfo)
        due = event + timedelta(minutes=int(trigger.get("offset_min") or 0))
        if due.strftime("%Y-%m-%d %H:%M") != minute.strftime("%Y-%m-%d %H:%M"):
            return None
        note = "" if sun_times(minute.date(), lat, lon, minute.tzinfo) else f" ({FALLBACK_TEXT})"
        return f"{trigger['event']} was at {time_text(event)}{note}"
    if kind == "calendar":
        words = str(trigger.get("match") or "").lower()
        for ev in events or []:
            if ev.get("unanswered"):  # someone else's invite the user hasn't said yes to starts nothing
                continue
            title = str(ev.get("title") or "")
            if words and words not in title.lower():
                continue
            raw = ev.get("start") if trigger.get("when") == "start" else ev.get("end")
            try:
                at = datetime.fromisoformat(str(raw))
            except ValueError:
                continue  # an all-day event has a date, not a time
            if at.tzinfo is None and minute.tzinfo is not None:
                at = at.replace(tzinfo=minute.tzinfo)
            due = at + timedelta(minutes=int(trigger.get("offset_min") or 0))
            if due.astimezone(minute.tzinfo).strftime("%Y-%m-%d %H:%M") == minute.strftime("%Y-%m-%d %H:%M"):
                edge = "starts" if trigger.get("when") == "start" else "ends"
                return f"\"{title[:60]}\" {edge} at {time_text(at.astimezone(minute.tzinfo))}"
    return None


def mail_hit(trigger: Mapping[str, Any], mail: Mapping[str, Any]) -> str | None:
    if trigger.get("type") != "mail":
        return None
    who = f"{mail.get('from') or ''} {mail.get('from_addr') or ''}".lower()
    about = f"{mail.get('subject') or ''} {mail.get('snippet') or ''}".lower()
    want_from, want_about = str(trigger.get("from") or "").lower(), str(trigger.get("about") or "").lower()
    if want_from and want_from not in who:
        return None
    if want_about and want_about not in about:
        return None
    return f"mail came from {str(mail.get('from') or 'someone')[:60]}"


# ------------------------------------------------------------------ conditions
def check_condition(cond: Mapping[str, Any], world: World) -> tuple[bool, str]:
    """(holds, why) for one condition. ``why`` explains a failure; for a pass it is empty."""
    kind = cond.get("type")
    moment = world.moment
    if kind in ("dark", "light"):
        dark = is_dark(moment, world.lat, world.lon)
        if (kind == "dark") == dark:
            return True, ""
        times = sun_times(moment.date(), world.lat, world.lon, moment.tzinfo)
        when = f" (sunset {time_text(times[1])})" if times and kind == "dark" else \
            f" (sunrise {time_text(times[0])})" if times else f" ({FALLBACK_TEXT})"
        return False, ("it was still light out" if kind == "dark" else "it was dark out") + when
    if kind == "between":
        now, a, b = moment.hour * 60 + moment.minute, _hm_minutes(cond["start"]), _hm_minutes(cond["end"])
        inside = a <= now < b if a < b else now >= a or now < b
        return (True, "") if inside else (False, f"it was {time_text(moment)}, not between {clock(cond['start'])} and {clock(cond['end'])}")
    if kind == "days":
        if moment.weekday() in cond["days"]:
            return True, ""
        return False, f"it was {DAYS[moment.weekday()]}"
    if kind == "presence":
        if world.presence == cond["is"]:
            return True, ""
        if world.presence not in ("home", "away"):
            return False, "I didn't know whether anyone was home"
        return False, "someone was home" if cond["is"] == "away" else "no one was home"
    if kind == "device":
        state = device_state(cond["kind"], cond["id"], world.house)
        if state == cond["is"]:
            return True, ""
        name = world.rooms.get(cond["id"], str(cond["id"]).replace("_", " "))
        if state is None:
            return False, f"the {name} {cond['kind'].replace('_', ' ')} couldn't be read"
        label = {"light": f"the {name} light", "motion": f"motion in the {name}", "door": f"the {name} door",
                 "garage": "the garage", "thermostat": "the thermostat", "house_mode": "the house mode",
                 "contact": f"the {name}", "plug": f"the {name} plug", "pc": "the PC"}[cond["kind"]]
        return False, f"{label} was {state}"
    return False, "the rule has a condition I don't know"


def check_all(conditions: list[Mapping[str, Any]], world: World) -> tuple[bool, str]:
    for cond in conditions:
        ok, why = check_condition(cond, world)
        if not ok:
            return False, why
    return True, ""
