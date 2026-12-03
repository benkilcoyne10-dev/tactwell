"""Milestone confidence (BACKLOG §23): the odds each mission reaches its target by its deadline at the pace so far.

"About 70% to reach 30 list items by Dec 31 at this pace": plain code over the mission's own daily history. The last
four weeks of readings become per-day progress (a jump between two readings a week apart counts as a seventh of it
on each of those days), and 2,000 futures are drawn by resampling those days over the days left, with a fixed seed so
the same history always gives the same odds. The share of futures that reach the target is the confidence, rounded
to 5%. Under a week of readings it says it's too early rather than guessing; a target already met is 100%; a passed
deadline short of the target is 0%. Weekly habits (rate missions) have no finish line, so they get no odds.
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from typing import Any

HIST_KEY = "missions.history"
BASIS_DAYS = 28
MIN_DAYS = 7
DRAWS = 2000


def daily_rates(days: dict[str, Any], today: date) -> list[float]:
    """Per-day progress over the last four weeks of readings (each gap spread evenly over its days)."""
    pts = []
    for k, v in (days or {}).items():
        try:
            d = date.fromisoformat(k)
            pts.append((d, float(v)))
        except (TypeError, ValueError):
            continue
    pts = sorted(p for p in pts if p[0] <= today)
    since = today - timedelta(days=BASIS_DAYS)
    before = [p for p in pts if p[0] < since]
    pts = ([before[-1]] if before else []) + [p for p in pts if p[0] >= since]
    rates: list[float] = []
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        gap = (d1 - d0).days
        if gap <= 0:
            continue
        span = (d1 - max(d0, since)).days  # only the days inside the four-week window
        rates += [(v1 - v0) / gap] * span
    if pts and pts[-1][0] < today:  # quiet days since the last reading count as no progress
        rates += [0.0] * min((today - pts[-1][0]).days, BASIS_DAYS)
    return rates[-BASIS_DAYS:]


def odds(value: float, target: float, days_left: int, rates: list[float], seed: int = 7) -> float | None:
    if value >= target:
        return 1.0
    if days_left <= 0:
        return 0.0
    if len(rates) < MIN_DAYS:
        return None
    if max(rates) <= 0:
        return 0.0
    rng = random.Random(seed)
    need = target - value
    hit = 0
    for _ in range(DRAWS):
        if sum(rng.choice(rates) for _ in range(days_left)) >= need - 1e-9:
            hit += 1
    return hit / DRAWS


def _round5(p: float) -> int:
    pct = int(round(p * 20)) * 5
    if 0 < p < 1:  # never claim certainty the draws can't give
        pct = min(95, max(5, pct))
    return pct


def confidence(row: dict[str, Any], history: dict[str, Any], today: date) -> dict[str, Any]:
    name, unit = row["name"], row.get("unit") or ""
    base = {"mission": row["id"], "name": name, "pct": None}
    if row.get("kind") == "rate":
        return {**base, "line": f"{name} is a weekly habit: no finish line to put odds on."}
    target, deadline = row.get("target"), row.get("deadline")
    if not target or not deadline:
        return {**base, "line": f"{name}: no target and deadline to put odds on yet."}
    end = date.fromisoformat(deadline)
    value = float(row.get("value") or 0)
    rates = daily_rates(history.get(row["id"]) or {}, today)
    p = odds(value, float(target), (end - today).days + 1, rates)  # the deadline day is still open
    when = f"{end:%b} {end.day}"
    if p is None:
        return {**base, "basis_days": len(rates),
                "line": f"{name}: too early for odds, {len(rates)} day{'s' if len(rates) != 1 else ''} of readings "
                        f"(it takes {MIN_DAYS})."}
    pct = _round5(p)
    if value < float(target):
        pct = min(pct, 95)  # never certain until it's done: four weeks of pace don't promise the next four
    if value >= float(target):
        line = f"{name}: {float(target):g} {unit} reached."
    elif end < today:
        line = f"{name}: the {when} deadline passed at {value:g} of {float(target):g} {unit}."
    else:
        line = f"{name}: about {pct}% to reach {float(target):g} {unit} by {when} at this pace."
    return {**base, "pct": pct, "basis_days": len(rates), "line": line.replace("  ", " ")}


def board_odds(rows: list[dict[str, Any]], history: dict[str, Any], today: date) -> list[dict[str, Any]]:
    return [confidence(r, history, today) for r in rows if r.get("status") != "done" and r.get("state", "active") == "active"]


def register_odds_tools(registry: Any, db: Any, clock: Any, missions: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def milestone_odds(a: dict[str, Any], c: Any) -> Any:
        try:
            history = json.loads(db.get_setting(HIST_KEY, "") or "{}")
        except ValueError:
            history = {}
        rows = missions.board()["missions"]
        if a.get("mission"):
            rows = [r for r in rows if r["id"] == a["mission"]]
        out = board_odds(rows, history if isinstance(history, dict) else {}, clock.now().date())
        return {"odds": out, "note": "Odds from his own pace over the last four weeks of readings (2,000 resampled "
                                     "futures). Say them as written; no odds where there's too little data."}

    registry.register(Tool(
        "milestone_odds", "The odds each of the user's missions reaches its target by its deadline at his pace so far "
                          "('about 70% to reach 30 list items by Dec 31'), from the last four weeks of readings. "
                          "mission: optional mission id.",
        obj_schema({"mission": {"type": "string"}}), milestone_odds, category="cos", timeout_s=15))
