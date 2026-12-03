"""Bedtime target from data: on a low-battery night before a heavy, early day, the one bedtime that gets the user
his own usual sleep.

Not advice. Everything in the line is his: the usual night is the median of his real Garmin nights over the
last four weeks (demo and simulator rows never count), the wake time comes from tomorrow's first calendar
event (an airport arrival for a flight), and it only speaks when both hold:

* tonight's body battery is low (under 40), and
* tomorrow is heavy (4+ timed events, 5+ booked hours, or a flight) and starts early enough that the start
  actually sets his wake time (first event before 11 AM).

The evening look-ahead carries it as one sentence; ``bedtime_target`` answers "when should I go to bed?".
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from ..integrations.airports import FLIGHT_RE

LOW_BATTERY = 40
MIN_NIGHTS = 7
HISTORY_DAYS = 28
LATEST_BEFORE = 11                    # a first event before 11 AM sets the wake time
PREP = timedelta(minutes=75)          # up, ready and out the door
AIRPORT = timedelta(hours=2) + timedelta(minutes=45)  # be there 2 h early, plus the drive
FALL_ASLEEP = timedelta(minutes=15)
FLIGHT = FLIGHT_RE
REAL = "source NOT IN ('demo', 'simulator', 'sim')"


def usual_sleep(db: Any, today: date) -> tuple[float | None, int]:
    """Median hours over his real nights in the last four weeks, and how many nights that's from."""
    since = (today - timedelta(days=HISTORY_DAYS)).isoformat()
    rows = db.query(f"SELECT sleep_hours FROM health_daily WHERE date>=? AND date<=? AND sleep_hours>=3 AND "
                    f"sleep_hours<=13 AND {REAL}", (since, today.isoformat()))
    hours = [float(r["sleep_hours"]) for r in rows]
    if len(hours) < MIN_NIGHTS:
        return None, len(hours)
    return round(median(hours), 2), len(hours)


DEBT_NIGHTS = 7
DEBT_SPEAK_H = 5.0  # the evening look-ahead mentions the debt only past this, and only before an early, heavy day


def sleep_debt(db: Any, today: date) -> dict[str, Any] | None:
    """The last seven nights against his usual (the four-week median of his real nights): hours behind (positive)
    or ahead (negative), with each night. None without a usual or with fewer than four of the seven nights."""
    usual, _ = usual_sleep(db, today)
    if usual is None:
        return None
    since = (today - timedelta(days=DEBT_NIGHTS - 1)).isoformat()
    rows = db.query(f"SELECT date, sleep_hours FROM health_daily WHERE date>=? AND date<=? AND sleep_hours>=1 AND "
                    f"sleep_hours<=14 AND {REAL} ORDER BY date", (since, today.isoformat()))
    nights = [{"date": r["date"], "hours": round(float(r["sleep_hours"]), 2),
               "delta": round(float(r["sleep_hours"]) - usual, 2)} for r in rows]
    if len(nights) < 4:
        return None
    debt = round(sum(usual - n["hours"] for n in nights), 1)
    text = (f"{debt:g} h behind your usual over the last {len(nights)} nights" if debt >= 0.5 else
            f"{-debt:g} h ahead of your usual over the last {len(nights)} nights" if debt <= -0.5 else
            f"right on your usual over the last {len(nights)} nights")
    return {"debt_h": debt, "usual_h": usual, "nights": nights, "text": text}


def battery_now(db: Any, today: date) -> float | None:
    row = db.one(f"SELECT body_battery FROM health_daily WHERE date>=? AND body_battery IS NOT NULL AND {REAL} "
                 "ORDER BY date DESC LIMIT 1", ((today - timedelta(days=1)).isoformat(),))
    return float(row["body_battery"]) if row else None


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _span(hours: float) -> str:
    h, m = divmod(round(hours * 60), 60)
    return f"{h} h" + (f" {m:02d} m" if m else "")


def plan_tomorrow(events: list[dict[str, Any]], tomorrow: date, tz: Any) -> dict[str, Any] | None:
    """How heavy tomorrow is and when he has to be up for it. None when tomorrow isn't early and heavy."""
    timed = []
    for ev in events:
        if ev.get("all_day"):
            continue
        try:
            start = datetime.fromisoformat(str(ev["start"]))
            end = datetime.fromisoformat(str(ev.get("end") or ev["start"]))
        except (KeyError, ValueError):
            continue
        start = start if start.tzinfo else start.replace(tzinfo=tz)
        end = end if end.tzinfo else end.replace(tzinfo=tz)
        if start.astimezone(tz).date() != tomorrow:
            continue
        timed.append((start.astimezone(tz), end.astimezone(tz), str(ev.get("title") or "something")))
    if not timed:
        return None
    timed.sort()
    first_start, _, first_title = timed[0]
    booked = sum(max(0.0, (e - s).total_seconds() / 3600) for s, e, _ in timed)
    flight = next(((s, t) for s, _, t in timed if FLIGHT.search(t)), None)
    heavy = len(timed) >= 4 or booked >= 5 or flight is not None
    if not heavy or first_start.hour >= LATEST_BEFORE:
        return None
    if flight is not None and flight[0] == first_start:
        wake, why = first_start - AIRPORT, f"{first_title} at {_clock(first_start)}"
    else:
        wake, why = first_start - PREP, f"{first_title} at {_clock(first_start)}"
    return {"wake": wake, "why": why, "events": len(timed), "booked_h": round(booked, 1),
            "flight": flight is not None}


