"""A quiet motion or door sensor, or a battery under 15%, is named once, with its room (BACKLOG §23). Read-only.

Quiet means unavailable for an hour, or nothing reported for 48 hours while another mapped sensor has. It shows in
heads-up on the day Basil first finds it, then stays silent until the sensor has come back and gone quiet again. A low battery works the same way, until it reads
25% (replaced or charged).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from .. import census, setup

KEY = "sensorwatch.silent"
BATTERY_KEY = "sensorwatch.battery"
LOW, FULL_AGAIN = 15, 25  # the gap keeps a reading that wobbles around 15% from being said twice
QUIET = timedelta(hours=48)
BLIP = timedelta(hours=1)  # unavailable for less than this is a restart, not a dead sensor
# shortcut: things the user charges themselves are told apart by name; use HA's device registry if one slips through
_HIS_OWN = re.compile(r"phone|pixel|ipad|tablet|galaxy|watch|laptop", re.I)


# "are any sensors offline?", "are any batteries low?": sensors and batteries only, "anything offline" is wider
_ASK_QUIET = re.compile(r"(?:are|is) (?:any|one) (?:of (?:my|the) )?(?:(?:motion|door) )?sensors? (?:offline|down|dead|unavailable)"
                        r"|are all (?:of )?(?:my |the )?sensors (?:online|working|reporting)", re.I)
_ASK_LOW = re.compile(r"are any (?:of the )?batteries (?:low|dying|running (?:low|out))|is anything low on batter(?:y|ies)"
                      r"|(?:do )?any (?:sensors? )?need (?:new )?batter(?:y|ies)", re.I)


def mapped_sensors(entity_map: dict[str, Any]) -> dict[str, str]:
    """``{entity id: spoken name}`` for the motion and door sensors in Basil's device map."""
    out: dict[str, str] = {}
    for room, entities in (entity_map.get("rooms") or {}).items():
        if isinstance(entities, dict) and entities.get("motion"):
            out[str(entities["motion"])] = f"{str(room).replace('_', ' ')} motion sensor"
    for door, eid in (entity_map.get("doors") or {}).items():
        if not str(door).startswith("_") and isinstance(eid, str):
            name = str(door).replace("_", " ")
            out[eid] = f"{name} sensor" if name.endswith("door") else f"{name} door sensor"
    return out


def _heard(state: dict[str, Any]) -> datetime | None:
    stamps = []
    for key in ("last_reported", "last_updated", "last_changed"):
        try:
            stamps.append(datetime.fromisoformat(str(state[key]).replace("Z", "+00:00")).astimezone())
        except (KeyError, ValueError):
            pass
    return max(stamps, default=None)


def silent(states: list[dict[str, Any]], entity_map: dict[str, Any], now: datetime) -> dict[str, str]:
    """``{entity id: sentence}`` for every mapped sensor that is quiet right now."""
    now = now.astimezone()
    by_id = {s.get("entity_id"): s for s in states}
    sensors = {eid: (name, by_id[eid], _heard(by_id[eid]))
               for eid, name in mapped_sensors(entity_map).items() if eid in by_id}
    alive = any(s.get("state") != "unavailable" and seen and now - seen <= QUIET for _, s, seen in sensors.values())
    out: dict[str, str] = {}
    for eid, (name, state, seen) in sensors.items():
        if seen is None:
            continue
        day = f"{seen:%A}, {seen:%b} {seen.day}"
        if state.get("state") == "unavailable":
            if now - seen >= BLIP:
                out[eid] = f"The {name} has been unavailable in Home Assistant since {day}."
        elif now - seen > QUIET and alive:
            out[eid] = f"The {name} has reported nothing since {day}, while other sensors have."
    return out


