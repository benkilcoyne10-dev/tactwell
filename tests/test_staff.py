"""Basil's staff: the tiers, the roster, the work loop, Basil's own approvals, the budget, the daily spice."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from basil.staff import ASKS, READS, STARTERS, Staff, headline, register_staff_tools, tier
from basil.staff.roster import MAX_ACTIVE
from tests.conftest import FakeAnthropic

CHI = ZoneInfo("America/Chicago")
USAGE = {"input_tokens": 1000, "output_tokens": 100}


def text(t: str, stop: str = "end_turn") -> dict[str, Any]:
    return {"content": [{"type": "text", "text": t}], "stop_reason": stop, "usage": USAGE, "model": "claude-opus-5-5"}


def use(name: str, args: dict[str, Any], tid: str = "t1", say: str = "") -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": say}] if say else []
    content.append({"type": "tool_use", "id": tid, "name": name, "input": args})
    return {"content": content, "stop_reason": "tool_use", "usage": USAGE, "model": "claude-opus-5-5"}


class FakeClaude:
    """messages.create, scripted: worker replies in order; Basil's verdict calls answered from `verdicts`."""

    def __init__(self, replies: list[Any] | None = None, verdicts: list[Any] | None = None) -> None:
        self.replies = list(replies or [])
        self.verdicts = list(verdicts or [])
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        if (kw.get("tool_choice") or {}).get("type") in ("tool", "any"):
            # what the real API says on Opus 5.5 (and Sonnet 5.5, Fable and Mythos 5.1+)
            raise RuntimeError('400 invalid_request_error: tool_choice: type "tool" and "any" are not supported for '
                               "this model.")
        if any(t.get("name") == "verdict" for t in kw.get("tools") or []):
            v = self.verdicts.pop(0) if self.verdicts else {"approve": False, "reason": "unscripted"}
            if isinstance(v, Exception):
                raise v
            if v is None:  # thought about it and answered in words: "auto" can't promise the call
                return {"content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                    {"type": "text", "text": "I'd approve that."}],
                        "stop_reason": "end_turn", "usage": USAGE, "model": "claude-opus-5-5"}
            return {"content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                {"type": "tool_use", "id": "v", "name": "verdict", "input": v}],
                    "stop_reason": "tool_use", "usage": USAGE, "model": "claude-opus-5-5"}
        reply = self.replies.pop(0) if self.replies else text("Done.")
        if isinstance(reply, Exception):
            raise reply
        return reply


class Ledger:
    def __init__(self) -> None:
        self.purposes: list[str] = []

    def record(self, model: str, usage: Any, purpose: str = "chat") -> float:
        self.purposes.append(purpose)
        return 0.01


@pytest.fixture
def registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.calls: list[tuple[str, dict[str, Any], ToolContext]] = []  # type: ignore[attr-defined]

    def make(name: str, result: Any, category: str = "general", origin: str = "builtin") -> None:
        async def handler(a: dict[str, Any], c: ToolContext) -> Any:
            reg.calls.append((name, a, c))  # type: ignore[attr-defined]
            return result
        reg.register(Tool(name, f"{name} tool", obj_schema({"title": {"type": "string"}, "when": {"type": "string"},
                                                             "door": {"type": "string"}}), handler,
                          category=category, origin=origin))

    make("calendar_events", {"events": [{"title": "Flight DEN", "start": "17:33"}]}, "google")
    make("local_weather", {"now": "31F, light snow"}, "info")
    make("add_task", {"id": 7, "title": "Call the clerk"}, "tasks")
    make("set_reminder", {"id": 3}, "reminders")
    make("set_lock", {"pending": 1}, "house")
    make("send_email", {"sent": True}, "google")
    make("ha_light", {"ok": True}, "house", origin="mcp")
    make("plate_math", {"say": "45 + 45"}, "skill", origin="skill")
    return reg


