"""Signature sprint planner: where and when the user's next nomination signatures are most likely, from his own sheet
log only (place, weekday, hour when he logged one, and the yield of each outing). Plain code, no model call.

An outing is one logged sheet. A place or weekday needs at least two outings before Basil calls it a pattern;
with less, he says how many more it takes instead of guessing. Given today and the last collecting day, he also
names the next date that falls on the best weekday, so the answer is a plan, not just a statistic.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

MIN_OUTINGS = 2

_ASK = re.compile(
    r"\b(signature sprint|where (should|do|can) i (go )?(get|collect|gather) (more )?signatures"
    r"|(best|where|when)\b.{0,30}\bsignatures?\b.{0,20}\b(fastest|most|best)"
    r"|(best|good) (place|time|day|spot)s? (to|for) (get|collect|gather)?\s*signatures?)\b", re.I)


def is_sprint_request(text: str) -> bool:
    return bool(_ASK.search(text or ""))


def _rank(groups: dict[str, list[int]]) -> list[dict[str, Any]]:
    rows = [{"key": k, "outings": len(v), "total": sum(v), "per_outing": round(sum(v) / len(v), 1)}
            for k, v in groups.items() if len(v) >= MIN_OUTINGS]
    return sorted(rows, key=lambda r: (-r["per_outing"], -r["outings"]))


def _next_on(weekday: str, today: date, last_day: date | None) -> str | None:
    for i in range(7):
        d = today + timedelta(days=i)
        if f"{d:%A}" == weekday:
            return d.isoformat() if last_day is None or d <= last_day else None
    return None


def plan(sheets: list[dict[str, Any]], today: date | None = None, last_day: date | None = None) -> dict[str, Any]:
    places: dict[str, list[int]] = defaultdict(list)
    days: dict[str, list[int]] = defaultdict(list)
    hours: dict[str, list[int]] = defaultdict(list)
    for s in sheets:
        try:
            n, d = int(s.get("count") or 0), date.fromisoformat(str(s.get("date")))
        except (TypeError, ValueError):
            continue
        if n <= 0:
            continue
        where = str(s.get("where") or "").strip()
        if where:
            places[where.lower()].append(n)
        days[f"{d:%A}"].append(n)
        hour = s.get("hour")
        if isinstance(hour, int) and 0 <= hour <= 23:
            hours[f"{hour:02d}:00"].append(n)
    names: dict[str, str] = {}  # each place under the first spelling the user logged it with
    for s in sheets:
        w = str(s.get("where") or "").strip()
        names.setdefault(w.lower(), w)
    best_places = [{**r, "place": names.get(r["key"], r["key"])} for r in _rank(places)]
    out: dict[str, Any] = {"outings": sum(len(v) for v in days.values()), "places": best_places[:3],
                           "days": _rank(days)[:3], "hours": _rank(hours)[:3], "next": None}
    if today is not None and out["days"]:
        out["next"] = _next_on(out["days"][0]["key"], today, last_day)
    out["line"] = line(out)
    return out


def line(p: dict[str, Any]) -> str:
    if not p["outings"]:
        return "No signature sheets logged yet, so there's no pattern to plan from."
    if not p["places"] and not p["days"]:
        need = MIN_OUTINGS - min(p["outings"], MIN_OUTINGS - 1)
        return (f"{p['outings']} sheet{'s' if p['outings'] != 1 else ''} logged; {need} more at the same place or "
                "on the same day and I can say where your signatures come fastest.")
    bits = []
    if p["places"]:
        top = p["places"][0]
        bits.append(f"{top['place']} yields most: {top['per_outing']:g} a sheet over {top['outings']} outings")
    if p["days"]:
        d = p["days"][0]
        bits.append(f"{d['key']}s average {d['per_outing']:g}")
    if p["hours"]:
        bits.append(f"around {p['hours'][0]['key']} is your best hour")
    text = "; ".join(bits) + "."
    if p.get("next"):
        nd = date.fromisoformat(p["next"])
        text += f" Next {nd:%A}: {nd:%b} {nd.day}."
    return text


class SignatureSprint:
    """Voice answer for "where should I get signatures?", from the candidacy log; instant, no model call."""

    def __init__(self, candidacy: Any, clock: Any) -> None:
        self.candidacy = candidacy
        self.clock = clock

    def current(self) -> dict[str, Any]:
        kit = self.candidacy.kit()
        return plan(kit["sheets"], today=self.clock.now().date(),  # same order as the card, so they agree
                    last_day=date.fromisoformat(kit["collect_by"]))

    def answer(self, text: str) -> str | None:
        if not is_sprint_request(text):
            return None
        return self.current()["line"]


def register_sprint_tools(registry: Any, candidacy: Any, clock: Any = None) -> None:
    from ..skills.registry import Tool, obj_schema

    async def sprint(a: dict[str, Any], c: Any) -> Any:
        if clock is not None:
            return SignatureSprint(candidacy, clock).current()
        return plan(candidacy.sheets())

    registry.register(Tool(
        "signature_sprint",
        "Where and when the user's nomination signatures come fastest, from his own sheet log: best places, "
        "weekdays and hours by signatures per outing (needs 2+ outings each), plus the next date on the best "
        "weekday. Plain numbers, no guessing.",
        obj_schema({}), sprint, category="cos", skill_callable=False))
