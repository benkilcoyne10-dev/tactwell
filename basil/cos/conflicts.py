"""Conflict radar: find a day's clashes before they happen.

Two calendar items that overlap, an event that sits inside a flight, a connection too tight to make, and a
deadline that lands on a travel day (worse when it's due while you're in the air). Pure rules over plain
dicts, so it's testable and the same every time. ``HeadsUp`` feeds it the calendar, flights and key dates,
shows tomorrow's clashes as heads-up chips and says them in the evening look-ahead (the day before).

Inputs: events and flights are {"title", "start", "end"} with timezone-aware datetimes; deadlines are
{"title", "date"} with a date and an optional "time" ("HH:MM"). All-day events ({"all_day": True}) never
count as overlapping. Every conflict carries "at", the moment it bites, so a caller can skip ones in the past.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

TIGHT_CONNECTION = timedelta(minutes=40)  # under this between landing and the next departure is a sprint


def _fmt(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _leg_name(title: str) -> str:
    code = re.search(r"\b([A-Z]{2})\s?(\d{3,4})\b", title)
    return f"{code.group(1)} {code.group(2)}" if code else title


SHORT_BLOCK = timedelta(minutes=15)


def _tucked_in(outer: dict[str, Any], inner: dict[str, Any]) -> bool:
    """A short block (15 min or less) that sits wholly inside a longer event fits around it."""
    span = inner["end"] - inner["start"]
    return (span <= SHORT_BLOCK < outer["end"] - outer["start"]
            and outer["start"] <= inner["start"] and inner["end"] <= outer["end"])


def find_conflicts(day: date, events: list[dict[str, Any]], flights: list[dict[str, Any]] | None = None,
                   deadlines: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    flights = flights or []
    timed = sorted((e for e in events if not e.get("all_day") and e["start"].date() == day),
                   key=lambda e: e["start"])
    out: list[dict[str, Any]] = []
    for i, a in enumerate(timed):
        for b in timed[i + 1:]:
            if b["start"] >= a["end"]:
                break
            if _tucked_in(a, b) or _tucked_in(b, a):
                continue  # a 10-minute habit block inside a 4-hour install window is not a clash
            out.append({"kind": "overlap", "items": [a["title"], b["title"]], "at": b["start"],
                        "text": f"{a['title']} ({_fmt(a['start'])}–{_fmt(a['end'])}) overlaps "
                                f"{b['title']} ({_fmt(b['start'])}–{_fmt(b['end'])})."})
    legs = sorted((f for f in flights if f["start"].date() == day or f["end"].date() == day),
                  key=lambda f: f["start"])
    for f in legs:
        for e in timed:
            if e["start"] < f["end"] and e["end"] > f["start"]:
                out.append({"kind": "during_flight", "items": [e["title"], f["title"]], "at": e["start"],
                            "text": f"{e['title']} at {_fmt(e['start'])} is while you're on {f['title']} "
                                    f"({_fmt(f['start'])}–{_fmt(f['end'])})."})
    for a, b in zip(legs, legs[1:]):
        gap = b["start"] - a["end"]
        if timedelta(0) <= gap < TIGHT_CONNECTION:
            mins = round(gap.total_seconds() / 60)
            out.append({"kind": "tight_connection", "items": [a["title"], b["title"]], "at": a["end"],
                        "text": f"Only {mins} min to connect: {_leg_name(a['title'])} lands {_fmt(a['end'])}, "
                                f"{_leg_name(b['title'])} leaves {_fmt(b['start'])}."})
    if legs:
        for d in deadlines or []:
            if d["date"] != day:
                continue
            due = None
            if d.get("time"):
                hh, mm = (int(x) for x in str(d["time"]).split(":"))
                due = datetime.combine(day, datetime.min.time(), tzinfo=legs[0]["start"].tzinfo).replace(
                    hour=hh, minute=mm)
            airborne = next((f for f in legs if due and f["start"] <= due <= f["end"]), None)
            if airborne is not None:
                out.append({"kind": "deadline_in_flight", "items": [d["title"], airborne["title"]], "at": due,
                            "text": f"{d['title']} is due at {_fmt(due)}, while you're on {airborne['title']} "
                                    f"({_fmt(airborne['start'])}–{_fmt(airborne['end'])}). Get it in before you board."})
                continue
            out.append({"kind": "deadline_travel_day", "items": [d["title"], legs[0]["title"]],
                        "at": due or legs[0]["start"],
                        "text": f"{d['title']} is due the day you fly ({legs[0]['title']} at "
                                f"{_fmt(legs[0]['start'])})."})
    return out


def split_calendar(raw: list[dict[str, Any]], tz: Any,
                   is_flight: Callable[[str], bool]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Google-style events (ISO strings) → (events, flights) with aware datetimes. Rows that can't be read are
    skipped; an event with no end is treated as an hour long."""
    events: list[dict[str, Any]] = []
    flights: list[dict[str, Any]] = []
    for ev in raw:
        try:
            start = datetime.fromisoformat(str(ev["start"]))
            end = datetime.fromisoformat(str(ev["end"])) if ev.get("end") else start + timedelta(hours=1)
        except (KeyError, ValueError):
            continue
        if start.tzinfo is None:
            start = start.replace(tzinfo=tz)
        if end.tzinfo is None:
            end = end.replace(tzinfo=tz)
        row = {"title": str(ev.get("title") or "Event"), "start": start.astimezone(tz), "end": end.astimezone(tz),
               "all_day": bool(ev.get("all_day"))}
        (flights if not row["all_day"] and is_flight(row["title"]) else events).append(row)
    return events, flights
