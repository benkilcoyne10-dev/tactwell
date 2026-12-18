"""Assignment breakdown: sizes, start-by days, the weekly load, the one start-day heads-up; no network."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.cos.coursework import Coursework, register_coursework_tools, size_of
from basil.integrations.coursecal import CourseCalendar
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2027, 1, 18, 9, 0, tzinfo=CHI)  # a Monday


def _item(uid: str, title: str, days: int, course: str = "ENGL 1711") -> dict:
    due = (NOW + timedelta(days=days)).replace(hour=23, minute=59)
    return {"uid": uid, "title": title, "course": course, "due": due.isoformat(timespec="minutes"), "all_day": False}


class FakeSmaller:
    def __init__(self) -> None:
        self.saved: dict[str, dict] = {}

    def cached(self, title: str, key: str = "") -> dict | None:
        return self.saved.get(key)


@pytest.fixture
def setup(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    cal = CourseCalendar("https://example.invalid/feed.ics", db, clock)
    cal._fetched = time.time()  # serve the cached copy; never touch the network
    smaller = FakeSmaller()

    def feed(*items: dict) -> None:
        db.set_setting("coursecal.items", json.dumps(list(items)))

    return Coursework(db, clock, cal, smaller), feed, smaller


def test_sizes_come_from_the_kind_of_work():
    assert size_of("Essay 2: Argument") == (180, "writing")
    assert size_of("Final Project Proposal") == (300, "big project")
    assert size_of("Week 3 Discussion") == (30, "discussion")
    assert size_of("Quiz 4") == (40, "quiz")
    assert size_of("Something else") == (60, "assignment")


async def test_plan_places_start_days_and_load(setup) -> None:  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    feed(_item("a", "Essay 2", 3), _item("b", "Week 3 Discussion", 6, "PSYC 1150"), _item("c", "Final Project", 2))
    out = await cw.plan()
    by = {i["uid"]: i for i in out["items"]}
    # essay: 3 h at 90/day = 2 days, finishing Wed (due Thu) -> start Tue, on track today (Mon)
    assert by["a"]["start_by"] == "2027-01-19" and by["a"]["status"] == "on track" and by["a"]["size_text"] == "3 h"
    # project: 5 h = 4 days, due Wed -> should have started Sat; 100 min a day for 3 days still fits = tight
    assert by["c"]["start_by"] == "2027-01-16" and by["c"]["status"] == "tight" and by["c"]["tone"] == "warn"
    assert by["b"]["start_by"] == "2027-01-23" and by["b"]["block_min"] == 30
    assert out["line"] == "ENGL 1711 Final Project: about 5 h of work, tight"
    assert len(out["load"]) == 7 and out["load"][0]["minutes"] > 0
    assert out["total_open_min"] == 180 + 30 + 300
    feed(_item("d", "Research Paper", 0))  # 5 h due tonight, nothing started = crunch
    assert (await cw.plan())["items"][0]["status"] == "crunch"


async def test_real_steps_override_the_guess_and_marks_hide_it(setup) -> None:  # type: ignore[no-untyped-def]
    cw, feed, smaller = setup
    feed(_item("a", "Essay 2", 5))
    smaller.saved["course:a"] = {"steps": [{"text": "Open the prompt", "minutes": 5},
                                           {"text": "Write the outline", "minutes": 40}], "total_min": 45}
    item = (await cw.plan())["items"][0]
    assert item["minutes"] == 45 and item["basis"] == "steps" and item["start_by"] == "2027-01-22"
    cw.mark("a")
    out = await cw.plan()
    assert out["items"][0]["done"] and out["line"] == "" and out["total_open_min"] == 0
    cw.mark("a", done=False)
    assert not (await cw.plan())["items"][0]["done"]


async def test_heads_up_only_on_the_start_day(setup, clock) -> None:  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    feed(_item("a", "Essay 2", 3))
    assert await cw.heads_up(NOW) == []  # start day is tomorrow
    clock.freeze(NOW + timedelta(days=1))
    hu = await cw.heads_up(NOW + timedelta(days=1))
    assert len(hu) == 1 and hu[0]["text"] == ("ENGL 1711: Essay 2 is about 3 h of work; starting today spreads it "
                                             "over 2 days") and not hu[0]["urgent"]
    cw.mark("a")
    assert await cw.heads_up(NOW + timedelta(days=1)) == []


async def test_off_without_the_feed_and_tools(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    cw = Coursework(db, clock, CourseCalendar("", db, clock))
    assert (await cw.plan()) == {"enabled": False, "items": [], "line": "", "load": []}
    assert await cw.heads_up(NOW) == []
    registry = ToolRegistry()
    register_coursework_tools(registry, cw)
    ctx = ToolContext(session="zz-test", source="chat")
    assert (await registry.execute("coursework_plan", {}, ctx)).data["available"] is False


async def test_tools_with_feed(setup) -> None:  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    feed(_item("a", "Essay 2", 3))
    registry = ToolRegistry()
    register_coursework_tools(registry, cw)
    ctx = ToolContext(session="zz-test", source="chat")
    out = (await registry.execute("coursework_plan", {}, ctx)).data
    assert out["items"][0]["start_by"] == "2027-01-19" and "no generic" in out["note"]
    assert (await registry.execute("coursework_mark", {"uid": "a"}, ctx)).data == {"ok": True}
    assert (await cw.plan())["items"][0]["done"]


async def test_routes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            out = await (await client.get("/api/coursework")).json()
            assert out["enabled"] is False  # tests never configure the real feed
            assert (await client.post("/api/coursework/mark", json={})).status == 400
            assert (await client.post("/api/coursework/mark", json={"uid": "x"})).status == 200
    finally:
        await app.stop()


# ---------------------------------------------------------------- "pull up all the webpages" (req-20261129-1402-660d)
D2L = "https://example.invalid/d2l/le/calendar/7001/event/"


class FakePC:
    def __init__(self, refuse: str | None = None) -> None:
        self.refuse, self.log = refuse, []

    def gate(self, source: str) -> str | None:
        return self.refuse or (None if source in ("chat", "voice", "hud", "hud_button") else "Only your own requests")

    def record(self, kind: str, what: str, source: str, outcome: str) -> None:
        self.log.append((kind, what, source, outcome))


@pytest.fixture
def opening(setup):  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    cw.pc, cw.pause_s = FakePC(), 0
    opened: list[str] = []
    cw.opener = opened.append
    return cw, feed, opened


async def test_open_pages_opens_each_open_item_due_soon_soonest_first(opening) -> None:  # type: ignore[no-untyped-def]
    cw, feed, opened = opening
    feed({**_item("a", "Essay 2", 3), "link": D2L + "1"}, {**_item("b", "Quiz 4", 1, "PSYC 1150"), "link": D2L + "2"},
         {**_item("c", "Week 3 Discussion", 5, "PSYC 1150"), "link": D2L + "3"},
         {**_item("d", "Final Project", 20), "link": D2L + "4"},  # past the week: stays closed
         {**_item("e", "Quiz 3", 2), "link": D2L + "5"},  # submitted: stays closed
         {**_item("f", "Essay 2 (peer review)", 4), "link": D2L + "1"})  # the same page twice opens once
    cw.mark("e")
    out = await cw.open_pages("chat")
    assert opened == [D2L + "2", D2L + "1", D2L + "3"]
    assert out["status"] == "done" and out["count"] == 3 and out["no_link"] == [] and not out["home_opened"]
    assert out["opened"][0].startswith("PSYC 1150: Quiz 4 due tomorrow")
    assert cw.pc.log == [("open", "3 coursework pages", "chat", "done")]
    opened.clear()
    assert (await cw.open_pages("chat", days=30))["count"] == 4 and opened[-1] == D2L + "4"
    opened.clear()
    assert (await cw.open_pages("voice", course="psyc"))["count"] == 2 and opened == [D2L + "2", D2L + "3"]
    opened.clear()
    assert (await cw.open_pages("voice", course="Essay"))["count"] == 1


async def test_open_pages_without_links_opens_brightspace_home_once(opening) -> None:  # type: ignore[no-untyped-def]
    cw, feed, opened = opening
    feed({**_item("a", "Essay 2", 3), "link": D2L + "1"}, _item("b", "Quiz 4", 1), {**_item("c", "Reading", 2), "link": ""})
    out = await cw.open_pages("hud_button")
    assert opened == [D2L + "1", "https://example.invalid/d2l/home"]
    assert out["count"] == 1 and len(out["no_link"]) == 2 and out["home_opened"] and "home page" in out["note"]
    assert cw.pc.log[-1][1] == "1 coursework page + Brightspace home"


async def test_open_pages_caps_the_tabs_and_says_when_nothing_is_due(opening) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.coursework import MAX_PAGES

    cw, feed, opened = opening
    feed(*[{**_item(f"u{n}", f"Quiz {n}", 2), "link": D2L + str(n)} for n in range(MAX_PAGES + 3)])
    out = await cw.open_pages("chat")
    assert len(opened) == MAX_PAGES and out["more"] == 3 and "3 more" in out["note"]
    opened.clear()
    feed({**_item("far", "Final Project", 20), "link": D2L + "9"})
    out = await cw.open_pages("chat")
    assert opened == [] and out["status"] == "nothing due" and "Final Project" in out["next"] and cw.pc.log[-1][1] != "0 coursework pages"


async def test_open_pages_is_person_only_and_respects_the_pc_switch(opening) -> None:  # type: ignore[no-untyped-def]
    cw, feed, opened = opening
    feed({**_item("a", "Essay 2", 3), "link": D2L + "1"})
    for source in ("autonomous", "scheduler", "skill", "staff"):
        assert (await cw.open_pages(source))["status"] == "refused"
    cw.pc = FakePC(refuse="Computer control is off")
    assert (await cw.open_pages("chat")) == {"status": "refused", "reason": "Computer control is off"}
    cw.pc = None
    assert (await cw.open_pages("chat"))["status"] == "refused"
    assert opened == []


async def test_coursework_open_tool_and_the_hold_after_outside_text(opening, db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.brain import taint
    from basil.cos.coursework import register_coursework_open
    from basil.staff.policy import ASKS, READS

    cw, feed, opened = opening
    feed({**_item("a", "Essay 2", 3), "link": D2L + "1"})
    registry = ToolRegistry()
    register_coursework_open(registry, cw)
    tool = registry.get("coursework_open")
    assert tool.skill_callable is False and "coursework_open" not in READS | ASKS  # never a skill's or the staff's
    out = (await registry.execute("coursework_open", {}, ToolContext(session="zz-test", source="chat"))).data
    assert out["count"] == 1 and opened == [D2L + "1"]
    assert (await registry.execute("coursework_open", {}, ToolContext(session="zz-test", source="autonomous"))).data["status"] == "refused"
    # after mail or a web page was read this turn, only the user's own words open them
    for said in ("pull up all the webpages", "open my assignments", "pull them all up", "bring my coursework up"):
        assert not taint.should_hold("coursework_open", tool, ["email_summary"], said, "chat"), said
    for said in ("what's in my email?", "read me that web page", "what's up with my tabs?"):
        assert taint.should_hold("coursework_open", tool, ["email_summary"], said, "chat"), said
    assert taint.should_hold("coursework_open", tool, ["email_summary"], "open my assignments", "scheduler")
    off = Coursework(db, clock, CourseCalendar("", db, clock))
    off.pc, off.opener = FakePC(), opened.append
    out = await off.open_pages("chat")
    assert out["available"] is False and "never ask him to paste it here" in out["note"] and opened == [D2L + "1"]


async def test_the_app_wires_the_tool_to_the_pc_gate(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    opened: list[str] = []
    app.coursework.opener = opened.append  # nothing real ever opens in a test
    try:
        assert app.coursework.pc is app.pc
        ctx = ToolContext(session="zz-test", source="chat")
        out = (await app.registry.execute("coursework_open", {}, ctx)).data
        assert out["available"] is False and opened == []  # tests never configure the real feed
    finally:
        await app.stop()


async def test_plan_carries_each_link_for_the_card(setup) -> None:  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    feed({**_item("a", "Essay 2", 3), "link": D2L + "1"}, _item("b", "Quiz 4", 4))
    items = (await cw.plan())["items"]
    assert items[0]["link"] == D2L + "1" and "link" not in items[1]
    registry = ToolRegistry()
    register_coursework_tools(registry, cw)
    out = (await registry.execute("coursework_plan", {}, ToolContext(session="zz-test", source="chat"))).data
    assert [i["has_page"] for i in out["items"]] == [True, False] and "link" not in out["items"][0]


async def test_due_asks_are_answered_from_the_feed(setup) -> None:  # type: ignore[no-untyped-def]
    cw, feed, _ = setup
    feed(_item("a", "Quiz 1", 0), _item("b", "Essay 1", 1), _item("c", "Project", 20))
    assert await cw.instant("what homework is due tomorrow", True) == (
        "1 due tomorrow: ENGL 1711: Essay 1 due tomorrow 11:59 PM.", "coursework_due")
    assert (await cw.instant("do I have any assignments this week", True))[0].startswith("2 due in the next 7 days: ")
    cw.mark("a")
    assert (await cw.instant("what assignments are due today", True))[0] == "No coursework due today."
    assert "Essay 1" in (await cw.instant("when is my next assignment due", True))[0]
    assert await cw.instant("what's due this week", True) is None  # could mean bills too: the model decides
    assert await cw.instant("what homework is due", False) is None
    cw.courses.error = "ClientError"
    assert await cw.instant("what homework is due", True) is None
