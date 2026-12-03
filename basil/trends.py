"""Seven-day trends for the HUD's sparklines: sleep, steps, Claude spend and actionable mail per day.

Everything is read from Basil's own tables, oldest day first, with ``None`` for a day with no data (the line
breaks there rather than dropping to zero). The simulator's sample health rows and fixture mail never count.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

ACTIONABLE = ("action", "reply_needed", "deadline")


def suggest_cap(spend: list[float | None], current: float = 0.0) -> dict[str, Any] | None:
    """A daily spend cap worth setting, from the last week's real days: a quarter above the busiest day (or
    twice the average, whichever is higher), rounded up to the next 50 cents, never under $1. Plus how many of
    those days the cap the user has now would have paused Basil's own background thinking. None under 3 days of data.
    It's a suggestion only: the cap lives in .env and stays the user's call."""
    import math

    real = [float(s) for s in spend if s is not None]
    if len(real) < 3:
        return None
    busiest, average = max(real), sum(real) / len(real)
    suggested = max(1.0, math.ceil(max(busiest * 1.25, average * 2) * 2) / 2)
    current = float(current or 0)
    out: dict[str, Any] = {"current": current, "suggested": suggested, "busiest": round(busiest, 2),
                           "average": round(average, 2), "days": len(real),
                           "would_pause_days": sum(1 for s in real if current and s > current)}
    if not current:
        out["note"] = f"No cap set. ${suggested:.2f}/day covers your busiest day (${busiest:.2f}) with room to spare."
    elif out["would_pause_days"]:
        n = out["would_pause_days"]
        out["note"] = (f"Your ${current:.2f} cap paused background thinking on {n} of the last {len(real)} days; "
                       f"${suggested:.2f} would cover them.")
    else:
        out["note"] = f"Your ${current:.2f} cap covers every day this week (busiest ${busiest:.2f})."
    return out


LONG = (("sleep_hours", "sleep", "h a night", True), ("hrv", "HRV", "ms", True),
        ("resting_hr", "resting heart rate", "bpm", False))  # the last field: is higher the "best" week?
FULL_WEEK_DAYS = 4  # a week's average needs this many real days


def long_term(db: Any, today: date, weeks: int = 26) -> dict[str, Any]:
    """Months of sleep, HRV and resting heart rate: weekly averages from real days, the best week for each, and the
    last four finished weeks against the four before. The week in progress is listed but never compared."""
    first = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    by_week: dict[date, list[Any]] = {}
    for r in db.query("SELECT date, sleep_hours, hrv, resting_hr FROM health_daily WHERE date>=? AND date<=? "
                      "AND source!='demo' ORDER BY date", (first.isoformat(), today.isoformat())):
        d = date.fromisoformat(r["date"])
        by_week.setdefault(d - timedelta(days=d.weekday()), []).append(r)
    table = []
    for monday, rows in sorted(by_week.items()):
        week: dict[str, Any] = {"week": monday.isoformat(), "finished": monday + timedelta(days=6) < today}
        for field, *_ in LONG:
            vals = [r[field] for r in rows if r[field] is not None]
            week[field] = round(sum(vals) / len(vals), 1) if len(vals) >= FULL_WEEK_DAYS else None
        table.append(week)
    finished = [w for w in table if w["finished"]]
    recent_from = today - timedelta(days=today.weekday() + 28)  # Monday four weeks before this one
    best: dict[str, Any] = {}
    changes: dict[str, float] = {}
    lines: list[str] = []
    moves: list[str] = []
    for field, name, unit, higher in LONG:
        have = [w for w in finished if w[field] is not None]
        if len(have) >= 2:
            top = (max if higher else min)(have, key=lambda w: w[field])
            best[field] = {"week": top["week"], "value": top[field]}
            monday = date.fromisoformat(top["week"])
            lines.append(f"{'Best' if higher else 'Lowest'} {name}: {top[field]:g} {unit}, week of "
                         f"{monday.strftime('%b')} {monday.day}.")
        now = [w[field] for w in have if date.fromisoformat(w["week"]) >= recent_from]
        before = [w[field] for w in have
                  if recent_from - timedelta(days=28) <= date.fromisoformat(w["week"]) < recent_from]
        if len(now) >= 2 and len(before) >= 2:
            diff = round(sum(now) / len(now) - sum(before) / len(before), 1)
            changes[field] = diff
            moved = "level" if diff == 0 else f"{'up' if diff > 0 else 'down'} {abs(diff):g} {unit}"
            moves.append(f"{name} {moved}")
    if moves:
        lines.append(f"Last four weeks against the four before: {', '.join(moves)}.")
    say = " ".join(lines) if lines else \
        "Not enough Garmin history yet: it takes two finished weeks with at least four days each."
    return {"weeks": table, "best": best, "changes": changes, "say": say}


def trends(db: Any, usage: Any, today: date, days: int = 7) -> dict[str, Any]:
    span = [today - timedelta(days=back) for back in range(days - 1, -1, -1)]
    keys = [d.isoformat() for d in span]
    rows = {r["date"]: r for r in db.query(
        "SELECT date, sleep_hours, steps, resting_hr, body_battery, stress, source FROM health_daily "
        "WHERE date>=? AND date<=? AND source!='demo'", (keys[0], keys[-1]))}
    col = {f: [rows[k][f] if k in rows else None for k in keys]
           for f in ("sleep_hours", "steps", "resting_hr", "body_battery", "stress")}
    sleep = col["sleep_hours"]
    from .integrations.health import watch_off

    # a watch-off day is a gap in the step line, not a dip that reads like a lazy day
    off = [k for k, v in zip(keys, col["steps"]) if watch_off(v, k, today.isoformat())]
    steps = [None if k in off else v for k, v in zip(keys, col["steps"])]
    # the vitals strip only shows while Garmin's numbers are fresh: a real row from today or yesterday
    garmin_days = [k for k in keys[-2:] if k in rows and rows[k].get("source") == "garmin"]
    as_of = garmin_days[-1] if garmin_days else None
    vitals = {"fresh": as_of is not None, "as_of": as_of,
              "resting_hr": col["resting_hr"], "body_battery": col["body_battery"], "stress": col["stress"],
              "latest": {f: rows[as_of][f] for f in ("resting_hr", "body_battery", "stress")} if as_of else None}

    spend: list[float | None] = []
    try:
        by_day = {d["date"]: d["cost"] for d in usage.summary(days)["days"]}
        spend = [by_day.get(k) for k in keys]
    except Exception:  # noqa: BLE001
        spend = [None] * days

    start = datetime.combine(span[0], datetime.min.time()).timestamp()
    counts = {k: 0 for k in keys}
    try:
        for r in db.query(f"SELECT created_at FROM inbox_items WHERE created_at>=? AND kind IN ({','.join('?' * len(ACTIONABLE))}) "
                          "AND COALESCE(source,'') NOT IN ('fixture','demo')", (start, *ACTIONABLE)):
            k = datetime.fromtimestamp(r["created_at"]).date().isoformat()
            if k in counts:
                counts[k] += 1
        inbox: list[int | None] = [counts[k] for k in keys]
    except Exception:  # noqa: BLE001  (no inbox table yet)
        inbox = [None] * days
    return {"days": keys, "sleep": sleep, "steps": steps, "spend": spend, "inbox": inbox, "vitals": vitals,
            "watch_off": off}
