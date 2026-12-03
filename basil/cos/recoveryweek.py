"""Recovery-aware week (BACKLOG §23): the week plan's hard sessions go on the days the user recovers best.

Garmin doesn't forecast recovery, so Basil reads the user's own history: each real day's readiness over the last eight
weeks (the same heuristic the health page uses: sleep, resting HR and HRV against the week before, body battery),
averaged by weekday. "Thursdays average 78, Mondays 61" is a pattern from his life (a late Sunday, an early shift),
and the week plan places its training holds on the best of those days first, never on back-to-back days, with the
number as the reason. The holds still wait for his yes and the calendar's confirmation like every other hold.

* Only real data: simulator/demo rows never count, and with too little history (fewer than 14 real days, or a
  weekday seen fewer than twice) there's no pattern and the plan keeps its plain light-days-first order.
* A heavy day (an all-day event, a booked-solid day) still loses points: a good weekday under a move isn't one.
* Plain code, no model call. Not medical advice.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

WEEKS = 8
MIN_DAYS = 14
MIN_PER_WEEKDAY = 2
HEAVY_PENALTY = 10.0
DEMO = ("demo", "simulator", "sim")
DAYS = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")


def real_rows(db: Any, today: date, weeks: int = WEEKS) -> list[dict[str, Any]]:
    """The user's real daily health rows for the window (plus a week before it, for the first days' baselines)."""
    since = (today - timedelta(days=weeks * 7 + 7)).isoformat()
    marks = ",".join("?" * len(DEMO))
    return db.query(f"SELECT * FROM health_daily WHERE date>=? AND date<? AND COALESCE(source,'') NOT IN ({marks}) "
                    "ORDER BY date", (since, today.isoformat(), *DEMO))


def daily_scores(rows: list[dict[str, Any]], today: date, weeks: int = WEEKS) -> dict[str, float]:
    """Each day's readiness against the seven days before it, for the days inside the window."""
    from ..integrations.health import HealthStore

    by_day = {str(r["date"])[:10]: r for r in rows}
    first = today - timedelta(days=weeks * 7)
    out: dict[str, float] = {}
    for day, row in by_day.items():
        d = date.fromisoformat(day)
        if d < first or d >= today:
            continue
        prior = [by_day[(d - timedelta(days=i)).isoformat()] for i in range(1, 8)
                 if (d - timedelta(days=i)).isoformat() in by_day]

        def avg(field: str) -> float | None:
            vals = [p[field] for p in prior if p.get(field) is not None]
            return sum(vals) / len(vals) if vals else None

        score = HealthStore.readiness(row, {"resting_hr": avg("resting_hr"), "hrv": avg("hrv")}).get("score")
        if score is not None:
            out[day] = float(score)
    return out


def weekday_recovery(scores: dict[str, float]) -> dict[int, dict[str, Any]]:
    """Average readiness per weekday (0 = Monday), only once there's a pattern to read."""
    if len(scores) < MIN_DAYS:
        return {}
    buckets: dict[int, list[float]] = {}
    for day, s in scores.items():
        buckets.setdefault(date.fromisoformat(day).weekday(), []).append(s)
    return {wd: {"avg": round(sum(v) / len(v), 1), "n": len(v)} for wd, v in buckets.items()
            if len(v) >= MIN_PER_WEEKDAY}


def rank_days(days: list[date], recovery: dict[int, dict[str, Any]], heavy: set[date]) -> list[date]:
    """The week's days, best expected recovery first (a weekday with no pattern sits at the overall average)."""
    if not recovery:
        return list(days)
    overall = sum(r["avg"] for r in recovery.values()) / len(recovery)

    def score(d: date) -> float:
        base = recovery.get(d.weekday(), {}).get("avg", overall)
        return base - (HEAVY_PENALTY if d in heavy else 0.0)

    return sorted(days, key=lambda d: (-score(d), days.index(d)))


def reason(d: date, recovery: dict[int, dict[str, Any]]) -> str:
    r = recovery.get(d.weekday())
    if not r:
        return ""
    return f"readiness averages {r['avg']:g} on {DAYS[d.weekday()]} ({r['n']} of your days)"


def table(recovery: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"weekday": DAYS[wd][:3], "avg": r["avg"], "n": r["n"]} for wd, r in sorted(recovery.items())]


class RecoveryWeek:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock

    def pattern(self) -> dict[int, dict[str, Any]]:
        today = self.clock.now().date()
        return weekday_recovery(daily_scores(real_rows(self.db, today), today))
