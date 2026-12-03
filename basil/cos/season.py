"""Lacrosse season: practices and games on the key-dates engine, district paperwork as open loops.

Events are key dates marked ``routine``: The user knows when practice is, so they get no countdown, spoken line or
crunch week; the week plan and the schedule answer see them. Paperwork is a loop that moves from the user's to-do to
waiting on the district to closed, so the usual overdue handling covers it. Basil sends and submits nothing.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from .keydates import countdown_text

TAG = "lacrosse"
KINDS = ("practice", "game", "tryout", "meeting")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
STEPS = ("todo", "sent", "done")
DISTRICT = "the school district"
PREFIX = "Lacrosse paperwork: "
MAX_DAYS = 200  # longer than a season: a mistyped year is refused
_SCHEDULE = re.compile(r"^(?:what(?:'s| is) |show (?:me )?)?(?:the |my |our )?lacrosse schedule$", re.I)
_NEXT = re.compile(r"^when(?:'s| is) (?:the |my |our )?next lacrosse (?P<kind>game|practice)$", re.I)
_PAPER = re.compile(r"^(?:(?:what(?:'s| is)|where(?:'s| is)|how(?:'s| is)|show(?: me)?) )?(?:the |my )?lacrosse paperwork$",
                    re.I)


class Season:
    def __init__(self, keydates: Any, loops: Any, clock: Any) -> None:
        self.keydates = keydates
        self.loops = loops
        self.clock = clock

    def add(self, kind: str, day: str, time_: str = "", detail: str = "", until: str = "",
            weekdays: list[str] | None = None) -> list[str]:
        """Put one event, or one on each of ``weekdays`` from ``day`` through ``until``, on the key dates."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        today = self.clock.now().date()
        first = date.fromisoformat(day)
        last = date.fromisoformat(until) if until else first
        if first < today or last < first or (last - today).days > MAX_DAYS:
            raise ValueError(f"dates must run from today to at most {MAX_DAYS} days out")
        if time_:
            datetime.strptime(time_, "%H:%M")
        wanted = [str(d).lower()[:3] for d in weekdays or []]
        if any(d not in DAYS for d in wanted):
            raise ValueError("weekdays are mon to sun")
        if until and not wanted:
            raise ValueError("which weekdays?")
        days = [first + timedelta(n) for n in range((last - first).days + 1)]
        days = [d for d in days if not wanted or DAYS[d.weekday()] in wanted]
        if not days:
            raise ValueError("no date in that range falls on those weekdays")
        detail = " ".join(str(detail).split())[:60]
        title = f"Lacrosse {kind}" + (f": {detail}" if detail else "")
        for d in days:
            self.keydates.add(d.isoformat(), title, time_, tag=TAG, routine=True)
        return [d.isoformat() for d in days]

    def cancel(self, day: str, kind: str = "") -> list[str]:
        date.fromisoformat(day)
        return self.keydates.cancel_routine(day, TAG, f"Lacrosse {kind}")

    def schedule(self, kind: str = "") -> list[dict[str, Any]]:
        now = self.clock.now()
        today, at = now.date().isoformat(), now.strftime("%H:%M")
        return [e for e in self.keydates.upcoming(MAX_DAYS, routine=True)
                if e.get("routine") and e.get("tag") == TAG and e["title"].startswith(f"Lacrosse {kind}")
                and not (e["date"] == today and e.get("time") and e["time"] <= at)]  # already started

    def paperwork(self) -> list[dict[str, Any]]:
        return [{"name": loop["what"][len(PREFIX):], "due": loop["due"], "loop_id": loop["id"],
                 "step": "sent" if loop["direction"] == "owed_to_me" else "todo"}
                for loop in self.loops.list("open") if loop["what"].startswith(PREFIX)]

    async def step(self, name: str, step: str, due: str = "") -> dict[str, Any]:
        name = " ".join(str(name).split())[:80]
        if not name or step not in STEPS:
            raise ValueError(f"name the form and a step: {', '.join(STEPS)}")
        if due:
            date.fromisoformat(due)
        old = [p for p in self.paperwork() if p["name"].casefold() == name.casefold()]
        if step == "done" and not old:
            raise ValueError("no open lacrosse paperwork by that name")
        if step != "done":
            # added before the old one closes, so a failed write never loses the form
            await self.loops.add(PREFIX + (old[0]["name"] if old else name), DISTRICT,
                                 "owed_to_me" if step == "sent" else "i_owe",
                                 due or (old[0]["due"] if old and step == "todo" else ""))
        for p in old:
            await self.loops.close(p["loop_id"])
        return {"name": old[0]["name"] if old else name, "step": step}

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = text.strip().rstrip("?.! ")
        if m := _NEXT.match(t):
            kind = m.group("kind").lower()
            ahead = self.schedule(kind)
            return (countdown_text(ahead[0]) + "." if ahead else f"No lacrosse {kind} on the schedule."), "season"
        if _SCHEDULE.match(t):
            ahead = self.schedule()
            if not ahead:
                return "Nothing on the lacrosse schedule yet.", "season"
            more = f" {len(ahead) - 4} more after that." if len(ahead) > 4 else ""
            return "; ".join(countdown_text(e) for e in ahead[:4]) + "." + more, "season"
        if _PAPER.match(t):
            forms = self.paperwork()
            if not forms:
                return "No lacrosse paperwork is open.", "season"
            parts = []
            for p in forms[:6]:
                where = "with the district" if p["step"] == "sent" else "yours to send"
                due = ""
                if p["due"]:
                    d = date.fromisoformat(p["due"])
                    due = f", due {d:%b} {d.day}"
                parts.append(f"{p['name']}, {where}{due}")
            return "; ".join(parts) + ".", "season"
        return None


def register_season_tools(registry: Any, season: Season) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return {"schedule": season.schedule(), "paperwork": season.paperwork()}

    async def change(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "the season is changed only from the user's own words"}
        action, day = str(a.get("action", "")), str(a.get("date") or "")
        try:
            if action == "add":
                return {"added": season.add(str(a.get("kind", "")), day, str(a.get("time") or ""),
                                            str(a.get("detail") or ""), str(a.get("until") or ""), a.get("weekdays"))}
            if action == "cancel":
                return {"cancelled": season.cancel(day, str(a.get("kind") or ""))}
            if action == "paperwork":
                return {"paperwork": await season.step(str(a.get("detail", "")), str(a.get("step", "")),
                                                       str(a.get("due") or ""))}
            return {"error": "action must be add, cancel or paperwork"}
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "lacrosse_season", "the user's lacrosse season: upcoming practices and games (key_dates doesn't list them) and "
        "open district paperwork.", obj_schema(), listing, category="cos"))
    registry.register(Tool(
        "lacrosse_change", "Change the lacrosse season when the user says so. add: kind and date (YYYY-MM-DD), optional "
        "time (HH:MM), detail (opponent or place); a weekly practice also takes until and weekdays. cancel: date, "
        "optional kind. paperwork: detail is the form's name, step todo (the user still has to send it, optional due), "
        "sent (waiting on the district) or done.",
        obj_schema({"action": {"type": "string", "enum": ["add", "cancel", "paperwork"]},
                    "kind": {"type": "string", "enum": list(KINDS)}, "date": {"type": "string"},
                    "time": {"type": "string"}, "detail": {"type": "string", "maxLength": 80},
                    "until": {"type": "string"},
                    "weekdays": {"type": "array", "items": {"type": "string", "enum": list(DAYS)}},
                    "step": {"type": "string", "enum": list(STEPS)}, "due": {"type": "string"}}, ["action"]),
        change, category="cos", skill_callable=False))
