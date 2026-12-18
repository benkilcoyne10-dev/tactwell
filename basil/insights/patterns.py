"""Health patterns: Garmin days cross-referenced with training, habits and the calendar (the owner, Dec 15: "analyze my
data from Garmin and cross reference it to habits, my schedule to see what stresses me, what's good for me").

* ``build_days`` makes one row per day: Garmin's stress, sleep, HRV, resting HR, body battery peak and steps; the
  day's workout (kind, minutes, strength sets and volume); the habits logged; and, given calendar events, the day's
  event count, busy hours, first start, last end and back-to-back blocks, plus weekend or weekday.
* ``patterns`` splits the days on each factor ("4+ hours of events" against the rest) and compares the outcomes:
  that day's stress, and the night and morning after it (sleep score and hours, HRV, the next morning's body battery
  peak, the next day's stress). Grouped means with Cohen's d, a Welch t and n.
* Honesty gates: a pattern is reported only with at least ``MIN_SIDE`` days on each side, a difference worth naming
  (``Outcome.min_diff``), |d| >= ``MIN_D`` and |t| >= ``MIN_T``. Otherwise it says how many more days it needs.
  Words stay correlational: "on days with X, your stress ran Y higher", never "X causes".

Garmin's ``health_daily`` row for a date carries the night that ended that morning (sleep, HRV) and the day's own
stress, steps and body battery peak, so "the night after day X" is the row for X + 1.

Only real rows count (demo/simulator rows never do), watch-off days drop out, and today's partial stress is left
out. Plain statistics, stdlib only. Not medical advice.
"""
from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import fmean, stdev
from typing import Any

from ..integrations.health import watch_off

WINDOW_DAYS = 90
MIN_SIDE = 10      # days needed on each side of a split
MIN_D = 0.4        # Cohen's d worth naming
MIN_T = 2.0        # Welch t: the difference is larger than the day-to-day noise
MIN_DAYS = 20      # below this there is nothing to split
DEMO = ("demo", "simulator", "sim")
BACK_TO_BACK_GAP_MIN = 10
NOTE = "These are patterns in your own data, not proof of cause, and not medical advice."


@dataclass(frozen=True)
class Outcome:
    key: str
    label: str        # "your stress", "your sleep score that night"
    unit: str         # " points", " ms", " hours"
    better: int       # +1 when higher is better, -1 when lower is
    min_diff: float   # the smallest gap worth saying out loud
    value: Callable[[dict[str, dict[str, Any]], date], float | None]
    digits: int = 0


def _row(days: dict[str, dict[str, Any]], d: date, field: str) -> float | None:
    row = days.get(d.isoformat())
    value = row.get(field) if row else None
    return float(value) if value is not None else None


def _same(field: str) -> Callable[[dict[str, dict[str, Any]], date], float | None]:
    return lambda days, d: _row(days, d, field)


def _next(field: str) -> Callable[[dict[str, dict[str, Any]], date], float | None]:
    return lambda days, d: _row(days, d + timedelta(days=1), field)


OUTCOMES: tuple[Outcome, ...] = (
    Outcome("stress", "your stress", " points", -1, 3.0, _same("stress")),
    Outcome("stress_next", "your stress the next day", " points", -1, 3.0, _next("stress")),
    Outcome("sleep_score", "your sleep score that night", " points", 1, 3.0, _next("sleep_score")),
    Outcome("sleep_hours", "your sleep that night", " hours", 1, 0.3, _next("sleep_hours"), 1),
    Outcome("hrv", "your HRV that night", " ms", 1, 3.0, _next("hrv")),
    Outcome("battery", "your body battery the next morning", " points", 1, 5.0, _next("body_battery")),
)
SLEEP_OUTCOMES = ("sleep_score", "sleep_hours")
STRESS_OUTCOMES = ("stress", "stress_next")


@dataclass(frozen=True)
class Factor:
    key: str
    when: str         # "On days with 4+ hours of events"
    short: str        # "days with 4+ hours of events", for "needs N more"
    test: Callable[[dict[str, Any]], bool | None]
    outcomes: tuple[str, ...] = ()   # () = all of them


def _cal(field: str, check: Callable[[Any], bool]) -> Callable[[dict[str, Any]], bool | None]:
    return lambda day: None if day.get("calendar") is None else check(day["calendar"][field])


def _num(field: str, check: Callable[[float], bool]) -> Callable[[dict[str, Any]], bool | None]:
    return lambda day: None if day.get(field) is None else check(float(day[field]))


