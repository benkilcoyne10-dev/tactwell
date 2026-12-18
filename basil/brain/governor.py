"""Cost governor: a monthly budget per feature (purpose in the usage ledger: chat, rewind, war_council, staff,
...), this month's spend against it, and what a feature does past it: its background job moves to the local brain
or stops calling Claude. Budgets are the user's: there are none until he sets one, so nothing changes on its own.

Spend comes from the usage ledger's per-purpose cost (list-price estimates, recorded on every Claude call).
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Any

KEY = "governor.budgets"
ALIASES = {"staff_watch": "staff"}  # a job name whose spend the ledger records under another feature
# What a feature past its budget really does; the status line says no more than this. A new caller of
# over_budget belongs in one of the two.
LOCAL_FIRST = frozenset({"rewind", "war_council", "draft-factory", "moonshot", "staff_watch", "scheduler", "autonomous",
                         "user_model"})
PAUSED = frozenset({"curiosity", "review", "inbox", "vision", "staff", "jobradar", "house_rule", "docs_in"})


def month_costs(db: Any, today: date) -> dict[str, float]:
    """This calendar month's estimated spend per feature, from the ledger's daily rows."""
    out: dict[str, float] = {}
    d = today.replace(day=1)
    while d <= today:
        raw = db.get_setting(f"usage:{d.isoformat()}", "")
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {}
        for row in data.values():
            for purpose, usd in (row.get("purpose_cost") or {}).items():
                out[purpose] = round(out.get(purpose, 0.0) + float(usd or 0.0), 6)
        d += timedelta(days=1)
    return out


def month_total(db: Any, today: date) -> float:
    """This month's whole estimated spend, priced from every ledger row (including days before per-feature costs
    were recorded)."""
    from ..usage import cost

    total, d = 0.0, today.replace(day=1)
    while d <= today:
        raw = db.get_setting(f"usage:{d.isoformat()}", "")
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {}
        total += sum(cost(m, r) for m, r in data.items() if isinstance(r, dict))
        d += timedelta(days=1)
    return round(total, 4)


def budgets(db: Any) -> dict[str, float]:
    try:
        data = json.loads(db.get_setting(KEY, "") or "{}")
    except ValueError:
        return {}
    return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float)) and v >= 0} \
        if isinstance(data, dict) else {}


def set_budget(db: Any, purpose: str, usd: float | None) -> dict[str, float]:
    """The user's monthly budget for one feature in dollars; None removes it."""
    purpose = " ".join(str(purpose).split())[:40]
    if not purpose:
        raise ValueError("which feature?")
    current = budgets(db)
    if usd is None:
        current.pop(purpose, None)
    else:
        usd = float(usd)
        if usd < 0:
            raise ValueError("a budget is zero or more")
        current[purpose] = round(usd, 2)
    db.set_setting(KEY, json.dumps(current))
    return current


def over_budget(db: Any, purpose: str, today: date) -> bool:
    """True when the user set a budget for this feature and this month's spend has reached it."""
    spent_as, caps = ALIASES.get(purpose, purpose), budgets(db)
    cap = caps.get(purpose, caps.get(spent_as))
    return cap is not None and month_costs(db, today).get(spent_as, 0.0) >= cap


def spent_up(brain: Any, purpose: str) -> bool:
    """Today's spend cap, or the user's monthly budget for this feature, is used up: don't call Claude unasked."""
    for name, args in (("over_budget", ()), ("feature_over_budget", (purpose,))):
        fn = getattr(brain, name, None)
        try:
            if callable(fn) and fn(*args):
                return True
        except Exception:  # noqa: BLE001 - accounting never breaks the work
            pass
    return False


def effect(purpose: str, local: bool) -> str:
    if purpose in PAUSED:
        return "Claude calls paused"
    if purpose.split(":")[0] in LOCAL_FIRST:
        return "local brain first" if local else "still on Claude: no local brain"
    return "still on Claude"


