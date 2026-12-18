"""Assignment breakdown: every your college assignment from the Brightspace feed gets a size, a "start by"
day that finishes a day early, and (one tap) its own "make it smaller" steps and a focus block.

What the user can't see in Brightspace is how big each thing is against the days left. Basil sizes each assignment
from its "make it smaller" steps when he has split it (the real total), otherwise from the kind of work in the
title (an essay or project is hours, a discussion post is half an hour). Work is spread over days at no more than
90 minutes a day and planned to end the day before it's due, so the plan says the last comfortable day to start.
The only proactive line is on that start day ("Essay 2 is about 3 h of work: starting today keeps a day spare"),
once, and never for anything he's marked submitted. Nothing is sent to the college.

"Pull up all the webpages" (``coursework_open``) opens the Brightspace page of everything open and due soon, one
browser tab each on the PC, from the links the feed carries. Person only. ``/api/coursework`` carries each ``link``.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
from datetime import date, datetime, timedelta
from typing import Any

DAILY_MIN = 90  # the most coursework planned into one day
_WORK = r"(?:homework|school ?work|course ?work|assignments?)"
# "what homework is due tomorrow", "do I have any assignments this week", "when is my next assignment due"
_DUE_ASK = re.compile(
    rf"^(?:(?:what|which|how much|how many) {_WORK}(?: is| are| do i have)?(?: due)?"
    rf"|what {_WORK} do i have(?: due)?|(?:do i have|is there) (?:any )?{_WORK}(?: due)?)"
    r"(?: (?P<when>today|tonight|tomorrow|this week))?$"
    r"|^(?:what(?:'s| is)|when(?:'s| is)) my (?P<next>next) assignment(?: due)?$", re.I)
SIZES: tuple[tuple[re.Pattern[str], int, str], ...] = (
    (re.compile(r"\b(final project|research paper|term paper|portfolio|capstone)\b", re.I), 300, "big project"),
    (re.compile(r"\b(essay|paper|project|report|presentation|lab report|case study)\b", re.I), 180, "writing"),
    (re.compile(r"\b(final exam|midterm|exam|test)\b", re.I), 120, "exam"),
    (re.compile(r"\b(quiz|check-?in|survey)\b", re.I), 40, "quiz"),
    (re.compile(r"\b(discussion|post|reply|replies|forum|journal|reflection)\b", re.I), 30, "discussion"),
    (re.compile(r"\b(reading|read|chapter|module|lecture|video)\b", re.I), 60, "reading"),
)
DEFAULT_MIN = 60
MAX_PAGES = 12  # the most tabs one "pull up my coursework" opens


def size_of(title: str) -> tuple[int, str]:
    for rx, minutes, kind in SIZES:
        if rx.search(title or ""):
            return minutes, kind
    return DEFAULT_MIN, "assignment"


def _hours(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h = minutes / 60
    return f"{h:.0f} h" if abs(h - round(h)) < 0.13 else f"{h:.1f} h"


class Coursework:
    def __init__(self, db: Any, clock: Any, courses: Any, smaller: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.courses = courses
        self.smaller = smaller
        self.quiet_fn: Any = None  # set by the app: True while the user has school talk muted everywhere
        self.pc: Any = None  # set by the app: the PC gate and its log, for opening pages
        self.opener: Any = None  # tests swap this in; None = os.startfile (the default browser)
        self.pause_s = 0.25

    @property
    def enabled(self) -> bool:
        return bool(self.courses is not None and getattr(self.courses, "enabled", False))

    @property
    def quiet(self) -> bool:
        """The user asked for a break from it ("no homework talk until Sunday"): the planning views, the scorecard,
        the Today card and the heads-up leave coursework out. Asking about it still gets an answer."""
        try:
            return bool(self.quiet_fn is not None and self.quiet_fn())
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def key(uid: str) -> str:
        return f"course:{uid}"

    def _done(self) -> dict[str, str]:
        try:
            return json.loads(self.db.get_setting("coursework.done", "{}") or "{}")
        except json.JSONDecodeError:
            return {}

    def mark(self, uid: str, done: bool = True) -> None:
        marks = self._done()
        if done:
            marks[uid] = self.clock.now().date().isoformat()
        else:
            marks.pop(uid, None)
        # keep the file small: forget marks older than 120 days
        cut = (self.clock.now().date() - timedelta(days=120)).isoformat()
        self.db.set_setting("coursework.done", json.dumps({k: v for k, v in marks.items() if v >= cut}))

    def size(self, item: dict[str, Any]) -> dict[str, Any]:
        split = self.smaller.cached(item["title"], self.key(item["uid"])) if self.smaller is not None else None
        if split and split.get("steps"):
            return {"minutes": int(split.get("total_min") or 0) or DEFAULT_MIN, "basis": "steps",
                    "steps": split["steps"]}
        minutes, kind = size_of(item["title"])
        return {"minutes": minutes, "basis": kind, "steps": []}

    def place(self, item: dict[str, Any], today: date) -> dict[str, Any]:
        """Start-by day: spread the work at DAILY_MIN a day, finishing the day before it's due."""
        sz = self.size(item)
        due = datetime.fromisoformat(item["due"])
        days_needed = max(1, math.ceil(sz["minutes"] / DAILY_MIN))
        finish = due.date() - timedelta(days=1)
        start_by = finish - timedelta(days=days_needed - 1)
        days_left = (due.date() - today).days
        if start_by > today:
            status, tone = "on track", ""
        elif start_by == today:
            status, tone = "start today", "warn"
        elif days_left >= 0 and math.ceil(sz["minutes"] / max(1, days_left + 1)) <= DAILY_MIN * 2:
            status, tone = "tight", "warn"
        else:
            status, tone = "crunch", "bad"
        per_day = math.ceil(sz["minutes"] / max(1, min(days_needed, max(1, days_left)))) if days_left > 0 else sz["minutes"]
        block = max(15, min(DAILY_MIN, per_day))
        return {**item, **sz, "size_text": _hours(sz["minutes"]), "start_by": start_by.isoformat(),
                "days_needed": days_needed, "status": status, "tone": tone, "block_min": int(block),
                "key": self.key(item["uid"])}

    async def plan(self, days: int = 21) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False, "items": [], "line": "", "load": []}
        today = self.clock.now().date()
        done = self._done()
        upcoming = await self.courses.upcoming(days)
        items = []
        for i in upcoming:
            placed = self.place(i, today)
            placed["done"] = i["uid"] in done
            items.append(placed)
        open_ = [i for i in items if not i["done"]]
        # minutes per day over the next 7 days, if everything open is worked as planned
        load: dict[str, int] = {}
        for i in open_:
            start = max(today, date.fromisoformat(i["start_by"]))
            end = max(start, datetime.fromisoformat(i["due"]).date() - timedelta(days=1))
            span = (end - start).days + 1
            for n in range(span):
                d = (start + timedelta(days=n)).isoformat()
                load[d] = load.get(d, 0) + math.ceil(i["minutes"] / span)
        week = [{"day": (today + timedelta(days=n)).isoformat(), "minutes": load.get((today + timedelta(days=n)).isoformat(), 0)}
                for n in range(7)]
        line = ""
        urgent = [i for i in open_ if i["status"] != "on track"]
        if urgent:
            u = urgent[0]
            lead = f"{u['course']} " if u.get("course") else ""
            line = f"{lead}{u['title']}: about {u['size_text']} of work, {u['status']}"
        elif open_:
            n = open_[0]
            start = date.fromisoformat(n["start_by"])
            line = f"Next to start: {n['title']} ({n['size_text']}) by {start.strftime('%a')} {start.day}"
        return {"enabled": True, "items": items, "line": line, "load": week,
                "total_open_min": sum(i["minutes"] for i in open_)}

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        """Due dates read straight from the feed, no model call; marked-submitted work is left out."""
        m = _DUE_ASK.match(text) if person and self.enabled else None
        if not m:
            return None
        done = self._done()
        items = [i for i in await self.courses.upcoming(60 if m.group("next") else 7) if i["uid"] not in done]
        if self.courses.error:
            return None  # an unreachable feed must not read as "nothing due"; the model can say so
        if m.group("next"):
            return (f"{items[0]['text']}." if items else "Nothing due in the next 60 days."), "coursework_next"
        when = (m.group("when") or "this week").lower()
        said = "in the next 7 days" if when == "this week" else "today" if when == "tonight" else when
        if when != "this week":
            days = 1 if when == "tomorrow" else 0
            items = [i for i in items if i["days_left"] == days]
        if not items:
            return f"No coursework due {said}.", "coursework_due"
        more = f"; and {len(items) - 3} more" if len(items) > 3 else ""
        return f"{len(items)} due {said}: " + "; ".join(i["text"] for i in items[:3]) + more + ".", "coursework_due"

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        """One line on the day an assignment should start; nothing on other days, nothing once submitted."""
        if not self.enabled:
            return []
        out = []
        for i in (await self.plan(14))["items"]:
            if i["done"] or i["start_by"] != now.date().isoformat() or i["days_left"] <= 1:
                continue  # due today/tomorrow is already covered by the due-date line
            spare = "keeps a day spare" if i["days_needed"] == 1 else f"spreads it over {i['days_needed']} days"
            text = f"{i['course'] + ': ' if i.get('course') else ''}{i['title']} is about {i['size_text']} of work; starting today {spare}"
            out.append({"key": f"coursestart:{i['uid']}:{now.date()}", "kind": "course", "icon": "tasks", "tone": "",
                        "text": text, "rank": 5, "urgent": False, "say": text + "."})
        return out[:2]

    async def pages(self, days: int = 7, course: str = "", limit: int = MAX_PAGES) -> dict[str, Any]:
        """What "pull up my coursework" opens: each open item due in the window, soonest first, with its page."""
        want = re.sub(r"[^a-z0-9]", "", (course or "").lower())
        items = [i for i in (await self.plan(max(1, min(int(days), 30))))["items"] if not i["done"]]
        if want:
            items = [i for i in items if want in re.sub(r"[^a-z0-9]", "", f"{i.get('course', '')}{i['title']}".lower())]
        items.sort(key=lambda i: datetime.fromisoformat(i["due"]))
        linked, seen = [], set()
        for i in items:
            link = i.get("link") or ""
            if link and link not in seen:
                seen.add(link)
                linked.append(i)
        return {"pages": linked[:limit], "more": max(0, len(linked) - limit),
                "no_link": [i for i in items if not i.get("link")]}

    async def open_pages(self, source: str, days: int = 7, course: str = "") -> dict[str, Any]:
        """Open each page in the PC's browser. A person's own request only, through the PC gate; the addresses come
        from the feed and were checked against its host when it was read (coursecal.safe_link)."""
        if not self.enabled:
            from ..integrations.coursecal import NOT_CONNECTED

            return {"available": False, "note": NOT_CONNECTED}
        refused = self.pc.gate(source) if self.pc is not None else "Computer control isn't set up."
        if refused:
            return {"status": "refused", "reason": refused}
        days = max(1, min(int(days or 7), 30))
        found = await self.pages(days, course)
        opener = self.opener or os.startfile  # type: ignore[attr-defined]  # Windows: the default browser
        opened: list[str] = []
        for n, i in enumerate(found["pages"]):
            if n and self.pause_s:
                await asyncio.sleep(self.pause_s)  # keeps the tabs in due order
            opener(i["link"])
            opened.append(i["text"])
        no_link = [i["text"] for i in found["no_link"]]
        home = getattr(self.courses, "home", "")
        home_opened = bool(no_link and home)
        if home_opened:  # the feed gave these no page of their own: Brightspace's home, once
            opener(home)
        if not opened and not no_link:
            nxt = next((i["text"] for i in (await self.plan(60))["items"] if not i["done"]), "")
            return {"status": "nothing due", "days": days, "next": nxt,
                    "note": f"Nothing open is due in the next {days} days, so nothing was opened."
                            + (" 'next' is the next thing due." if nxt else "")}
        self.pc.record("open", f"{len(opened)} coursework page{'s' if len(opened) != 1 else ''}"
                       + (" + Brightspace home" if home_opened else ""), source, "done")
        note = "Opened in the browser on the user's PC, soonest due first. Say how many and name them briefly."
        if no_link:
            note += (" The calendar had no page for the ones in 'no_link'"
                     + (", so Brightspace's home page is open for those." if home_opened else "."))
        if found["more"]:
            note += f" {found['more']} more were left closed to keep it to {MAX_PAGES} tabs."
        return {"status": "done", "count": len(opened), "opened": opened, "no_link": no_link,
                "home_opened": home_opened, "more": found["more"], "days": days, "note": note}