def batteries(states: list[dict[str, Any]], areas: list[list[Any]] | None) -> tuple[dict[str, str], set[str]]:
    """``({entity id: sentence}, {entity ids that read healthy again})``. Phones and watches are left out."""
    room_of = {eid: str(name) for name, ids in areas or [] for eid in ids}
    low: dict[str, str] = {}
    fine: set[str] = set()
    for s in states:
        eid, attrs = str(s.get("entity_id", "")), s.get("attributes") or {}
        domain, state = eid.split(".", 1)[0], str(s.get("state", ""))
        name = str(attrs.get("friendly_name") or eid)
        if attrs.get("device_class") != "battery" or _HIS_OWN.search(f"{eid} {name}"):
            continue
        name = re.sub(r"\s+battery( level)?$", "", name, flags=re.I)
        where = f" in the {room_of[eid]}" if eid in room_of else ""
        if domain == "binary_sensor":
            if state == "on":
                low[eid] = f"The {name} battery{where} is low."
            elif state == "off":
                fine.add(eid)
        elif domain == "sensor":
            try:
                level = float(state)
            except ValueError:
                continue
            if level < LOW:
                low[eid] = f"The {name} battery{where} is at {level:.0f}%."
            elif level >= FULL_AGAIN:
                fine.add(eid)
    return low, fine


class SensorWatch:
    def __init__(self, db: Any, settings: Any) -> None:
        self.db, self.settings = db, settings

    def _first_day(self, key: str, found: dict[str, str], recovered: set[str], today: str) -> dict[str, str]:
        """The findings first seen today; one is forgotten only once it reads healthy again."""
        try:
            said = json.loads(self.db.get_setting(key, "") or "{}")
        except ValueError:
            said = {}
        said = {eid: day for eid, day in said.items() if eid not in recovered}
        for eid in found:
            said.setdefault(eid, today)
        self.db.set_setting(key, json.dumps(said))
        return {eid: text for eid, text in found.items() if said[eid] == today}

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        if not (self.settings.ha_url and self.settings.ha_token):
            return []
        states = await setup.ha_states(self.settings.ha_url, self.settings.ha_token)
        today = now.date().isoformat()
        quiet = silent(states, census.read_map(self.settings.ha_entity_map), now)
        back = {s.get("entity_id") for s in states if s.get("state") != "unavailable"} - set(quiet)
        low, fine = batteries(states, None)
        if low:
            try:
                low, fine = batteries(states, await setup.ha_areas(self.settings.ha_url, self.settings.ha_token))
            except Exception:  # noqa: BLE001  (a non-admin token can't list areas; the name still stands)
                pass
        found = [("silent", eid, text, "A sensor went quiet")
                 for eid, text in self._first_day(KEY, quiet, back, today).items()]
        found += [("battery", eid, text, "A battery is running out")
                  for eid, text in self._first_day(BATTERY_KEY, low, fine, today).items()]
        return [{"key": f"sensor:{what}:{eid}", "kind": "house", "icon": "home", "tone": "glow", "text": text,
                 "short": short, "urgent": False, "rank": 5, "say": f"Heads up: {text}"}
                for what, eid, text, short in found]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        """The answer now, from live Home Assistant; without it, or with nothing to read, the model takes it."""
        asked = text.strip(" .?!")
        low_ask = bool(_ASK_LOW.fullmatch(asked))
        if not (person and (low_ask or _ASK_QUIET.fullmatch(asked)) and self.settings.ha_url and self.settings.ha_token):
            return None
        try:
            states = await setup.ha_states(self.settings.ha_url, self.settings.ha_token)
        except Exception:  # noqa: BLE001  (unreachable: never answer "all fine" from nothing)
            return None
        if low_ask:
            if not any((s.get("attributes") or {}).get("device_class") == "battery" for s in states):
                return None
            low, _ = batteries(states, None)
            return " ".join(low.values()) or f"No house battery reads under {LOW}%.", "batteries"
        entity_map = census.read_map(self.settings.ha_entity_map)
        names = mapped_sensors(entity_map)
        if not names:
            return None
        quiet = silent(states, entity_map, datetime.now().astimezone())
        state_of = {s.get("entity_id"): s.get("state") for s in states}
        for eid, name in names.items():
            if eid not in state_of:
                quiet[eid] = f"The {name} isn't in Home Assistant."
            elif state_of[eid] == "unavailable" and eid not in quiet:
                quiet[eid] = f"The {name} is unavailable right now."
        return " ".join(quiet.values()) or f"All {len(names)} motion and door sensors are reporting.", "sensors"