@pytest.fixture
def make_staff(db, clock, bus, registry, settings):  # type: ignore[no-untyped-def]
    def build(client: FakeClaude, over_budget: bool = False, ledger: Any = None, notify: Any = None,
              month_over: bool = False) -> Staff:
        return Staff(db, clock, bus, registry, settings, client=lambda: client, ledger=ledger,
                     over_budget=lambda: over_budget, notify=notify, month_over=lambda: month_over)
    return build


def last_result(client: FakeClaude) -> dict[str, Any]:
    """The last tool_result the worker was sent (the recorded message list keeps growing after a call)."""
    sent = [m for m in client.calls[-1]["messages"] if m["role"] == "user" and isinstance(m["content"], list)]
    return sent[-1]["content"][0]


def hire_scout(staff: Staff, **extra: Any) -> None:
    staff.roster.hire({"name": "scout", "title": "Research analyst", "tools": ["calendar_events", "add_task",
                       "local_weather", "web_search"], "brief": "Find things out for the user and report back clearly.",
                       **extra}, now=1.0)


# ------------------------------------------------------------------ policy
def test_tiers_keep_the_hard_lines(registry) -> None:  # type: ignore[no-untyped-def]
    assert tier("calendar_events", registry) == "read"
    assert tier("web_search", registry) == "read"
    assert tier("plate_math", registry) == "read"  # an approved skill
    assert tier("add_task", registry) == "ask"
    for name in ("set_lock", "send_email", "ha_light", "nope"):
        assert tier(name, registry) is None
    never = {"set_lock", "set_garage", "confirm_action", "send_email", "pc_run", "pc_open", "pc_keys", "remember",
             "forget", "save_rule", "create_new_skill", "hire_employee", "assign_task", "log_set", "inbox_decide",
             "archive_email", "create_calendar_event", "run_protocol", "set_house_mode", "speak"}
    assert not never & (READS | ASKS)