def register_coursework_open(registry: Any, cw: Coursework) -> None:
    """Registered once the PC gate exists (app.py): 'pull up all my coursework pages'."""
    from ..skills.registry import Tool, obj_schema

    async def open_(a: dict[str, Any], c: Any) -> Any:
        return await cw.open_pages(c.source, int(a.get("days") or 7), str(a.get("course") or ""))

    registry.register(Tool(
        "coursework_open", "Open the Brightspace page of every assignment, quiz and discussion the user has due soon "
        "(not the ones he's marked submitted), each in its own browser tab on his PC, straight from his course "
        "calendar. Use for 'pull up all the webpages', 'pull up my coursework', 'open my assignments', 'open "
        "everything due this week'. days = how far ahead (default 7); course narrows it ('ENGL', 'psych quiz'). "
        "Only when the user asks you to, in his own words.",
        obj_schema({"days": {"type": "integer", "minimum": 1, "maximum": 30}, "course": {"type": "string"}}, []),
        open_, category="pc", skill_callable=False, timeout_s=30))


def register_coursework_tools(registry: Any, cw: Coursework) -> None:
    from ..skills.registry import Tool, obj_schema

    async def plan(a: dict[str, Any], c: Any) -> Any:
        if not cw.enabled:
            from ..integrations.coursecal import NOT_CONNECTED

            return {"available": False, "note": NOT_CONNECTED}
        out = await cw.plan(int(a.get("days") or 21))
        out["items"] = [{k: i[k] for k in ("uid", "course", "title", "due", "size_text", "basis", "start_by",
                                          "status", "block_min", "done")} | {"has_page": bool(i.get("link"))}
                        for i in out["items"]]
        return {**out, "note": "Sizes are estimates (from his 'make it smaller' steps when basis='steps', else from "
                               "the kind of work). Say what to start and when; no generic study advice."}

    async def mark(a: dict[str, Any], c: Any) -> Any:
        uid = str(a.get("uid") or "")
        if not uid:
            return {"error": "which assignment? give its uid from coursework_plan"}
        cw.mark(uid, bool(a.get("done", True)))
        return {"ok": True}

    registry.register(Tool(
        "coursework_plan", "the user's your college assignments with a size estimate, the last comfortable day to "
        "start (finishing a day early at <=90 min/day), status (on track / start today / tight / crunch) and the "
        "next 7 days' coursework load. Use for 'when should I start the essay?', 'how much schoolwork this week?'.",
        obj_schema({"days": {"type": "integer", "minimum": 1, "maximum": 60}}, []), plan, category="info",
        timeout_s=30))
    registry.register(Tool(
        "coursework_mark", "Mark one of the user's assignments submitted (done=true) or not, when he says so, so Basil "
        "stops planning it.", obj_schema({"uid": {"type": "string"}, "done": {"type": "boolean"}}, ["uid"]), mark,
        category="info"))
