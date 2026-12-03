"""Basil's read on today: one line, in his voice, that reads the day from real data.

It changes through the day: the morning plan (what's on, how recovered he is, anything coming),
a midday "running tight" / "free until", and the evening look-ahead to tomorrow. Each clause is a
*fact* with its own tab, so the HUD can make every part tappable. Clauses the user confirmed he acts on
("What Basil has noticed") lead. Smarter, not naggy: each clause carries a number, a time, a gap or a
change; nothing generic. Simulator data (the fixture calendar, demo health rows) never appears.

Pure function: no I/O, so it's cheap to compute on every /api/today refresh and easy to test.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from ..redact import strip_street_address

# notice kinds (from notice feedback) -> the clause kind they make lead
ACTS_ON_MAP = {"package": "arriving", "packages": "arriving", "headsup": "heads_up", "heads_up": "heads_up",
               "weather": "weather", "route_weather": "weather", "calendar": "calendar", "event": "calendar",
               "health": "recovery", "recovery": "recovery", "flight": "heads_up", "deadline": "heads_up"}
BASE_ORDER = ["tight", "calendar", "heads_up", "weather", "recovery", "arriving"]
TIGHT_MIN = 20
DEADLINE = re.compile(r"\s*due\b\s*[:\-–]", re.I)


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def _dur(minutes: float) -> str:
    minutes = int(round(minutes))
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d} m" if h and m else f"{h} h" if h else f"{m} min"


def _when(value: Any, tz: Any) -> datetime | None:
    text = str(value or "")
    if len(text) <= 10:  # all-day: no clock time to plan around
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=tz)
    return moment.astimezone(tz) if tz is not None else moment


def phase_of(now: datetime) -> str:
    return "morning" if now.hour < 12 else "midday" if now.hour < 17 else "evening"


def _timed(events: list[dict[str, Any]], tz: Any) -> list[tuple[datetime, datetime, str]]:
    out = []
    for e in events:
        start, end = _when(e.get("start"), tz), _when(e.get("end"), tz)
        if start is None or e.get("all_day"):
            continue
        # the read is shown on Today and spoken: a house number pasted into a title never reaches either
        out.append((start, end or start + timedelta(hours=1), strip_street_address(str(e.get("title") or "Event").strip())))
    return sorted(out)


def read_day(now: datetime, events: list[dict[str, Any]] | None = None, calendar_real: bool = True,
             health: dict[str, Any] | None = None, heads_up: list[dict[str, Any]] | None = None,
             arriving: list[dict[str, Any]] | None = None, acts_on: list[str] | None = None) -> dict[str, Any]:
    tz = now.tzinfo
    phase = phase_of(now)
    facts: list[dict[str, Any]] = []
    today: date = now.date()
    timed = _timed(events or [], tz) if calendar_real else []
    left = [t for t in timed if t[1] > now and t[0].date() == today]
    tomorrow = [t for t in timed if t[0].date() == today + timedelta(days=1)]

    # -------------------------------------------------- calendar: load, gaps, the look-ahead
    if calendar_real and events is not None:
        # a "DUE: …" block marks a deadline, not somewhere to be: two due the same night are no squeeze
        meetings = [t for t in left if not DEADLINE.match(t[2])]
        gaps = [(b[0] - a[1]).total_seconds() / 60 for a, b in zip(meetings, meetings[1:])]
        tight = [(g, a, b) for g, a, b in zip(gaps, meetings, meetings[1:]) if 0 <= g < TIGHT_MIN]
        if tight and phase != "evening":
            g, a, b = tight[0]
            facts.append({"kind": "tight", "tab": "Today",
                          "text": f"only {_dur(g)} between {a[2]} and {b[2]}" if g else f"{a[2]} runs straight into {b[2]}"})
        if phase == "morning":
            if left:
                first = left[0]
                n = len(left)
                facts.append({"kind": "calendar", "tab": "Today",
                              "text": f"{n} thing{'s' if n != 1 else ''} on today, first {first[2]} at {_clock(first[0])}"})
        elif phase == "midday":
            upcoming = [t for t in left if t[0] > now]
            if upcoming:
                free = (upcoming[0][0] - now).total_seconds() / 60
                if free >= 45 and not tight:
                    facts.append({"kind": "calendar", "tab": "Today",
                                  "text": f"{_dur(free)} free before {upcoming[0][2]} at {_clock(upcoming[0][0])}"})
                elif not tight:
                    facts.append({"kind": "calendar", "tab": "Today",
                                  "text": f"{upcoming[0][2]} at {_clock(upcoming[0][0])}, {_dur(free)} from now"})
            elif timed and any(t[0].date() == today for t in timed):
                facts.append({"kind": "calendar", "tab": "Today", "text": "clear for the rest of the day"})
        else:
            tonight = [t for t in left if t[0] > now]
            if tonight:
                facts.append({"kind": "calendar", "tab": "Today",
                              "text": f"{tonight[0][2]} still to come at {_clock(tonight[0][0])}"})
            if tomorrow:
                n = len(tomorrow)
                facts.append({"kind": "calendar", "tab": "Today",
                              "text": f"tomorrow starts with {tomorrow[0][2]} at {_clock(tomorrow[0][0])}"
                                      + (f" ({n} things)" if n > 1 else "")})
            elif events is not None:
                facts.append({"kind": "calendar", "tab": "Today", "text": "nothing on tomorrow's calendar yet"})

    # -------------------------------------------------- recovery: real data only, morning and midday
    if health and not health.get("demo") and phase != "evening":
        ready = health.get("readiness") or {}
        if ready.get("score") is not None:
            why = (ready.get("reasons") or [""])[0]
            facts.append({"kind": "recovery", "tab": "Health",
                          "text": f"recovery {ready['score']}, {ready['label']}" + (f" ({why})" if why else "")})

    # -------------------------------------------------- heads-up: flights, deadlines, weather
    for item in heads_up or []:
        text = str(item.get("short") or item.get("text") or "").replace(" · ", " at ").strip()
        if not text:
            continue
        kind = "weather" if item.get("kind") in ("weather", "route_weather") else "heads_up"
        if any(f["kind"] == kind for f in facts):
            continue
        facts.append({"kind": kind, "tab": "Today", "text": text, "urgent": bool(item.get("urgent"))})

    # -------------------------------------------------- what's arriving today (or late)
    landing = [p for p in arriving or [] if str(p.get("when", "")).startswith(("Arriving today", "Out for delivery",
                                                                            "Late", "Delayed"))]
    if landing and phase != "evening":
        p = landing[0]
        facts.append({"kind": "arriving", "tab": "Today", "text": f"{p['label']}: {p['when'].lower()}"})
    elif phase == "evening":
        due = [p for p in arriving or [] if str(p.get("when", "")).startswith("Arriving tomorrow")]
        if due:
            facts.append({"kind": "arriving", "tab": "Today", "text": f"{due[0]['label']} arrives tomorrow"})

    # -------------------------------------------------- order: urgent, then what the user acts on, then the base order
    lead = [ACTS_ON_MAP.get(k, k) for k in acts_on or []]

    def rank(f: dict[str, Any]) -> tuple[int, int, int]:
        acted = lead.index(f["kind"]) if f["kind"] in lead else len(lead)
        return (0 if f.get("urgent") else 1, acted, BASE_ORDER.index(f["kind"]) if f["kind"] in BASE_ORDER else 99)

    facts.sort(key=rank)
    shown = facts[:3]
    if not shown:
        return {"phase": phase, "text": "", "facts": [], "more": 0}
    first = shown[0]["text"]
    parts = [first[0].upper() + first[1:]] + [f["text"] for f in shown[1:]]
    return {"phase": phase, "text": "; ".join(parts) + ".", "facts": shown, "more": len(facts) - len(shown)}
