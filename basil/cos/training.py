"""Readiness-adjusted training: on a low-readiness day with a heavy session of the user's own on the calendar,
Basil suggests the lighter alternative for that exact session, with the watch numbers that triggered it
("Lower body at 5 PM → swap: same lifts at ~70%, 2 sets fewer, stop 3 reps short · sleep 5.2 h, resting HR
+6, HRV −21%").

* Only the user's own sessions: client sessions (Acme Coaching, the gym keywords) are never touched.
* Only real data: the simulator's sample health never triggers it, and with no readiness score there's no line.
* Once the session is over, or a workout is already logged today, there's nothing to swap.
* The lighter version is specific to the session type (lower, upper, push, pull, intervals, long run), never
  generic advice, and it's a suggestion: nothing on the calendar changes. Not medical advice.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable

LOW = 60  # readiness under this is a "take it easier" day (the health module's own label line)

# push, pull, lower and upper name a session only as the whole title or beside a training word ("pull request" isn't)
_SPLIT = (r"(?:push|pull|lower|upper)(?=$|\s*[:(/&+,]|\s+(?:[abc12]\b|day|body|session|workout|lift|pull\b|push\b|"
          r"heavy|-))")
TRAINING_RE = re.compile(r"\b(lift|lifting|workout|train|training|gym|legs?|" + _SPLIT + r"|squats?|deadlifts?|"
                         r"bench|run|running|intervals?|tempo|hiit|conditioning|sprints?|long run|zone ?2|"
                         r"mobility|yoga|recovery|easy|walk)\b", re.I)
LIGHT_RE = re.compile(r"\b(mobility|yoga|recovery|easy|walk|zone ?2|stretch|deload)\b", re.I)
HEAVY_RE = re.compile(r"\b(heavy|max|pr|1rm|top set|legs?|" + _SPLIT + r"|squats?|deadlifts?|bench|"
                      r"intervals?|tempo|hiit|sprints?|conditioning|long run|lift|lifting)\b", re.I)

ALTERNATIVES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(intervals?|hiit|sprints?|tempo|conditioning)\b", re.I),
     "30–40 min easy zone 2 instead of the hard efforts"),
    (re.compile(r"\blong run\b", re.I), "cut it to half the distance at an easy, conversational pace"),
    (re.compile(r"\b(run|running)\b", re.I), "an easy 20–30 min, conversational pace"),
    (re.compile(r"\b(legs?|lower|squats?|deadlifts?)\b", re.I),
     "same lifts at ~70% of your working weight, 2 sets fewer, stop 3 reps short; skip the heavy hinge"),
    (re.compile(r"\b(" + _SPLIT + r"|bench)\b", re.I),
     "same lifts at ~70% of your working weight, 2 sets fewer, stop 3 reps short"),
]
DEFAULT_ALT = "~70% of your working weights, 2 sets fewer, stop 3 reps short, or 30 min zone 2 + mobility"


def _start(e: dict[str, Any], tz: Any) -> datetime | None:
    raw = str(e.get("start") or "")
    if len(raw) <= 10:
        return None
    try:
        d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=tz)


def _end(e: dict[str, Any], tz: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(e.get("end") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=tz)


def intensity(title: str) -> str:
    if LIGHT_RE.search(title):
        return "light"
    if HEAVY_RE.search(title):
        return "heavy"
    return "moderate"


def lighter(title: str) -> str:
    for pattern, alt in ALTERNATIVES:
        if pattern.search(title):
            return alt
    return DEFAULT_ALT


def own_sessions(events: list[dict[str, Any]], now: datetime,
                 is_client: Callable[[dict[str, Any]], bool] | None = None) -> list[dict[str, Any]]:
    """Today's training sessions of the user's own that haven't ended yet (client sessions left out)."""
    out = []
    for e in events:
        if e.get("all_day"):
            continue
        title = str(e.get("title") or "")
        if not TRAINING_RE.search(title):
            continue
        if is_client is not None and is_client(e):
            continue
        start, end = _start(e, now.tzinfo), _end(e, now.tzinfo)
        if start is None or start.date() != now.date() or (end is not None and end <= now):
            continue
        out.append({**e, "_start": start, "intensity": intensity(title)})
    return sorted(out, key=lambda e: e["_start"])