BASE_FACTORS: tuple[Factor, ...] = (
    Factor("workout", "On workout days", "workout days", lambda d: bool(d["workout"])),
    Factor("strength", "On strength days", "strength days", lambda d: "strength" in d["workout_kind"].lower()),
    Factor("long_workout", "On days with 60+ minutes of training", "days with 60+ minutes of training",
           lambda d: d["workout_min"] >= 60),
    Factor("steps", "On 10,000-step days", "10,000-step days", _num("steps", lambda v: v >= 10000)),
    # this row's sleep is the night before the day, so only that day's own stress follows from it
    Factor("short_sleep", "After nights under 7 hours of sleep", "nights under 7 hours",
           _num("sleep_hours", lambda v: v < 7), ("stress",)),
    Factor("weekend", "On weekends", "weekend days", lambda d: d["weekend"]),
    Factor("busy", "On days with 4+ hours of events", "days with 4+ hours of events",
           _cal("busy_hours", lambda v: v >= 4)),
    Factor("many_events", "On days with 3 or more events", "days with 3 or more events",
           _cal("events", lambda v: v >= 3)),
    Factor("early", "On days with an event before 9 AM", "days with an event before 9 AM",
           _cal("first_start", lambda v: v is not None and v < 9)),
    Factor("late", "On days with an event running past 7 PM", "days with an event past 7 PM",
           _cal("last_end", lambda v: v is not None and v > 19)),
    Factor("back_to_back", "On days with back-to-back events", "days with back-to-back events",
           _cal("back_to_back", lambda v: v >= 1)),
)


