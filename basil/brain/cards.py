"""Rich answer cards: when Basil answers from the weather, the calendar, packages, the house or a what-if, the chat shows
the data itself as a small card under the reply, not just the sentence.

``answer_card(tool_name, value)`` turns a tool's raw result into a compact, display-ready card (or None for tools
that don't have one). It runs on the result Basil already has, with no extra calls, and keeps each card small
enough for the event bus. Demo sources say so: a fixture calendar is marked ``demo``; the HUD marks the
simulator's house itself.
"""
from __future__ import annotations

from typing import Any

MAX_ROWS = 6


def _weather(v: dict[str, Any]) -> dict[str, Any] | None:
    now = v.get("now") or {}
    if not now:
        return None
    hours = [{"time": str(h.get("time", ""))[11:16] or str(h.get("time", "")), "temp_f": h.get("temp_f"),
              "precip_pct": h.get("precip_pct")} for h in (v.get("next_hours") or [])[:12:2]]
    days = [{"date": d.get("date"), "high_f": d.get("high_f"), "low_f": d.get("low_f"), "label": d.get("label"),
             "precip_pct": d.get("precip_pct")} for d in (v.get("days") or [])[:5]]
    return {"kind": "weather", "now": {k: now.get(k) for k in ("temp_f", "feels_f", "wind_mph", "label", "icon")},
            "hours": hours, "days": days, "stale": bool(v.get("stale"))}


def _calendar(v: dict[str, Any]) -> dict[str, Any] | None:
    events = v.get("events")
    if not isinstance(events, list):
        return None
    rows = [{"title": str(e.get("title") or "(no title)")[:80], "start": e.get("start"), "end": e.get("end"),
             "all_day": bool(e.get("all_day")), "location": str(e.get("location") or "")[:60]}
            for e in events[:MAX_ROWS]]
    return {"kind": "calendar", "events": rows, "more": max(0, len(events) - MAX_ROWS),
            "demo": v.get("provider") == "fixture"}


def _packages(v: dict[str, Any]) -> dict[str, Any] | None:
    pkgs = v.get("arriving")
    if not isinstance(pkgs, list):
        return None
    rows = [{k: p.get(k) for k in ("id", "label", "sender", "status", "when", "tone")} for p in pkgs[:MAX_ROWS]]
    return {"kind": "packages", "packages": rows, "more": max(0, len(pkgs) - MAX_ROWS)}


def _house(v: dict[str, Any]) -> dict[str, Any] | None:
    if "locks" not in v and "lights" not in v:
        return None
    lights = v.get("lights") or {}
    t = v.get("thermostat") or {}
    return {"kind": "house", "mode": v.get("mode"),
            "lights_on": sorted(room for room, s in lights.items() if str(s).startswith("on")),
            "lights_total": len(lights),
            "unlocked": sorted(d for d, s in (v.get("locks") or {}).items() if s not in ("locked", "unknown")),
            "unread": sorted(d for d, s in (v.get("locks") or {}).items() if s == "unknown"),
            "locks_total": len(v.get("locks") or {}),
            "garage_open": {"OPEN": True, "closed": False}.get(v.get("garage")),  # None: unread or not set up
            "motion": list(v.get("motion") or [])[:4],
            "thermostat": {k: t.get(k) for k in ("current_f", "target_f", "mode")} if t else None}


def _cell(v: Any, unit: str) -> str:
    if v is None:
        return "—"
    if unit == "$" and isinstance(v, (int, float)):
        return f"${v:,.0f}"
    if unit == "h" and isinstance(v, (int, float)):
        return f"{v:g} h"
    return str(v)


def _whatif(v: dict[str, Any]) -> dict[str, Any] | None:
    """The side-by-side what-if card: option names as columns, one row per measure, strings ready to draw.
    ``same`` marks a row where every option matches, so the HUD can dim it and the differences stand out.
    No row is marked better or worse: the choice stays the user's."""
    opts, rows = v.get("options"), v.get("rows")
    if not isinstance(opts, list) or not isinstance(rows, list) or len(opts) < 2:
        return None
    n = min(3, len(opts))
    out = []
    for r in rows[:9]:
        vals = list(r.get("values") or [])[:n]
        out.append({"label": str(r.get("label") or "")[:40], "cells": [_cell(x, str(r.get("unit") or "")) for x in vals],
                    "same": len(set(map(str, vals))) == 1})
    return {"kind": "whatif", "names": [str(o.get("name") or "")[:28] for o in opts[:n]], "rows": out,
            "facts": [str(f)[:160] for f in (v.get("facts") or [])[:4]], "note": str(v.get("note") or "The choice is yours.")[:220]}


BUILDERS = {"local_weather": _weather, "calendar_events": _calendar, "packages": _packages,
            "get_house_state": _house, "what_if": _whatif}


def answer_card(name: str, value: Any) -> dict[str, Any] | None:
    """The card for one tool result, or None. Never raises: a card is a nicety, the answer is the text."""
    build = BUILDERS.get(name)
    if build is None or not isinstance(value, dict) or value.get("available") is False:
        return None
    try:
        return build(value)
    except Exception:  # noqa: BLE001
        return None
