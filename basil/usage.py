"""Daily API usage and an estimated cost, so running Basil on Fable never surprises anyone.

Every Claude call Basil makes records its ``usage`` here (tokens in, out, cache reads and
writes, web searches), per day and per model, in the settings table. Prices are list prices
per million tokens; the HUD shows the total as an estimate, not a bill.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

# $ per million tokens: input, output, cache read. Cache writes bill at 1.25x input (5-minute TTL).
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-mythos-5-2": (8.0, 40.0, 0.20),
    "claude-fable-5-1": (10.0, 50.0, 1.0),
    "claude-fable-5": (10.0, 50.0, 1.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 0.50),
    "claude-opus-4-8": (5.0, 25.0, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-sonnet-5": (2.0, 10.0, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
WEB_SEARCH_PER_1000 = 10.0


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


BATCH = " (batch)"  # Message Batches calls are kept under "<model> (batch)" and cost half


def cost(model: str, row: dict[str, float]) -> float:
    if model.endswith(BATCH):
        return cost(model[:-len(BATCH)], {**row, "searches": 0}) * 0.5 + \
            row.get("searches", 0) * WEB_SEARCH_PER_1000 / 1000
    price = next((p for name, p in PRICES.items() if model == name or model.startswith(name + "-")),
                 PRICES.get("claude-opus-5-5"))
    assert price is not None
    i, o, r = price
    # cache_write is the 5-minute kind (1.25x input); cache_write_1h bills at 2x input.
    return (row.get("input", 0) * i + row.get("output", 0) * o + row.get("cache_read", 0) * r
            + row.get("cache_write", 0) * i * 1.25 + row.get("cache_write_1h", 0) * i * 2.0) / 1e6 \
        + row.get("searches", 0) * WEB_SEARCH_PER_1000 / 1000


class UsageLedger:
    def __init__(self, db: Any, today_fn: Any = date.today) -> None:
        self.db = db
        self._today = today_fn

    def _key(self, day: date) -> str:
        return f"usage:{day.isoformat()}"

    def day(self, day: date | None = None) -> dict[str, dict[str, float]]:
        raw = self.db.get_setting(self._key(day or self._today()), "")
        return json.loads(raw) if raw else {}

    def record(self, model: str, usage: Any, purpose: str = "chat", batch: bool = False) -> float:
        """Add one call's usage; returns its estimated cost in dollars (half for a batched call)."""
        if not usage:
            return 0.0
        if batch:
            model = f"{model}{BATCH}"
        server = _get(usage, "server_tool_use") or {}
        written = int(_get(usage, "cache_creation_input_tokens", 0) or 0)
        split = _get(usage, "cache_creation") or {}
        hour = int(_get(split, "ephemeral_1h_input_tokens", 0) or 0)
        add = {
            "input": int(_get(usage, "input_tokens", 0) or 0),
            "output": int(_get(usage, "output_tokens", 0) or 0),
            "cache_read": int(_get(usage, "cache_read_input_tokens", 0) or 0),
            "cache_write": max(0, written - hour),
            "cache_write_1h": hour,
            "searches": int(_get(server, "web_search_requests", 0) or 0),
            "calls": 1,
        }
        if not any(add[k] for k in ("input", "output", "cache_read", "cache_write", "cache_write_1h")):
            return 0.0
        today = self._today()
        data = self.day(today)
        row = data.setdefault(model, {})
        for key, value in add.items():
            row[key] = row.get(key, 0) + value
        row.setdefault("purposes", {})
        row["purposes"][purpose] = row["purposes"].get(purpose, 0) + 1
        spent = cost(model, add)
        row.setdefault("purpose_cost", {})  # per feature, for the cost governor's monthly budgets
        row["purpose_cost"][purpose] = round(row["purpose_cost"].get(purpose, 0.0) + spent, 6)
        self.db.set_setting(self._key(today), json.dumps(data))
        return spent

    def today_cost(self) -> float:
        return sum(cost(m, r) for m, r in self.day().items())

    def summary(self, days: int = 7) -> dict[str, Any]:
        today = self._today()
        out = []
        for back in range(days):
            day = today - timedelta(days=back)
            data = self.day(day)
            out.append({"date": day.isoformat(),
                        "cost": round(sum(cost(m, r) for m, r in data.items()), 4),
                        "calls": int(sum(r.get("calls", 0) for r in data.values())),
                        "models": {m: {**r, "cost": round(cost(m, r), 4)} for m, r in data.items()}})
        return {"today": out[0], "days": out, "week_cost": round(sum(d["cost"] for d in out), 4),
                "note": "Estimate from list prices; your Anthropic Console has the real bill."}