def status(db: Any, today: date, local: bool = False) -> dict[str, Any]:
    """The monthly cost line for Systems: total, and each feature's spend against its budget (if any)."""
    spent, caps = month_costs(db, today), budgets(db)
    rows = [{"purpose": p, "cost": round(spent.get(p, 0.0), 4), "budget": caps.get(p),
             "over": p in caps and spent.get(p, 0.0) >= caps[p]}
            for p in sorted(set(spent) | set(caps), key=lambda p: -spent.get(p, 0.0))]
    total = max(month_total(db, today), round(sum(spent.values()), 4))
    over = [r["purpose"] for r in rows if r["over"]]
    line = f"${total:.2f} so far in {today:%B}" + (
        "; over budget: " + ", ".join(f"{p} ({effect(p, local)})" for p in over) if over else "")
    return {"month": today.strftime("%Y-%m"), "total": total, "features": rows, "over": over, "line": line}


def pace_heads_up(db: Any, now: Any) -> list[dict[str, Any]]:
    """One Today line when a budget the user set will be passed before the month ends at this month's pace: the one
    that runs out first. Nothing without a budget, after it is passed, or in the first four days (too little
    to pace from)."""
    today = now.date()
    days = ((today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    if today.day < 5:
        return []
    spent, soon = month_costs(db, today), []
    for purpose, cap in budgets(db).items():
        so_far = spent.get(ALIASES.get(purpose, purpose), 0.0)
        if not 0 < so_far < cap:
            continue
        day = math.ceil(cap * today.day / so_far)
        if day <= days:
            soon.append((day, purpose, cap, so_far))
    if not soon:
        return []
    day, purpose, cap, so_far = min(soon)
    on = today.replace(day=max(day, today.day))
    return [{"key": f"spend:pace:{purpose}:{today:%Y-%m}", "kind": "spend", "icon": "spark", "urgent": False,
             "text": f"At this month's pace {purpose.replace('_', ' ')} passes its ${cap:.2f} budget on {on:%b} {on.day} "
                     f"(${so_far:.2f} so far, estimated)", "rank": 4}]


PERSON_SOURCES = frozenset({"chat", "voice", "hud", "hud_button", "user", "cli", "console"})


def register_governor_tools(registry: Any, db: Any, today_fn: Any, local_fn: Any = lambda: False) -> None:
    """Ask Basil what he costs this month, and (the user only) set or clear a feature's monthly budget by voice."""
    from ..skills.registry import Tool, obj_schema

    async def costs(a: dict[str, Any], c: Any) -> Any:
        s = status(db, today_fn(), local_fn())
        return {"line": s["line"], "total": s["total"], "over": s["over"],
                "top": [r for r in s["features"] if r["cost"] > 0][:5],
                "budgets": {r["purpose"]: r["budget"] for r in s["features"] if r["budget"] is not None},
                "note": "Estimates from list prices, not the bill. Say the line; name the biggest feature only if "
                        "asked or if something is over budget."}

    async def set_feature(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "Only the user sets Basil's budgets."}
        purpose = str(a.get("feature") or "")
        raw = a.get("usd")
        try:
            current = set_budget(db, purpose, None if raw is None else float(raw))
        except ValueError as exc:
            return {"error": str(exc)}
        return {"budgets": current, "status": status(db, today_fn(), local_fn())["line"],
                "effect_past_budget": effect(purpose, local_fn()),
                "note": "Confirm in one line, with effect_past_budget: what that feature does for the rest of the "
                        "month once past it. The user's own conversations never change."}

    registry.register(Tool(
        "basil_costs",
        "What Basil's Claude calls have cost this month (list-price estimate), per feature, and any monthly "
        "budgets the user set. Use for 'what are you costing me?', 'how much have you spent this month?'.",
        obj_schema({}, []), costs, category="system"))
    registry.register(Tool(
        "set_feature_budget",
        "Set or clear the user's monthly dollar budget for one Basil feature (a name from basil_costs, e.g. 'rewind', "
        "'war_council', 'scheduler:checkin'). Past it, that feature's background work moves to the local brain or "
        "pauses; a few features can't do either, and the result says which. "
        "Leave usd out to clear. Only when the user asks.",
        obj_schema({"feature": {"type": "string"}, "usd": {"type": "number", "minimum": 0}}, ["feature"]),
        set_feature, category="system", skill_callable=False))
