"""Home maintenance schedule for Maple Ave: each recurring job counts from the date the user actually last did it
("changed the furnace filter today"), never from a generic calendar.

* A job with no logged date is "not started": no reminder, no countdown, just a one-tap "I did it today" in
  the HUD. So nothing nags about a house he hasn't logged yet (smarter, not naggy).
* Once logged, the next date is last-done + his interval (furnace filter every 1–3 months: he picks).
  Heads-up shows a job only when it's due within 7 days or overdue, with the date it was last done.
* The furnace filter line carries the filter size from House facts when he's filled it in, which is the one
  thing he'd otherwise have to go and look up before buying one.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

from ..localpack import L

log = logging.getLogger(__name__)
KEY = "house.maintenance"
SOON_DAYS = 7

JOBS: list[dict[str, Any]] = [
    {"key": "furnace_filter", "label": "Furnace filter", "every_days": 90, "choices": [30, 60, 90],
     "verb": "changed", "words": ["furnace filter", "air filter", "hvac filter", "filter"]},
    {"key": "smoke_co_test", "label": "Smoke and CO detector test", "every_days": 30, "choices": [30],
     "verb": "tested", "words": ["smoke detector", "smoke alarm", "co detector", "carbon monoxide", "detectors"]},
    {"key": "smoke_batteries", "label": "Smoke/CO detector batteries", "every_days": 365, "choices": [180, 365],
     "verb": "replaced", "words": ["detector batteries", "smoke batteries"]},
    {"key": "water_heater_flush", "label": "Water heater flush", "every_days": 365, "choices": [180, 365],
     "verb": "flushed", "words": ["water heater", "flush"]},
    {"key": "gutters", "label": "Gutter check", "every_days": 182, "choices": [91, 182],
     "verb": "checked", "words": ["gutter", "gutters"]},
    {"key": "dryer_vent", "label": "Dryer vent clean", "every_days": 365, "choices": [182, 365],
     "verb": "cleaned", "words": ["dryer vent", "lint"]},
]
BY_KEY = {j["key"]: j for j in JOBS}

# what the user has to name, whole, and do, for one sentence to count as a job: "oil filter" is not the furnace filter,
# and replacing a smoke detector is not testing it
_SWAPPED = {"changed", "replaced", "swapped"}
DONE_BY: dict[str, tuple[set[str], tuple[str, ...]]] = {
    "furnace_filter": (_SWAPPED, ("furnace filter", "air filter", "hvac filter", "furnace air filter", "filter")),
    "smoke_co_test": ({"tested"}, ("smoke detector", "smoke alarm", "co detector", "co alarm", "detector",
                                   "carbon monoxide detector", "carbon monoxide alarm", "smoke co detector",
                                   "smoke co alarm", "smoke carbon monoxide detector")),
    "smoke_batteries": (_SWAPPED, tuple(f"{who} {b}" for who in ("detector", "smoke", "smoke detector", "smoke alarm",
                                                                 "co detector", "smoke co detector")
                                        for b in ("battery", "batteries"))),
    "water_heater_flush": ({"flushed"}, ("water heater",)),
    "gutters": ({"cleaned"}, ("gutter",)),
    "dryer_vent": ({"cleaned"}, ("dryer vent",)),
}


def _name(text: str) -> set[str]:
    words = (w for w in re.findall(r"[a-z]+", str(text or "").lower()) if w not in ("the", "my", "our", "a", "and"))
    return {w[:-1] if w in ("filters", "detectors", "alarms", "gutters", "vents", "heaters") else w for w in words}


def named(thing: str, verb: str = "") -> dict[str, Any] | None:
    """The job `thing` names in full; with a verb, only when that verb is how the job gets done."""
    said = _name(thing)
    for key, (verbs, names) in DONE_BY.items():
        if (not verb or verb.lower() in verbs) and any(said == _name(n) for n in names):
            return BY_KEY[key]
    return None


class Maintenance:
    def __init__(self, db: Any, clock: Any, facts: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.facts = facts  # House facts, for the furnace filter size

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _write(self, data: dict[str, Any]) -> None:
        self.db.set_setting(KEY, json.dumps(data))

    @staticmethod
    def find(text: str) -> dict[str, Any] | None:
        t = f" {str(text or '').lower()} "
        if t.strip() in BY_KEY:
            return BY_KEY[t.strip()]
        best = None
        for j in JOBS:  # the longest matching phrase wins ("detector batteries" over "detectors")
            for w in j["words"]:
                if w in t and (best is None or len(w) > best[1]):
                    best = (j, len(w))
        return best[0] if best else None

    def _filter_size(self) -> str:
        if self.facts is None:
            return ""
        try:
            listed = self.facts.list()
            for f in (listed.get("facts") if isinstance(listed, dict) else listed) or []:
                if f.get("key") == "furnace_filter" and f.get("value"):
                    return str(f["value"])
        except Exception:  # noqa: BLE001
            log.debug("house facts unavailable", exc_info=True)
        return ""

    def jobs(self) -> list[dict[str, Any]]:
        today = self.clock.now().date()
        state = self._state()
        out = []
        for j in JOBS:
            s = state.get(j["key"]) or {}
            every = int(s.get("every_days") or j["every_days"])
            last = s.get("last")
            row: dict[str, Any] = {"key": j["key"], "label": j["label"], "every_days": every, "choices": j["choices"],
                                   "last": last or "", "history": (s.get("history") or [])[-5:]}
            if last:
                nxt = date.fromisoformat(last) + timedelta(days=every)
                row.update(next=nxt.isoformat(), days_left=(nxt - today).days,
                           status="overdue" if nxt < today else "soon" if (nxt - today).days <= SOON_DAYS else "ok")
            else:
                row.update(next="", days_left=None, status="not_started")
            if j["key"] == "furnace_filter" and (size := self._filter_size()):
                row["detail"] = f"size {size}"
            out.append(row)
        order = {"overdue": 0, "soon": 1, "ok": 2, "not_started": 3}
        return sorted(out, key=lambda r: (order[r["status"]], r["days_left"] if r["days_left"] is not None else 9999))

    def log_done(self, key: str, day: str = "", every_days: int | None = None) -> dict[str, Any]:
        job = self.find(key)
        if job is None:
            raise KeyError(key)
        today = self.clock.now().date()
        when = date.fromisoformat(day) if day else today
        if when > today:
            raise ValueError("that date hasn't happened yet")
        state = self._state()
        s = state.setdefault(job["key"], {})
        s["last"] = max(when.isoformat(), s.get("last") or "")
        s["history"] = sorted(set((s.get("history") or []) + [when.isoformat()]))[-20:]
        if every_days:
            s["every_days"] = max(7, min(730, int(every_days)))
        self._write(state)
        return next(r for r in self.jobs() if r["key"] == job["key"])

    def set_interval(self, key: str, every_days: int) -> dict[str, Any]:
        job = self.find(key)
        if job is None:
            raise KeyError(key)
        state = self._state()
        state.setdefault(job["key"], {})["every_days"] = max(7, min(730, int(every_days)))
        self._write(state)
        return next(r for r in self.jobs() if r["key"] == job["key"])


def line(row: dict[str, Any], today: date) -> str:
    last = date.fromisoformat(row["last"])
    last_txt = last.strftime("%b ") + str(last.day)
    left = int(row["days_left"])
    when = (f"{-left} d past date" if left < 0 else "due today" if left == 0 else "due tomorrow" if left == 1
            else f"due in {left} d")
    extra = f", {row['detail']}" if row.get("detail") else ""
    return f"{row['label']} {when} (last {last_txt}, every {row['every_days']} d{extra})"


def heads_up_items(rows: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        if r["status"] not in ("overdue", "soon"):
            continue
        out.append({"key": f"home:{r['key']}:{r['next']}", "kind": "home", "icon": "home",
                    "tone": "warn" if r["status"] == "overdue" else "", "text": line(r, today),
                    "rank": 5, "urgent": False})
    return out[:2]


def register_maintenance_tools(registry: Any, m: Maintenance) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "list")
        job = str(a.get("job") or "")
        try:
            if action == "done":
                row = m.log_done(job, str(a.get("date") or ""), a.get("every_days"))
                return {"logged": row, "note": "Confirm in a few words with the next date."}
            if action == "interval":
                return {"updated": m.set_interval(job, int(a.get("every_days") or 0))}
        except KeyError:
            return {"error": f"no maintenance job called {job!r}", "jobs": [j["label"] for j in JOBS]}
        except ValueError as exc:
            return {"error": str(exc)}
        return {"jobs": m.jobs(), "note": "Only jobs with a logged date have a next date; never guess the rest."}

    registry.register(Tool(
        "home_maintenance",
        L("Maple Ave's recurring house jobs") + " (furnace filter, smoke/CO test, detector batteries, water heater flush, "
        "gutters, dryer vent), each counted from the date the user actually did it. Actions: list, done (he did a job; "
        "optional date YYYY-MM-DD and every_days), interval (change how often). Use for 'I changed the furnace "
        "filter', 'when's the filter due?', 'change it every 60 days'.",
        obj_schema({"action": {"type": "string", "enum": ["list", "done", "interval"]},
                    "job": {"type": "string"}, "date": {"type": "string"},
                    "every_days": {"type": "integer", "minimum": 7, "maximum": 730}}, ["action"]),
        run, category="house"))