# ------------------------------------------------------------------------------------------------ the day rows
def _q(db: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """A query over a table another module creates (habits, Garmin strength): none yet on a new install."""
    try:
        return db.query(sql, params)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise


def calendar_features(events: Iterable[dict[str, Any]], tz: Any = None) -> dict[str, dict[str, Any]]:
    """Per-day schedule shape from timed events (all-day ones are markers, not time spent): count, busy hours
    (overlaps merged), first start and last end as hours of the day, and back-to-back pairs (a gap under 10 min)."""
    by_day: dict[str, list[tuple[datetime, datetime]]] = {}
    for e in events:
        if e.get("all_day"):
            continue
        try:
            start = datetime.fromisoformat(str(e["start"]))
            end = datetime.fromisoformat(str(e["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        if tz is not None and start.tzinfo is not None:
            start, end = start.astimezone(tz), end.astimezone(tz)
        midnight = datetime.combine(start.date() + timedelta(days=1), datetime.min.time(), start.tzinfo)
        end = min(end, midnight)  # shortcut: a timed event past midnight counts only on its first day
        if end > start:
            by_day.setdefault(start.date().isoformat(), []).append((start, end))
    out: dict[str, dict[str, Any]] = {}
    for day, spans in by_day.items():
        spans.sort()
        busy, cur_s, cur_e, b2b = 0.0, spans[0][0], spans[0][1], 0
        for (s, e), (_, prev_e) in zip(spans[1:], spans):
            gap = (s - prev_e).total_seconds() / 60
            if 0 <= gap < BACK_TO_BACK_GAP_MIN:
                b2b += 1
            if s <= cur_e:
                cur_e = max(cur_e, e)
            else:
                busy += (cur_e - cur_s).total_seconds()
                cur_s, cur_e = s, e
        busy += (cur_e - cur_s).total_seconds()

        def hour(t: datetime, day: str = day) -> float:  # midnight at the end of the day reads as 24
            return t.hour + t.minute / 60 + (24.0 if t.date().isoformat() > day else 0.0)

        out[day] = {"events": len(spans), "busy_hours": round(busy / 3600, 2), "first_start": hour(spans[0][0]),
                    "last_end": hour(max(e for _, e in spans)), "back_to_back": b2b}
    return out


def build_days(db: Any, today: date, days: int = WINDOW_DAYS,
               events: Iterable[dict[str, Any]] | None = None, tz: Any = None) -> list[dict[str, Any]]:
    """One row per day with Garmin data in the window, oldest first. ``events`` (the calendar over the same days)
    adds the schedule; without it ``calendar`` is None and the schedule factors sit out. Today's row is kept for
    the night-before numbers it carries, with its partial stress left out."""
    since = (today - timedelta(days=days)).isoformat()
    marks = ",".join("?" * len(DEMO))
    health = db.query("SELECT * FROM health_daily WHERE date>=? AND date<=? "
                      f"AND COALESCE(source,'') NOT IN ({marks}) ORDER BY date", (since, today.isoformat(), *DEMO))
    workouts: dict[str, list[dict[str, Any]]] = {}
    for w in db.query("SELECT date, kind, duration_min FROM workouts WHERE date>=?", (since,)):
        workouts.setdefault(str(w["date"])[:10], []).append(w)
    sets: dict[str, dict[str, float]] = {}
    for s in _q(db, "SELECT a.day AS day, COUNT(*) AS n, SUM(COALESCE(s.reps,0)*COALESCE(s.weight_lb,0)) AS vol "
                      "FROM garmin_sets s JOIN garmin_activities a ON a.activity_id=s.activity_id "
                      "WHERE s.kind='active' AND a.day>=? GROUP BY a.day", (since,)):
        sets[str(s["day"])[:10]] = {"sets": int(s["n"] or 0), "volume": float(s["vol"] or 0)}
    habits = {h["key"]: h for h in _q(db, "SELECT key, name, created_at FROM habits WHERE archived=0")}
    logged: dict[str, set[str]] = {}
    for h in _q(db, "SELECT key, day FROM habit_log WHERE day>=?", (since,)):
        logged.setdefault(str(h["day"])[:10], set()).add(h["key"])
    calendar = calendar_features(events, tz) if events is not None else None
    today_s = today.isoformat()

    rows = []
    for h in health:
        day = str(h["date"])[:10]
        d = date.fromisoformat(day)
        row: dict[str, Any] = {"date": day, "weekend": d.weekday() >= 5}
        for field in ("stress", "sleep_score", "sleep_hours", "hrv", "resting_hr", "body_battery", "steps"):
            row[field] = h.get(field)
        if watch_off(h.get("steps"), day, today_s):  # a day the watch sat on the charger says nothing of the day
            row["stress"] = row["body_battery"] = row["steps"] = None
        if day >= today_s:
            row["stress"] = None  # still going
        done = workouts.get(day, [])
        row["workout"] = bool(done)
        row["workout_kind"] = ", ".join(sorted({str(w["kind"]) for w in done}))
        row["workout_min"] = round(sum(float(w["duration_min"] or 0) for w in done), 1)
        row["strength_sets"] = sets.get(day, {}).get("sets", 0)
        row["strength_volume_lb"] = round(sets.get(day, {}).get("volume", 0.0))
        # a habit counts from the day it was added: before that, not logging it says nothing
        row["habits"] = {k: (k in logged.get(day, set())) for k, hb in habits.items()
                         if date.fromtimestamp(float(hb["created_at"])).isoformat() <= day}
        row["calendar"] = None if calendar is None else calendar.get(day, {"events": 0, "busy_hours": 0.0,
                                                                            "first_start": None, "last_end": None,
                                                                            "back_to_back": 0})
        rows.append(row)
    return rows


def habit_factors(db: Any) -> list[Factor]:
    out = []
    for h in _q(db, "SELECT key, name FROM habits WHERE archived=0 AND private=0 ORDER BY position"):
        key, name = h["key"], str(h["name"])
        out.append(Factor(f"habit:{key}", f'On days you logged "{name}"', f'days you logged "{name}"',
                          lambda d, k=key: d["habits"].get(k)))
    return out


# ---------------------------------------------------------------------------------------------- the statistics
def compare(with_x: list[float], without_x: list[float]) -> dict[str, Any]:
    """Grouped means, the gap, Cohen's d (pooled SD) and a Welch t. d and t are None when a side is too small."""
    n1, n0 = len(with_x), len(without_x)
    out: dict[str, Any] = {"n_with": n1, "n_without": n0, "mean_with": fmean(with_x) if n1 else None,
                           "mean_without": fmean(without_x) if n0 else None, "d": None, "t": None}
    if n1 < 2 or n0 < 2:
        return out
    out["diff"] = out["mean_with"] - out["mean_without"]
    s1, s0 = stdev(with_x), stdev(without_x)
    pooled = math.sqrt(((n1 - 1) * s1 ** 2 + (n0 - 1) * s0 ** 2) / (n1 + n0 - 2))
    se = math.sqrt(s1 ** 2 / n1 + s0 ** 2 / n0)
    out["d"] = out["diff"] / pooled if pooled else None
    out["t"] = out["diff"] / se if se else None
    return out


def passes(stats: dict[str, Any], outcome: Outcome) -> bool:
    return (min(stats["n_with"], stats["n_without"]) >= MIN_SIDE and stats["d"] is not None
            and stats["t"] is not None and abs(stats["diff"]) >= outcome.min_diff
            and abs(stats["d"]) >= MIN_D and abs(stats["t"]) >= MIN_T)


def _fmt(value: float, digits: int) -> str:
    return f"{value:.{digits}f}" if digits else f"{round(value):d}"


def say(factor: Factor, outcome: Outcome, stats: dict[str, Any]) -> str:
    gap = abs(stats["diff"])
    word = "higher" if stats["diff"] > 0 else "lower"
    unit = outcome.unit if _fmt(gap, outcome.digits) != "1" else outcome.unit.rstrip("s")
    return (f"{factor.when}, {outcome.label} ran {_fmt(gap, outcome.digits)}{unit} {word}: "
            f"{_fmt(stats['mean_with'], outcome.digits)} against {_fmt(stats['mean_without'], outcome.digits)} "
            f"({stats['n_with']} days with, {stats['n_without']} without).")


def patterns(rows: list[dict[str, Any]], factors: Iterable[Factor]) -> dict[str, Any]:
    """Every factor against every outcome it applies to. ``found`` holds the comparisons that pass the gates,
    strongest first; ``waiting`` the factors that still need days, with how many."""
    by_day = {r["date"]: r for r in rows}
    found, waiting, unclear = [], [], []
    for factor in factors:
        best_short = None
        passed = False
        for outcome in OUTCOMES:
            if factor.outcomes and outcome.key not in factor.outcomes:
                continue
            with_x, without_x = [], []
            for r in rows:
                flag = factor.test(r)
                value = outcome.value(by_day, date.fromisoformat(r["date"]))
                if flag is None or value is None:
                    continue
                (with_x if flag else without_x).append(value)
            stats = compare(with_x, without_x)
            if passes(stats, outcome):
                passed = True
                found.append({"factor": factor.key, "outcome": outcome.key, "better": outcome.better,
                              "worse": (stats["diff"] > 0) == (outcome.better < 0), "say": say(factor, outcome, stats),
                              **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in stats.items()}})
            short = min(stats["n_with"], stats["n_without"])
            if not stats["n_with"] + stats["n_without"]:
                continue  # no data for this split at all (no calendar): it sits out, it isn't "waiting"
            if best_short is None or short > best_short[0]:
                best_short = (short, stats["n_with"] < stats["n_without"])
        if passed or best_short is None:
            continue
        short, with_side = best_short
        if short < MIN_SIDE:
            need = MIN_SIDE - short
            waiting.append({"factor": factor.key, "need": need,
                            "say": f"{factor.short[:1].upper()}{factor.short[1:]}: {need} more {'day' if need == 1 else 'days'} "
                                   f"needed{'' if with_side else ' without it'}."})
        else:
            unclear.append(factor.key)
    found.sort(key=lambda f: -abs(f["d"]))
    waiting.sort(key=lambda w: w["need"])
    return {"found": found, "waiting": waiting, "no_clear_difference": unclear}


# ------------------------------------------------------------------------------------------------ the answer
FOCUS = ("stress", "helps", "sleep", "all")


def answer(rows: list[dict[str, Any]], factors: Iterable[Factor], focus: str = "all",
           calendar: bool = True, limit: int = 3) -> dict[str, Any]:
    """1 to 3 spoken-friendly findings for a focus: "stress" (what goes with higher stress or a rougher night),
    "helps" (what goes with better numbers), "sleep" (anything about sleep), "all"."""
    real = [r for r in rows if any(r.get(f) is not None for f in ("stress", "sleep_score", "hrv"))]
    out: dict[str, Any] = {"days": len(real), "calendar": calendar, "note": NOTE}
    if len(real) < MIN_DAYS:
        out["findings"] = []
        out["say"] = (f"I have {len(real)} days of Garmin data; patterns need about {MIN_DAYS}. "
                      f"{MIN_DAYS - len(real)} more days to go.")
        return out
    result = patterns(rows, factors)
    found = result["found"]
    if focus == "stress":
        found = sorted((f for f in found if f["worse"]), key=lambda f: (f["outcome"] not in STRESS_OUTCOMES,
                                                                        -abs(f["d"])))
    elif focus == "helps":
        found = [f for f in found if not f["worse"]]
    elif focus == "sleep":
        found = [f for f in found if f["outcome"] in SLEEP_OUTCOMES]
    picked, seen = [], set()
    for f in found:  # one line per factor: its strongest outcome
        if f["factor"] not in seen:
            seen.add(f["factor"])
            picked.append(f)
        if len(picked) >= limit:
            break
    out["findings"] = [f["say"] for f in picked]
    out["waiting"] = [w["say"] for w in result["waiting"][:3]]
    out["no_clear_difference"] = len(result["no_clear_difference"])
    if picked:
        out["say"] = " ".join(out["findings"]) + " That's a pattern, not proof of cause."
    else:
        waits = " ".join(out["waiting"][:2])
        out["say"] = (f"Nothing clear yet across {len(real)} days: no split has a difference big and steady enough "
                      f"to name. {waits}".strip())
    if not calendar:
        out["say"] += " The calendar wasn't readable, so schedule patterns sat out."
    return out


# --------------------------------------------------------------------------------------------------- the tool
async def gather(db: Any, google: Any, clock: Any, days: int = WINDOW_DAYS) -> tuple[list[dict[str, Any]], bool]:
    """The day rows, with the real calendar when it can be read (never the fixture's sample events)."""
    now = clock.now()
    today = now.date()
    events = None
    if google is not None and getattr(google, "name", "") == "google":
        start = datetime.combine(today - timedelta(days=days), datetime.min.time(), now.tzinfo)
        try:
            events = await google.events(start, datetime.combine(today + timedelta(days=1), datetime.min.time(),
                                                                 now.tzinfo))
        except Exception:  # noqa: BLE001 - the Garmin patterns stand on their own
            events = None
    rows = build_days(db, today, days, events, now.tzinfo)
    return rows, events is not None


def register_pattern_tools(registry: Any, db: Any, google: Any, clock: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def health_patterns(a: dict[str, Any], c: Any) -> Any:
        focus = a.get("focus") if a.get("focus") in FOCUS else "all"
        rows, has_calendar = await gather(db, google, clock)
        return answer(rows, [*BASE_FACTORS, *habit_factors(db)], focus, has_calendar)

    registry.register(Tool(
        "health_patterns",
        "What goes with the user's stress, sleep, HRV and body battery in their own Garmin history, cross-referenced with "
        "workouts, habits and his calendar (busy days, early starts, back-to-back events, weekends). For 'what "
        "stresses me', 'what's good for me', 'what helps me sleep better'. Returns 1-3 findings with numbers, or "
        "how many more days it needs. Patterns, not causes: quote them that way.",
        obj_schema({"focus": {"type": "string", "enum": list(FOCUS),
                              "description": "stress = what goes with higher stress; helps = what goes with "
                                             "better numbers; sleep = sleep only; all (default)"}}),
        health_patterns, category="health", timeout_s=60))


class WeeklyPattern:
    """At most one pattern line a week in the morning judgment, and only one it hasn't said before. Most mornings
    it reads one setting and stops; the analysis (and the calendar read) runs only once a week is up."""
    LAST_KEY = "health_patterns_line_day"
    SAID_KEY = "health_patterns_said"

    def __init__(self, db: Any, google: Any, clock: Any) -> None:
        self.db, self.google, self.clock = db, google, clock

    def _said(self) -> set[str]:
        try:
            return set(json.loads(self.db.get_setting(self.SAID_KEY, "") or "[]"))
        except ValueError:
            return set()

    async def next(self) -> dict[str, Any] | None:
        today = self.clock.now().date()
        last = self.db.get_setting(self.LAST_KEY, "") or ""
        if last and (today - date.fromisoformat(last)).days < 7:
            return None
        rows, _ = await gather(self.db, self.google, self.clock)
        if len([r for r in rows if r.get("stress") is not None]) < MIN_DAYS:
            return None
        said = self._said()
        for top in patterns(rows, [*BASE_FACTORS, *habit_factors(self.db)])["found"]:  # strongest first
            key = f"{top['factor']}:{top['outcome']}"
            if key not in said:
                return {**top, "key": key, "brief": top["say"].split(" (")[0]}
        return None

    def mark(self, found: dict[str, Any]) -> None:
        """Called once the line is actually in the morning's three."""
        self.db.set_setting(self.LAST_KEY, self.clock.now().date().isoformat())
        self.db.set_setting(self.SAID_KEY, json.dumps(sorted(self._said() | {found["key"]})))
