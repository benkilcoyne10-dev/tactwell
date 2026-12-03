"""First-year surprises fund: house repair spending against what the user set aside for it. A running total, no advice.

The user says the figures ("I set aside 3000 for house repairs", "log 180 on the water heater"); Basil keeps them in the
settings table and does the subtraction. Nothing is read from a bank and nothing moves money.
"""
from __future__ import annotations

import json
from typing import Any

KEY = "housefund"
MAX = 1_000_000.0


def _money(v: float) -> str:
    return f"{'-' if v < 0 else ''}${abs(v):,.2f}".removesuffix(".00")


class HouseFund:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock

    def _load(self) -> dict[str, Any]:
        # a damaged value raises instead of reading as empty, so the next write can't erase what's there
        return json.loads(self.db.get_setting(KEY, "") or '{"set_aside": null, "spent": []}')

    def _save(self, data: dict[str, Any]) -> None:
        self.db.set_setting(KEY, json.dumps(data))

    @staticmethod
    def _amount(v: Any) -> float:
        n = round(float(v), 2)
        if not 0 < n <= MAX:  # also refuses nan
            raise ValueError("the amount is above zero and at most a million dollars")
        return n

    def set_aside(self, amount: Any) -> dict[str, Any]:
        data = self._load()
        data["set_aside"] = self._amount(amount)
        self._save(data)
        return self.state()

    def spend(self, amount: Any, what: str) -> dict[str, Any]:
        what = " ".join(str(what or "").split())[:120]
        if not what:
            raise ValueError("what was it for?")
        data = self._load()
        data["spent"].append({"day": self.clock.now().date().isoformat(), "amount": self._amount(amount), "what": what})
        self._save(data)
        return self.state()

    def undo(self) -> dict[str, Any]:
        """Take back the newest repair entry (a mis-heard figure)."""
        data = self._load()
        if not data["spent"]:
            raise ValueError("no repair is logged yet")
        gone = data["spent"].pop()
        self._save(data)
        return {**self.state(), "removed": gone}

    def state(self) -> dict[str, Any]:
        data = self._load()
        spent = round(sum(r["amount"] for r in data["spent"]), 2)
        aside = data["set_aside"]
        left = None if aside is None else round(aside - spent, 2)
        count = len(data["spent"])
        logged = f"{_money(spent)} on {count} repair{'' if count == 1 else 's'}"
        if aside is None:
            say = f"House repairs so far: {logged}. No set-aside figure yet."
        else:
            say = f"House fund: {_money(aside)} set aside, {logged}, {_money(left)} left."
        return {"set_aside": aside, "spent": spent, "left": left, "recent": data["spent"][-5:][::-1], "say": say}


def register_housefund_tools(registry: Any, fund: HouseFund) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def read(a: dict[str, Any], c: Any) -> Any:
        return {**fund.state(), "note": "Say the totals. No financial advice."}

    async def write(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "the house fund changes only from the user's own words"}
        try:
            if a["action"] == "set_aside":
                return fund.set_aside(a.get("amount"))
            if a["action"] == "spend":
                return fund.spend(a.get("amount"), str(a.get("what") or ""))
            return fund.undo()
        except (TypeError, ValueError) as exc:
            return {"error": str(exc) if isinstance(exc, ValueError) else "how much was it?"}

    registry.register(Tool(
        "house_fund", "House repair spending against what the user set aside (\"how's the house fund?\", \"what have repairs "
        "cost?\"). A running total, no advice.", obj_schema({}, []), read, category="cos"))
    registry.register(Tool(
        "house_fund_log", "Record the house repair set-aside (action set_aside), a repair he paid for (action spend, "
        "with amount and what), or take back the newest repair entry (action undo). Only figures the user says. Moves no "
        "money.", obj_schema({"action": {"type": "string", "enum": ["set_aside", "spend", "undo"]},
                              "amount": {"type": "number"}, "what": {"type": "string", "maxLength": 120}}, ["action"]),
        write, category="cos", skill_callable=False))
