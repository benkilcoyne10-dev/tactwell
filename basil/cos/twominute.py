"""Two-minute start: on a stalled plan step, Basil offers only the first two-minute action and a timer.

A step is stalled when it's overdue or due within two days and still untouched. Basil picks the smallest
real action he has for it: the first step of a saved "make it smaller" split if it's 5 minutes or less,
else the step's own first action. Starting runs a 2-minute timer (in the HUD, and by voice); when it ends
The user says how it went: kept going, done, or stopped. That's all. Starting is the hard part with ADHD, so
there's no lecture and no follow-up nag; the outcome is logged so Basil can see what actually works.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

ACTIVE = "twominute.active"
LOG = "twominute.log"
SECONDS = 120
OUTCOMES = ("kept_going", "done", "stopped")


class TwoMinute:
    def __init__(self, db: Any, clock: Any, fresh: Any = None, smaller: Any = None, bus: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.fresh = fresh
        self.smaller = smaller
        self.bus = bus

    # ------------------------------------------------------------------ what to start
    def stalled(self) -> list[dict[str, Any]]:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return []
        return [i for i in self.fresh.open_items() if i.get("days_left") is not None and i["days_left"] <= 2]

    def action_for(self, item: dict[str, Any]) -> str:
        if self.smaller is not None:
            hit = self.smaller.cached(item["title"], f"plan:{item['key']}")
            if hit and hit.get("steps") and int(hit["steps"][0].get("minutes") or 99) <= 5:
                return str(hit["steps"][0]["text"])
        if item.get("first_action"):
            return str(item["first_action"])
        return f"Open whatever you need for: {item['title']}"

    def suggestion(self) -> dict[str, Any] | None:
        stalled = self.stalled()
        if not stalled:
            return None
        item = stalled[0]
        return {"key": item["key"], "title": item["title"], "action": self.action_for(item),
                "why": "past its date" if item["days_left"] < 0 else "due today" if item["days_left"] == 0 else
                "due tomorrow" if item["days_left"] == 1 else "due in 2 days"}

    # ------------------------------------------------------------------ the timer
    def active(self) -> dict[str, Any] | None:
        try:
            a = json.loads(self.db.get_setting(ACTIVE, "") or "null")
        except json.JSONDecodeError:
            return None
        if not isinstance(a, dict):
            return None
        left = (datetime.fromisoformat(a["ends_at"]) - self.clock.now()).total_seconds()
        return {**a, "seconds_left": max(0, round(left)), "over": left <= 0}

    async def start(self, ref: str = "") -> dict[str, Any]:
        item = None
        if ref and self.fresh is not None and getattr(self.fresh, "available", False):
            item = self.fresh.find(ref)
            if item is None:
                raise KeyError(f"no plan step matches {ref!r}")
        if item is None:
            pick = self.suggestion()
            if pick is None:
                raise LookupError("nothing on the plan is stalled right now")
            item = self.fresh.find(pick["key"])
        now = self.clock.now()
        a = {"key": item["key"], "title": item["title"], "action": self.action_for(item),
             "started_at": now.isoformat(timespec="seconds"),
             "ends_at": (now + timedelta(seconds=SECONDS)).isoformat(timespec="seconds")}
        self.db.set_setting(ACTIVE, json.dumps(a))
        if self.bus is not None:
            await self.bus.publish("twominute.started", a)
        return self.active() or a

    async def finish(self, outcome: str) -> dict[str, Any]:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
        a = self.active()
        if a is None:
            raise LookupError("no two-minute start is running")
        self.db.set_setting(ACTIVE, "")
        log = self.history()
        log.append({"key": a["key"], "outcome": outcome, "at": self.clock.now().isoformat(timespec="minutes")})
        self.db.set_setting(LOG, json.dumps(log[-200:]))
        if outcome == "done" and self.fresh is not None:
            await self.fresh.mark(a["key"], "done")
        if self.bus is not None:
            await self.bus.publish("twominute.finished", {"key": a["key"], "outcome": outcome})
        return {"key": a["key"], "title": a["title"], "outcome": outcome, "stats": self.stats()}

    def history(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(LOG, "[]") or "[]")
        except json.JSONDecodeError:
            return []
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []

    def stats(self) -> dict[str, int]:
        log = self.history()
        return {"starts": len(log), "kept_going": sum(1 for x in log if x["outcome"] in ("kept_going", "done"))}


def register_two_minute_tools(registry: Any, tm: TwoMinute) -> None:
    from ..skills.registry import Tool, obj_schema

    async def two_minute(a: dict[str, Any], c: Any) -> Any:
        if a.get("outcome"):
            try:
                return await tm.finish(str(a["outcome"]))
            except (ValueError, LookupError) as exc:
                return {"error": str(exc)}
        try:
            out = await tm.start(str(a.get("step") or ""))
        except (KeyError, LookupError) as exc:
            return {"error": str(exc)}
        return {**out, "note": "Say only the action and that the 2-minute timer is running. No pep talk."}

    registry.register(Tool("two_minute_start", "Start a 2-minute timer on the first tiny action of a stalled plan "
                                               "step (or the one the user names). Use for \"give me a two-minute start\", "
                                               "\"I can't get going on X\". When the timer ends and the user says how it "
                                               "went, call again with outcome.",
                           obj_schema({"step": {"type": "string", "description": "the plan step, or empty for "
                                                                                 "the most stalled one"},
                                       "outcome": {"type": "string", "enum": list(OUTCOMES)}}),
                           two_minute, category="tasks"))
