"""Content calendar for the user's coaching business: two post slots a week (Tuesday and Friday), each filled from something
the user is really doing: their latest logged lifts, a gym or coaching project file, a drill from their library, and the
veteran angle that only they can tell. Plain code, no model call, worked out fresh on each ask. Nothing is posted,
scheduled or sent, and Basil never brings it up unasked. A slot with nothing real to write from says so.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

DAYS = (1, 4)  # Tuesday, Friday
FRESH = 7  # days a logged session still counts as news
_ABOUT_COACHING = re.compile(r"\b(gym|coach\w*|lift\w*|train\w*|lacrosse|strength)\b", re.I)
_ASK = re.compile(r"^(?:hey |ok |okay )?(?:basil[, ]+)?(?:what (?:should|can|do) i post(?: about)?(?: this week| next)?|"
                  r"(?:what(?:'s| is) (?:on )?|show (?:me )?)?(?:my |the )?content calendar)[?.!]*$", re.I)


def _slot_dates(today: date, count: int) -> list[date]:
    days = (today + timedelta(days=i) for i in range(count * 7))
    return [d for d in days if d.weekday() in DAYS][:count]


def _nice(d: date) -> str:
    return f"{d.strftime('%A %b')} {d.day}"


class ContentCalendar:
    def __init__(self, clock: Any, posts: Any, projects: Any, drills: Any) -> None:
        self.clock, self.posts, self.projects, self.drills = clock, posts, projects, drills

    def topics(self, today: date) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        facts = self.posts.facts()
        if facts["lifts"] and (today - date.fromisoformat(facts["day"])).days <= FRESH:
            best = next((x for x in facts["lifts"] if x["pr"]), None)
            weekday = date.fromisoformat(facts["day"]).strftime("%A")
            idea = (f"your new best on {best['exercise']}, {best['top']}" if best
                    else f"{weekday}'s session, {len(facts['lifts'])} lift{'s' if len(facts['lifts']) != 1 else ''}")
            out.append({"from": "lifts", "idea": idea, "how": 'Say "draft a post from my session".'})
        for p in self.projects.list():
            if _ABOUT_COACHING.search(f"{p['title']} {p['mission']}"):
                out.append({"from": "project", "idea": f"behind the scenes on {p['title']}",
                            "how": "A photo and where it stands."})
        drills = self.drills.all() if self.drills is not None else []  # no drill library in the public build
        if drills:
            d = drills[today.isocalendar()[1] % len(drills)]  # a different one each week
            out.append({"from": "drill", "idea": f"a drill: {d['name']}, for {', '.join(d['skills'])}",
                        "how": "A short clip of it."})
        out.append({"from": "you", "idea": "the veteran angle: one thing the service taught you about training",
                    "how": "Only you can write this one."})
        return out

    def plan(self, weeks: int = 2) -> list[dict[str, str]]:
        today = self.clock.now().date()
        topics = self.topics(today)
        empty = {"from": "open", "idea": "open: nothing new logged to write from yet", "how": ""}
        return [{"date": d.isoformat(), "day": _nice(d), **(topics[i] if i < len(topics) else empty)}
                for i, d in enumerate(_slot_dates(today, weeks * len(DAYS)))]

    def spoken(self) -> str:
        first, second = self.plan(1)
        return f"{first['day']}: {first['idea']}. {second['day']}: {second['idea']}. Nothing's posted."

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        return (self.spoken(), "content_calendar") if person and _ASK.match(text.strip()) else None


def register_content_calendar_tools(registry: Any, calendar: ContentCalendar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        return {"slots": calendar.plan(), "spoken": calendar.spoken(),
                "note": "Ideas from the user's own data. Draft only when they ask; never post, send or schedule."}

    registry.register(Tool(
        "content_calendar",
        "Coaching content calendar: the next two weeks of post ideas (Tuesdays and Fridays) from the user's "
        "latest lifts, gym or coaching project files and drill library. Use for 'what should I post', 'plan my "
        "content'. Write drafts only; never posts.",
        obj_schema({}), handle, category="cos"))
