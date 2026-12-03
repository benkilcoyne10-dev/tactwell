"""House facts: the things you need in a hurry or twice a year at the new place (water main shutoff,
breaker panel, furnace filter size...). The user fills each one once; Basil answers by voice ("where's the water
shutoff?"). Only what the user wrote is ever said; an empty fact is "not filled in yet", never a guess.
"""
from __future__ import annotations

import json
import re
from typing import Any

KEY = "house.facts"
FACTS: list[dict[str, Any]] = [
    {"key": "water_shutoff", "label": "Water main shutoff", "hint": "e.g. basement, north wall behind the water heater",
     "words": ["water main", "water shutoff", "shut off the water", "shutoff valve", "main valve", "water valve"]},
    {"key": "breaker_panel", "label": "Breaker panel", "hint": "where it is, and which breaker is the kitchen",
     "words": ["breaker", "panel", "fuse", "circuit"]},
    {"key": "furnace_filter", "label": "Furnace filter size", "hint": "e.g. 16x25x1, MERV 8",
     "words": ["furnace filter", "filter size", "air filter", "hvac filter"]},
    {"key": "furnace", "label": "Furnace and its manual", "hint": "model, where the manual is, last service",
     "words": ["furnace", "heater model", "hvac"]},
    {"key": "gas_shutoff", "label": "Gas shutoff", "hint": "at the meter or by the furnace",
     "words": ["gas shutoff", "gas valve", "shut off the gas", "gas meter"]},
    {"key": "water_heater", "label": "Water heater", "hint": "gas or electric, size, age",
     "words": ["water heater", "hot water"]},
    {"key": "sump_pump", "label": "Sump pump", "hint": "where, and whether it has a backup",
     "words": ["sump"]},
    {"key": "smoke_detectors", "label": "Smoke and CO detectors", "hint": "where, and the battery type",
     "words": ["smoke detector", "smoke alarm", "co detector", "carbon monoxide"]},
    {"key": "wifi_router", "label": "Router and modem", "hint": "where they sit (never the password)",
     "words": ["router", "modem", "wifi box"]},
    {"key": "trash_day", "label": "Trash and recycling day", "hint": "e.g. Tuesday, recycling every other week",
     "words": ["trash day", "garbage day", "recycling", "trash pickup"]},
]
_SECRETS = re.compile(r"\b(password|passcode|pin|wifi key|wpa)\b\s*[:=]?\s*\S+", re.I)


class HouseFacts:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def list(self) -> dict[str, Any]:
        state = self._state()
        items = [{"key": f["key"], "label": f["label"], "hint": f["hint"],
                  "value": (state.get(f["key"]) or {}).get("value", ""), "at": (state.get(f["key"]) or {}).get("at")}
                 for f in FACTS]
        return {"facts": items, "filled": sum(1 for i in items if i["value"]), "total": len(items)}

    def set(self, key: str, value: str) -> dict[str, Any]:
        if key not in {f["key"] for f in FACTS}:
            raise KeyError(key)
        value = str(value or "").strip()[:300]
        if _SECRETS.search(value):  # codes and passwords don't belong in a card Basil reads aloud
            raise ValueError("leave passwords and codes out; Basil reads these aloud")
        state = self._state()
        if value:
            state[key] = {"value": value, "at": self.clock.now().isoformat(timespec="minutes")}
        else:
            state.pop(key, None)
        self.db.set_setting(KEY, json.dumps(state))
        return self.list()

    def lookup(self, question: str) -> dict[str, Any]:
        q = (question or "").lower()
        state = self._state()
        best = None
        for f in FACTS:  # the longest matching phrase wins ("furnace filter" beats "furnace")
            for w in f["words"]:
                if w in q and (best is None or len(w) > best[1]):
                    best = (f, len(w))
        if best is None:
            return {"found": False, "text": None}
        f = best[0]
        value = (state.get(f["key"]) or {}).get("value", "")
        if not value:
            return {"found": True, "key": f["key"], "label": f["label"], "filled": False,
                    "text": f"{f['label']} isn't filled in yet. It's on Home → House facts."}
        return {"found": True, "key": f["key"], "label": f["label"], "filled": True, "text": f"{f['label']}: {value}"}


def register_house_fact_tools(registry: Any, facts: HouseFacts) -> None:
    from ..skills.registry import Tool, obj_schema

    async def ask(a: dict[str, Any], c: Any) -> Any:
        if a.get("question"):
            return {**facts.lookup(str(a["question"])), "note": "Say only what the user wrote; never guess a location."}
        return facts.list()

    async def save(a: dict[str, Any], c: Any) -> Any:
        try:
            out = facts.set(str(a["key"]), str(a.get("value") or ""))
        except KeyError:
            return {"error": "no such fact", "keys": [f["key"] for f in FACTS]}
        except ValueError as exc:
            return {"error": str(exc)}
        return {"saved": True, "filled": out["filled"], "total": out["total"]}

    registry.register(Tool(
        "house_facts",
        "Where things are at the user's new house (water main shutoff, breaker panel, furnace filter size, gas shutoff, "
        "water heater, sump pump, detectors, router, trash day), from what he filled in. Pass his question.",
        obj_schema({"question": {"type": "string"}}), ask, category="house"))
    registry.register(Tool(
        "house_fact_set",
        "Save one house fact in the user's words (key: " + ", ".join(f["key"] for f in FACTS) + "). Never passwords.",
        obj_schema({"key": {"type": "string"}, "value": {"type": "string"}}, ["key"]), save, category="house"))