# ------------------------------------------------------------------ roster
def test_hiring_rules(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    hire_scout(staff)
    emp = staff.roster.get("SCOUT")
    assert emp.name == "Scout" and emp.tools == ["calendar_events", "add_task", "local_weather", "web_search"]
    assert staff.roster.get("the research analyst").name == "Scout"
    bad = [({"name": "Scout"}, "already works here"), ({"name": "Basil"}, "one word"),
           ({"name": "two words"}, "one word"), ({"tools": ["set_lock"]}, "out of reach"),
           ({"tools": []}, "at least one tool"), ({"brief": "short"}, "20 to 3000"),
           ({"effort": "max"}, "low, medium or high"),
           ({"standing": {"task": "check in", "at": "25:00"}}, "a time like 07:30")]
    for change, message in bad:
        spec = {"name": "Thistle", "title": "Helper", "tools": ["local_weather"],
                "brief": "Help Basil with whatever he needs.", **change}
        with pytest.raises(ValueError, match=message):
            staff.roster.hire(spec)
    for i in range(MAX_ACTIVE - 1):
        staff.roster.hire({"name": "Herb" + "abcdefghijklmn"[i], "title": "Helper", "tools": ["local_weather"],
                           "brief": "Help Basil with whatever he needs."})
    with pytest.raises(ValueError, match="full"):
        staff.roster.hire({"name": "Extra", "title": "Helper", "tools": ["local_weather"],
                           "brief": "Help Basil with whatever he needs."})


def test_let_go_and_rehire(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    hire_scout(staff)
    staff.roster.let_go("scout")
    assert staff.roster.get("scout") is None and staff.roster.get("scout", include_gone=True) is not None
    hire_scout(staff, title="Researcher")
    assert staff.roster.get("scout").title == "Researcher"
    with pytest.raises(KeyError):
        staff.roster.let_go("nobody")


def test_the_starter_team_is_hired_once(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    assert staff.roster.hire_starters(now=1.0) == [s["name"] for s in STARTERS]
    names = [e.name for e in staff.roster.list()]
    assert names == ["Sage", "Thyme", "Rosemary", "Ginger", "Saffron", "Cayenne"]
    cayenne = staff.roster.get("cayenne")
    assert cayenne.title == "Chief of Mischief" and cayenne.standing["kind"] == "spice"
    assert "troublemaker" in cayenne.voice
    assert "plate_math" in staff.roster.get("ginger").tools  # starter skills stay on the toolbelt
    assert "set_lock" not in sum((e.tools for e in staff.roster.list()), [])
    staff.roster.let_go("cayenne")
    assert staff.roster.hire_starters() == []
    assert staff.roster.get("cayenne") is None


# ------------------------------------------------------------------ work
async def test_a_job_reads_with_its_tools_and_reports(make_staff, registry, recorder) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([use("calendar_events", {}, say="Checking."), text("You fly at 5:33 PM. Leave by 2:45.")])
    ledger = Ledger()
    staff = make_staff(client, ledger=ledger)
    hire_scout(staff)
    work = await staff.assign("scout", "When do I need to leave for my flight?", by="owner", wait_s=5)
    assert work["status"] == "done" and work["report"] == "You fly at 5:33 PM. Leave by 2:45."
    assert work["steps"][0]["tool"] == "calendar_events" and work["steps"][0]["ok"]
    assert work["cost_usd"] == 0.02 and ledger.purposes == ["staff", "staff"]
    name, _, ctx = registry.calls[0]
    assert ctx.source == "staff" and ctx.user_text == ""  # never mistaken for the user's own words
    first = client.calls[0]
    assert {t["name"] for t in first["tools"]} == {"calendar_events", "add_task", "local_weather", "web_search"}
    assert "You are Scout, Research analyst on Basil's staff" in first["system"]
    assert "New assignment from the user, through Basil" in first["messages"][0]["content"]
    assert first["thinking"]["type"] == "adaptive"
    assert recorder.of("staff.report")[0]["headline"] == "You fly at 5:33 PM."


async def test_an_ask_waits_for_basils_ok_not_owners(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([use("add_task", {"title": "Call the clerk"}), text("Added it.")],
                        verdicts=[{"approve": True, "reason": "The user needs this before Jan 5."}])
    staff = make_staff(client)
    hire_scout(staff)
    work = await staff.assign("scout", "Make sure the user calls the clerk", wait_s=5)
    step = work["steps"][0]
    assert step["verdict"] == {"approved": True, "reason": "The user needs this before Jan 5."} and step["ok"]
    assert [c[0] for c in registry.calls] == ["add_task"]
    review = client.calls[1]
    assert "chief of staff" in review["system"] and "add_task" in review["messages"][0]["content"]


async def test_basils_review_never_forces_the_tool(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    """Opus 5.5 answers a forced tool_choice with a 400. Until Nov 29 the review forced the verdict tool, so every
    review failed closed and no ask-tier step ever ran. Now the prompt asks for the tool and strict keeps its shape."""
    client = FakeClaude([use("add_task", {"title": "Call the clerk"}), text("Added it.")],
                        verdicts=[{"approve": True, "reason": "It's on his plan."}])
    staff = make_staff(client)
    hire_scout(staff)
    work = await staff.assign("scout", "Make sure the user calls the clerk", wait_s=5)
    assert work["steps"][0]["verdict"]["approved"] is True and [c[0] for c in registry.calls] == ["add_task"]
    review = client.calls[1]
    assert (review.get("tool_choice") or {}).get("type") not in ("tool", "any")
    assert [t["name"] for t in review["tools"]] == ["verdict"] and review["tools"][0]["strict"] is True
    assert review["tools"][0]["input_schema"]["additionalProperties"] is False  # strict needs a closed schema
    assert "calling the verdict tool" in review["messages"][0]["content"]
    assert review["max_tokens"] >= 4000 and review["output_config"] == {"effort": "medium"}  # room to think first


async def test_a_review_that_answers_in_words_is_asked_once_more(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([use("add_task", {"title": "Call the clerk"}), text("Added it.")],
                        verdicts=[None, {"approve": True, "reason": "Yes, he asked for it."}])
    staff = make_staff(client)
    hire_scout(staff)
    work = await staff.assign("scout", "Make sure the user calls the clerk", wait_s=5)
    assert work["steps"][0]["verdict"] == {"approved": True, "reason": "Yes, he asked for it."}
    assert "Call verdict now" in client.calls[2]["messages"][0]["content"]
    registry.calls.clear()
    silent = FakeClaude([use("add_task", {"title": "Again"}), text("Basil passed on it.")], verdicts=[None, None])
    staff2 = make_staff(silent)
    work = await staff2.assign("scout", "Add a task", wait_s=5)
    assert registry.calls == []  # words twice, never the tool: nothing runs
    assert work["steps"][0]["verdict"] == {"approved": False, "reason": "No clear yes, so it waits."}


async def test_basil_saying_no_or_not_answering_stops_the_action(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    for verdict in ({"approve": False, "reason": "He already has that reminder."}, RuntimeError("API down")):
        registry.calls.clear()
        client = FakeClaude([use("add_task", {"title": "Again"}), text("Basil passed on it.")], verdicts=[verdict])
        staff = make_staff(client)
        hire_scout(staff) if staff.roster.get("scout") is None else None
        work = await staff.assign("scout", "Add a task", wait_s=5)
        assert registry.calls == []
        assert work["steps"][0]["verdict"]["approved"] is False
        told = last_result(client)
        assert told["is_error"] and told["content"].startswith("Basil said no")


async def test_out_of_reach_tools_never_run(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([use("set_lock", {"door": "front"}), text("I can't do that; Basil can ask the user.")])
    staff = make_staff(client)
    hire_scout(staff)
    work = await staff.assign("scout", "Unlock the front door for the dog walker", wait_s=5)
    assert registry.calls == [] and work["steps"][0]["kind"] == "refused"
    assert "isn't one of your tools" in last_result(client)["content"]


async def test_the_loop_handles_pause_max_tokens_and_running_out_of_steps(make_staff) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([text("", stop="pause_turn"), {**use("local_weather", {}), "stop_reason": "max_tokens"},
                         text("Snow tonight.")])
    staff = make_staff(client)
    hire_scout(staff)
    work = await staff.assign("scout", "Weather?", wait_s=5)
    assert work["report"] == "Snow tonight." and len(client.calls) == 3
    busy = FakeClaude([use("local_weather", {}, tid=f"t{i}", say=f"step {i}") for i in range(20)])
    staff2 = make_staff(busy)
    work = await staff2.assign("scout", "Loop forever", wait_s=5)
    assert "ran out of steps" in work["report"] and work["status"] == "done"


async def test_failures_become_reports(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude([RuntimeError("overloaded")]))
    hire_scout(staff)
    work = await staff.assign("scout", "Anything", wait_s=5)
    assert work["status"] == "failed" and "overloaded" in work["report"]


async def test_the_budget_cap_holds_basils_work_but_not_owners(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude([text("ok")]), over_budget=True)
    hire_scout(staff)
    with pytest.raises(RuntimeError, match="budget"):
        await staff.assign("scout", "Something on my own", by="basil")
    assert (await staff.assign("scout", "the user asked", by="owner", wait_s=5))["status"] == "done"


async def test_the_monthly_staff_budget_holds_basils_work_but_not_owners(make_staff) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([text("ok")])
    staff = make_staff(client, month_over=True)
    hire_scout(staff)
    with pytest.raises(RuntimeError, match="month"):
        await staff.assign("scout", "Something on my own", by="basil")
    assert not client.calls
    assert (await staff.assign("scout", "the user asked", by="owner", wait_s=5))["status"] == "done"


async def test_a_restart_marks_unfinished_work_stopped(make_staff, db) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    hire_scout(staff)
    db.execute("INSERT INTO staff_work(employee, task, status, started_at) VALUES('scout', 'x', 'working', 1)")
    again = make_staff(FakeClaude())
    assert again.recent("scout")[0]["status"] == "stopped"


# ------------------------------------------------------------------ the daily spice
async def test_cayenne_spices_up_the_day_once_and_backs_off(make_staff, clock) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([text(f"Dare {i}: take the long way home.") for i in range(10)])
    staff = make_staff(client)
    staff.roster.hire_starters(now=1.0)
    clock.freeze(datetime(2026, 11, 27, 12, 0, tzinfo=CHI))
    assert await staff.tick() == []  # not time yet
    clock.freeze(datetime(2026, 11, 27, 12, 31, tzinfo=CHI))
    [first] = await staff.tick()
    assert await staff.tick() == []  # once a day
    done = await staff.wait(first, 5)
    assert done["kind"] == "spice" and staff.spice()["id"] == first
    assert "first spice" in client.calls[0]["messages"][0]["content"]
    await staff.respond(first, "pass")
    assert staff.spice() is None
    with pytest.raises(ValueError):
        await staff.respond(first, "maybe")
    for day in (28, 29):  # two more passes: three in a row
        clock.freeze(datetime(2026, 11, day, 12, 31, tzinfo=CHI))
        [wid] = await staff.tick()
        await staff.wait(wid, 5)
        await staff.respond(wid, "pass")
    assert "he passed" in client.calls[-1]["messages"][0]["content"]
    clock.freeze(datetime(2026, 11, 30, 12, 31, tzinfo=CHI))
    assert await staff.tick() == []  # cooling off: every other day now
    clock.freeze(datetime(2026, 12, 1, 12, 31, tzinfo=CHI))
    assert len(await staff.tick()) == 1
    clock.freeze(datetime(2026, 12, 2, 18, 0, tzinfo=CHI))  # past the 4-hour window: skipped
    assert await staff.tick() == []


# ------------------------------------------------------------------ hunts
def verdict(found: bool, **kw: Any) -> dict[str, Any]:
    return use("hunt_verdict", {"found": found, "why": kw.pop("why", "Best so far."), **kw}, tid="hv")


HUNT = {"task": "Find a 128 GB brain box deal", "at": "09:00", "days": "daily", "kind": "hunt"}


async def test_a_hunt_is_quiet_until_it_finds_one_and_ends_when_owner_is_in(make_staff, clock, recorder) -> None:  # type: ignore[no-untyped-def]
    pinged: list[str] = []

    async def notify(text: str) -> None:
        pinged.append(text)

    client = FakeClaude([
        verdict(False, item="GMKtec EVO-X2 128 GB", price_usd=2899, source="Amazon", url="https://example.com/a"),
        text("Nothing worth your money yet: the EVO-X2 at $2,899 is the best I saw."),
        verdict(True, item="Framework Desktop 128 GB", price_usd=2300, total_usd=2450, source="eBay",
                url="https://example.com/b", why="31% under new from a seller with 2,000 good reviews. Ships Monday."),
        text("Found one: a Framework Desktop 128 GB for $2,450 all in."),
    ])
    staff = make_staff(client, notify=notify)
    hire_scout(staff, standing=HUNT)
    assert staff.roster.get("scout").standing["kind"] == "hunt"
    clock.freeze(datetime(2026, 11, 28, 9, 5, tzinfo=CHI))
    [first] = await staff.tick()
    quiet = await staff.wait(first, 5)
    assert quiet["kind"] == "hunt" and quiet["verdict"] == {
        "found": False, "why": "Best so far.", "item": "GMKtec EVO-X2 128 GB", "source": "Amazon",
        "price_usd": 2899.0, "url": "https://example.com/a"}
    assert pinged == [] and recorder.of("staff.report")[-1]["found"] is False  # a quiet round pings nobody
    tools = {t["name"]: t for t in client.calls[0]["tools"]}
    assert "hunt_verdict" in tools and tools["web_search"]["max_uses"] == 8  # a hunt's web use is capped per call
    assert client.calls[0]["cache_control"] == {"type": "ephemeral"}  # rounds re-read earlier pages from cache
    assert "first round" in client.calls[0]["messages"][0]["content"]
    clock.freeze(datetime(2026, 11, 29, 9, 5, tzinfo=CHI))
    [second] = await staff.tick()
    found = await staff.wait(second, 5)
    assert "best seen: GMKtec EVO-X2 128 GB at $2,899 (Amazon). https://example.com/a" in \
        client.calls[2]["messages"][0]["content"]  # each round knows what came before
    assert found["verdict"]["found"] is True and found["verdict"]["total_usd"] == 2450.0
    assert pinged == ["Scout found one: Framework Desktop 128 GB for $2,450 (eBay). "
                      "31% under new from a seller with 2,000 good reviews."]
    assert recorder.of("staff.report")[-1]["found"] is True
    await staff.respond(second, "in")  # he's taking it: the hunt is over
    assert staff.roster.get("scout").standing is None
    clock.freeze(datetime(2026, 11, 30, 9, 5, tzinfo=CHI))
    assert await staff.tick() == []


async def test_a_pass_keeps_the_hunt_going_with_the_bar_raised(make_staff, clock) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([verdict(True, item="Mac Studio M1 Ultra 128 GB", price_usd=2100, source="Facebook Marketplace"),
                         text("Found one."), verdict(False), text("Nothing better yet.")])
    staff = make_staff(client)
    hire_scout(staff, standing=HUNT)
    first = await staff.assign("scout", "Find a deal", kind="hunt", wait_s=5)
    await staff.respond(first["id"], "pass")
    assert staff.roster.get("scout").standing is not None  # still hunting
    second = await staff.assign("scout", "Find a deal", kind="hunt", wait_s=5)
    assert "you brought him Mac Studio M1 Ultra 128 GB at $2,100 (Facebook Marketplace); he passed." in \
        client.calls[2]["messages"][0]["content"]
    assert second["verdict"]["found"] is False


async def test_hunt_guards(make_staff) -> None:  # type: ignore[no-untyped-def]
    client = FakeClaude([use("hunt_verdict", {"found": True, "why": "x"}), text("Done."),
                         verdict(True, url="javascript:alert(1)", why="Too good."), text("Found.")])
    staff = make_staff(client)
    hire_scout(staff)
    plain = await staff.assign("scout", "Look something up", wait_s=5)  # an errand has no hunt_verdict
    assert plain["steps"][0]["kind"] == "refused" and plain["verdict"] is None
    hunt = await staff.assign("scout", "Find a deal", kind="hunt", wait_s=5)
    assert "url" not in hunt["verdict"]  # only http(s) links reach the HUD
    with pytest.raises(ValueError):
        await staff.assign("scout", "Find a deal", kind="mystery")


def test_a_standing_hunt_is_kept_and_unknown_kinds_are_not(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    hire_scout(staff, standing={**HUNT, "kind": "launch-missiles"})
    assert "kind" not in staff.roster.get("scout").standing


async def test_basil_records_owners_answer_only_from_owner(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude([verdict(True, item="Box"), text("Found one.")]))
    register_staff_tools(registry, staff)
    hire_scout(staff, standing=HUNT)
    found = await staff.assign("scout", "Find a deal", kind="hunt", wait_s=5)
    refused = json.loads((await registry.execute("staff_answer", {"work_id": found["id"], "answer": "in"},
                                                 ToolContext(source="scheduler"))).content)
    assert "only the user" in refused["error"]
    out = json.loads((await registry.execute("staff_answer", {"work_id": found["id"], "answer": "in"},
                                             ToolContext(source="chat"))).content)
    assert out["work"]["response"] == "in" and "never order it" in out["note"]
    assert staff.roster.get("scout").standing is None


def test_the_staff_hear_about_a_hush(make_staff) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude())
    hire_scout(staff)
    staff.hush_fn = lambda: ["coursework or homework until Sunday, Nov 29, 8:00 AM"]
    assert "leave them out of everything you write: coursework or homework until Sunday" in \
        staff.system_prompt(staff.roster.get("scout"))


# ------------------------------------------------------------------ Basil's tools
async def test_basils_management_tools(make_staff, registry) -> None:  # type: ignore[no-untyped-def]
    staff = make_staff(FakeClaude([text("Found it.")]))
    register_staff_tools(registry, staff)
    for name in ("staff_roster", "staff_tools", "hire_employee", "assign_task", "staff_reports", "update_employee",
                 "let_go"):
        tool = registry.get(name)
        assert tool.category == "staff" and tool.skill_callable is False and tier(name, registry) is None
    chat = ToolContext(source="chat")
    hired = await registry.execute("hire_employee", {"name": "fennel", "title": "Errand planner",
                                                     "brief": "Plan errands around the user's day.",
                                                     "tools": ["local_weather"]}, chat)
    assert json.loads(hired.content)["hired"]["name"] == "Fennel"
    out = json.loads((await registry.execute("assign_task", {"employee": "Fennel", "task": "Plan Saturday",
                                                             "wait_seconds": 5}, chat)).content)
    assert out["status"] == "done" and out["report"] == "Found it."
    assert staff.recent("fennel")[0]["assigned_by"] == "owner"
    as_staff = ToolContext(source="staff")
    for name, args in (("assign_task", {"employee": "Fennel", "task": "x y z"}),
                       ("hire_employee", {"name": "Dill", "title": "x x", "brief": "y" * 30, "tools": ["local_weather"]}),
                       ("let_go", {"employee": "Fennel"})):
        assert "staff can't" in json.loads((await registry.execute(name, args, as_staff)).content)["error"]
    tiers = json.loads((await registry.execute("staff_tools", {}, chat)).content)
    assert "add_task" in tiers["ask"] and "calendar_events" in tiers["read"] and "set_lock" not in tiers["read"]
    upd = json.loads((await registry.execute("update_employee", {"employee": "fennel", "standing": None,
                                                                 "voice": "Dry wit."}, chat)).content)
    assert upd["updated"]["voice"] == "Dry wit."
    assert json.loads((await registry.execute("let_go", {"employee": "fennel"}, chat)).content)["let_go"] == "Fennel"


def test_headline() -> None:
    assert headline("You fly at 5:33 PM. Leave by 2:45.") == "You fly at 5:33 PM."
    assert headline("x" * 200).endswith("…") and len(headline("x" * 200)) == 140
    assert headline("") == ""


# ------------------------------------------------------------------ the app and the HUD API
async def test_a_fresh_basil_has_a_team_and_the_hud_can_assign(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(create_replies=["Sage here: the answer is 42."]), clock=clock,
                     background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        data = await (await client.get("/api/staff")).json()
        assert [s["name"] for s in data["staff"]] == ["Sage", "Thyme", "Rosemary", "Ginger", "Saffron", "Cayenne",
                                                      "Garlic"]
        assert data["spice"] is None and data["work"] == []
        sage = data["staff"][0]
        assert {"name": "web_search", "tier": "read"} in sage["toolbelt"]
        resp = await client.post("/api/staff/sage/assign", json={"task": "What's the answer?"})
        work = await resp.json()
        assert resp.status == 200 and work["assigned_by"] == "owner"
        done = await basil.staff.wait(work["id"], 5)
        assert done["report"] == "Sage here: the answer is 42."
        assert (await client.post("/api/staff/nobody/assign", json={"task": "x y z"})).status == 404
        assert (await client.post("/api/staff/sage/assign", json={"task": ""})).status == 400
        assert (await client.post(f"/api/staff/work/{work['id']}/respond", json={"response": "nah"})).status == 400
        assert (await client.post("/api/staff/cayenne/let-go")).status == 200
        names = [s["name"] for s in (await (await client.get("/api/staff")).json())["staff"]]
        assert "Cayenne" not in names
    finally:
        await client.close()
        await basil.stop()