def next_day(now: datetime) -> date:
    """The day the coming sleep leads into: asked before 4 AM, that's today."""
    return now.date() if now.hour < 4 else now.date() + timedelta(days=1)


def bedtime_target(db: Any, events: list[dict[str, Any]], now: datetime, force: bool = False,
                   wake: datetime | None = None) -> dict[str, Any] | None:
    """The bedtime line, or None when it isn't warranted (``force`` skips the low-battery check, for a direct
    question; tomorrow still has to set the wake time). ``wake`` is the morning plan's wake-up from his own steps,
    used in place of the flat prep time so the two never disagree."""
    tomorrow = next_day(now)
    usual, nights = usual_sleep(db, now.date())
    if usual is None:
        return None
    battery = battery_now(db, now.date())
    debt = sleep_debt(db, now.date())
    behind = debt is not None and debt["debt_h"] > DEBT_SPEAK_H  # a week of short nights counts like a low battery
    if not force and (battery is None or battery >= LOW_BATTERY) and not behind:
        return None
    plan = plan_tomorrow(events, tomorrow, now.tzinfo)
    if plan is None:
        return None
    if wake is not None:
        plan["wake"] = wake
    bed =plan["wake"] - timedelta(hours=usual) - FALL_ASLEEP
    bed = bed.replace(minute=(bed.minute // 5) * 5, second=0, microsecond=0)  # a time you'd say out loud
    if bed <= now:
        left = max(0.0, (plan["wake"] - now - FALL_ASLEEP).total_seconds() / 3600)
        text = (f"Your usual {_span(usual)} before {plan['why']} meant lights out by {_clock(bed)}; "
                f"from now it's about {_span(left)}.")
    else:
        load = (f"{plan['events']} things on the calendar" if plan["events"] >= 4
                else f"{plan['booked_h']:g} hours booked" if plan["booked_h"] >= 5 else "a flight")
        head = (f"Body battery's at {round(battery)} and tomorrow" if battery is not None and battery < LOW_BATTERY
                else f"You're {debt['debt_h']:g} h behind on sleep this week and tomorrow" if behind and debt
                else "Tomorrow")
        if tomorrow == now.date():
            head = head.replace("Tomorrow", "Today").replace("tomorrow", "today")
        text = (f"{head} starts with {plan['why']} ({load}). Lights out by {_clock(bed)} gets you your usual "
                f"{_span(usual)}.")
    return {"text": text, "bed": bed.isoformat(timespec="minutes"), "wake": plan["wake"].isoformat(timespec="minutes"),
            "usual_sleep_h": usual, "nights": nights, "battery": battery}


def register_bedtime_tools(registry: Any, db: Any, clock: Any, google: Any, morning: Any = None) -> None:
    from ..skills.registry import Tool, obj_schema

    async def when_to_sleep(a: dict[str, Any], c: Any) -> Any:
        now = clock.now()
        start = datetime.combine(next_day(now), datetime.min.time(), tzinfo=now.tzinfo)
        events = []
        if google is not None and getattr(google, "name", "") != "fixture":  # sample events aren't his day
            try:
                events = await google.events(start, start + timedelta(days=1))
            except Exception:  # noqa: BLE001
                events = []
        plan = await morning.plan(start.date()) if morning is not None else None
        out = bedtime_target(db, events, now, force=True,
                             wake=datetime.fromisoformat(plan["wake_iso"]) if plan else None)
        if out is None:
            usual, nights = usual_sleep(db, now.date())
            return {"note": ("Not enough real nights on file yet (need 7 from Garmin) to know his usual sleep."
                             if usual is None else
                             f"His usual is {_span(usual)} (from {nights} nights), and tomorrow doesn't start early "
                             "enough to set a wake time. Say so plainly; no generic sleep advice.")}
        return {**out, "note": "Say the text; it's from his own nights and calendar. No generic sleep advice."}

    registry.register(Tool(
        "bedtime_target", "When the user should go to bed tonight to get his own usual sleep before tomorrow's first "
        "commitment (from his Garmin history and calendar). Use for 'when should I go to bed?'.",
        obj_schema({}, []), when_to_sleep, category="health", skill_callable=False))