def numbers(latest: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """The watch numbers behind a low score, each against his own week where there's a baseline."""
    out: list[str] = []
    sleep = latest.get("sleep_hours")
    if sleep is not None and sleep < 7:
        out.append(f"sleep {float(sleep):.1f} h")
    rhr, base_rhr = latest.get("resting_hr"), baseline.get("resting_hr")
    if rhr is not None and base_rhr and rhr - base_rhr >= 3:
        out.append(f"resting HR {round(rhr)} ({rhr - base_rhr:+.0f} vs your week)")
    hrv, base_hrv = latest.get("hrv"), baseline.get("hrv")
    if hrv is not None and base_hrv and hrv / base_hrv < 0.9:
        out.append(f"HRV {round(hrv)} ms ({(hrv / base_hrv - 1) * 100:+.0f}% vs your week)".replace("-", "−"))
    battery = latest.get("body_battery")
    if battery is not None and battery < 50:
        out.append(f"body battery {round(battery)}")
    return out


def _fmt_time(d: datetime) -> str:
    return d.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def swap_suggestion(summary: dict[str, Any], events: list[dict[str, Any]], now: datetime,
                    is_client: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any] | None:
    """The lighter-session suggestion for today, or None when the day, the data or the plan don't call for it."""
    if not summary or summary.get("demo"):
        return None
    readiness = summary.get("readiness") or {}
    score = readiness.get("score")
    latest = summary.get("latest") or {}
    if score is None or score >= LOW or str(latest.get("date") or "")[:10] not in (now.date().isoformat(), ""):
        return None
    today = now.date().isoformat()
    if any(str(w.get("date")) == today for w in summary.get("workouts_7d") or []):
        return None  # already trained today
    heavy = [s for s in own_sessions(events, now, is_client) if s["intensity"] == "heavy"]
    if not heavy:
        return None
    s = heavy[0]
    title = str(s.get("title") or "")
    nums = numbers(latest, summary.get("baseline_7d") or {})
    alt = lighter(title)
    when = _fmt_time(s["_start"])
    text = f"Readiness {round(score)}: lighter {title} at {when}?" + (f" {', '.join(nums[:3])}" if nums else "")
    return {"key": f"train:swap:{today}:{s.get('id', title)}", "kind": "training", "icon": "health", "tone": "warn",
            "text": text, "session": title, "at": s["_start"].isoformat(timespec="minutes"), "score": score,
            "numbers": nums, "lighter": alt, "rank": 2, "urgent": False,
            "say": (f"Your readiness is {round(score)}" + (f": {', '.join(nums[:2])}" if nums else "")
                    + f". For {title} at {when}, the lighter version is {alt}.")}


def register_training_tools(registry: Any, health: Any, google: Any, clock: Any,
                            is_client: Callable[[dict[str, Any]], bool] | None = None) -> None:
    from datetime import timedelta

    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        now = clock.now()
        summary = health.summary(now.date())
        if summary.get("demo"):
            return {"available": False, "note": "Only simulator sample data: no real readiness to go on. Say so."}
        events: list[dict[str, Any]] = []
        if google is not None and getattr(google, "name", "") != "fixture":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                events = await google.events(start, start + timedelta(days=1))
            except Exception:  # noqa: BLE001
                events = []
        sessions = own_sessions(events, now, is_client)
        swap = swap_suggestion(summary, events, now, is_client)
        r = summary.get("readiness") or {}
        return {"readiness": r.get("score"), "label": r.get("label"),
                "numbers": numbers(summary.get("latest") or {}, summary.get("baseline_7d") or {}),
                "sessions_today": [{"title": s["title"], "at": s["_start"].isoformat(timespec="minutes"),
                                    "intensity": s["intensity"]} for s in sessions],
                "swap": {k: swap[k] for k in ("session", "at", "lighter")} if swap else None,
                "note": ("Answer from these numbers only, briefly. If swap is set, suggest the lighter version for "
                         "that session; if not, say his numbers support the plan. Rough heuristic, not medical advice.")}

    registry.register(Tool(
        "training_today",
        "Should the user train as planned today? Checks his real readiness (sleep, resting HR, HRV, body battery vs his "
        "own week) against today's own training sessions on the calendar and, on a low day, gives the lighter "
        "version of that exact session. Use for 'should I lift heavy today?', 'am I recovered?', 'go easy?'.",
        obj_schema({}, []), run, category="health"))
