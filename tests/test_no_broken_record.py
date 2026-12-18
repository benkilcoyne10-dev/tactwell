"""Dec 11, "a broken record": Basil said "Fresh start 14 of 33 done" in every welcome-home line for days, called a
mission "behind" after the user muted mission status, and asked about the DMV and rides weeks after they had their license
and car. One test per guard: repeats (A), long-gone dates (B), "done everywhere" (C), mutes on every surface (D),
chain steps that outlive their plan (E)."""
from __future__ import annotations

import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from basil.cos import mutes
from basil.cos.board import OpenLoops
from basil.cos.chains import Chains
from basil.cos.checkins import Notifier
from basil.cos.fresh_start import DailyMove, FreshStart
from basil.localpack import L
from basil.repeats import RepeatGuard, norm, past_date

PLAN = L("""
phases: [Move-in week, First 60 days]
items:
  - key: jf_clearance
    phase: Move-in week
    title: Get Jefferson's clearance letter
    first_action: Call JF DVS.
    due: 2026-11-10
  - key: fr_license
    phase: First 60 days
    title: Get your Franklin license reissued
    first_action: Re-run the eligibility inquiry.
  - key: car
    phase: First 60 days
    title: Buy a car
    first_action: Open the dealer's page.
  - key: bank
    phase: First 60 days
    title: Open the business bank account
    first_action: Bring the EIN letter.
""")  # the code's placeholder places: L() reads them as the build's own


def plan(db: Any, bus: Any, clock: Any, tmp_path: Path) -> FreshStart:
    path = tmp_path / "fresh_start.yaml"
    path.write_text(PLAN, encoding="utf-8")
    return FreshStart(path, db, bus, today_fn=lambda: clock.now().date())


async def test_a_third_unchanged_unasked_line_is_held_back(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def speak(text: str, room: Any = None) -> None:
        said.append(text)

    clock.freeze(clock.now().replace(hour=14))
    n = Notifier(db, bus, clock, speak)
    n.repeats = RepeatGuard(db, clock.now)
    line = "Fresh start 14 of 33 done, next: open the business bank account."
    assert norm("3 days past its date") == norm("4 days past its date")
    for day in range(2):
        clock.freeze(clock.now() + timedelta(days=1))
        assert not (await n.notify("heads_up", line)).get("dropped")
    clock.freeze(clock.now() + timedelta(days=1))
    held = await n.notify("heads_up", line)  # third time, nothing moved, the user said nothing: dropped
    assert held["dropped"] and held["repeat"] and said == [line, line]
    assert not (await n.notify("heads_up", line.replace("14 of 33", "15 of 33"))).get("dropped")  # real progress
    for _ in range(3):  # the user's own reminders are never held back
        assert not (await n.notify("reminder", "Reminder: call Dolores")).get("dropped")
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp() + 1, "s", "user", "what about the business bank account?"))
    clock.freeze(clock.now() + timedelta(hours=1))
    assert not (await n.notify("heads_up", line)).get("dropped")  # he brought it up: the count starts again
    clock.freeze(clock.now() + timedelta(days=8))
    assert not (await n.notify("evening", "Fresh start 15 of 33 done, next: open the business bank account.")).get(
        "dropped")  # a week later the window has moved on


async def test_b_long_gone_dates_and_stale_questions_stay_quiet(db, bus, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.memory.curiosity import Curiosity

    today = clock.now().date()  # Nov 26
    assert past_date("Your DMV appointment on Nov 20 at 9 AM", today) is not None
    assert past_date("Due Nov 25: the letter", today) is None  # a day late is still news
    assert past_date("Package shipped Nov 2, arriving Friday", today) is None  # not the line's own date
    guard = RepeatGuard(db, clock.now)
    assert guard.check("Your DMV appointment on Nov 20") == "past"
    fresh = plan(db, bus, clock, tmp_path)
    nudge = DailyMove(fresh, None, clock, db).text() or ""
    assert L("Jefferson") in nudge and "past its date" not in nudge  # 16 days past: the step, not the stale date

    t = [time.time()]
    cur = Curiosity(db, bus, clock, time_fn=lambda: t[0])
    old = cur.add_question(L("Who will drive you to the Jefferson DMV?"))
    assert cur.add_question("Are you ready for the inspection on Nov 20?") is None  # its date is gone
    t[0] += 3 * 86400
    fresh_q = cur.add_question("What gym equipment arrived first?")
    t[0] += 2.5 * 86400  # the first one has now waited five and a half days
    open_ids = [q["id"] for q in cur.questions("open")]
    assert old and fresh_q and open_ids == [fresh_q["id"]]
    assert cur.questions("skipped")[0]["skipped_why"] == "unanswered for 5 days"


async def test_c_resolve_topic_closes_it_everywhere(db, bus, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.resolve import Resolver, is_resolved, register_resolve_tools
    from basil.memory.curiosity import Curiosity
    from basil.memory.store import MemoryStore
    from basil.mindmap.store import MindMapStore
    from basil.skills.registry import ToolContext, ToolRegistry

    fresh = plan(db, bus, clock, tmp_path)
    loops = OpenLoops(db, bus)
    chains = Chains(db, clock, fresh, loops)
    mm = MindMapStore(db, bus)
    root = await mm.add("Sam")
    branch = await mm.add("Move", root["id"])
    card = await mm.add("Buy a car before winter", branch["id"])
    memory = MemoryStore(db)
    old_fact = memory.remember("Sam isn't driving until his license is back; relying on his mom for rides with no car",
                               kind="fact")
    lasting = memory.remember("Sam's car is a blue 2019 Honda Civic", kind="fact")
    rule = memory.remember("Sam likes short answers", kind="preference")
    cur = Curiosity(db, bus, clock, mindmap=mm, memory=memory)
    q = cur.add_question("How will you get a car for the winter?")
    dvs = await loops.add("Reply about the clearance letter", L("JF DVS"), "owed_to_me")
    other = await loops.add("Send Irma the brief", "Irma", "i_owe")
    reg = ToolRegistry()
    register_resolve_tools(reg, Resolver(db, clock, fresh, chains, loops, cur, mm, memory))
    tool = reg.get("resolve_topic").handler
    args = {"topics": ["car", "license"], "said": "I have my car and my license already"}
    assert "error" in await tool(args, ToolContext(session="zz-test-r", source="inbox"))  # never from mail
    out = await tool(args, ToolContext(session="zz-test-r", source="chat"))
    status = {i["key"]: i["status"] for i in fresh.items()}
    assert status == {L("jf_clearance"): "done", L("fr_license"): "done", "car": "done", "bank": "todo"}
    assert chains.view()[0]["done"]  # the whole license chain, letter and check included
    assert [l["id"] for l in loops.list("open")] == [other["id"]] and dvs["id"] not in [l["id"] for l in loops.list("open")]
    assert cur.questions()[0]["id"] == q["id"] and cur.questions()[0]["status"] == "skipped"
    assert mm.get(card["id"])["status"] == "archived" and mm.get(branch["id"])["status"] == "active"
    assert memory.get(old_fact)["status"] == "rejected" and memory.get(rule)["status"] == "active"
    assert memory.get(lasting)["status"] == "active"  # a lasting fact about the car is not a pending one
    assert any("I have my car" in m["content"] for m in memory.list(status="active"))
    assert out["closed"]["questions"] and is_resolved(db, "Do you need a ride now that the car is in the shop?")
    assert cur.add_question("When are you buying a car?") is None  # settled: not queued again for now
    assert not is_resolved(db, "a car question", clock.now().date() + timedelta(days=31))  # ...but not forever


async def test_d_mutes_reach_the_welcome_line_daily_move_and_brief(db, bus, clock, tmp_path, settings,  # type: ignore[no-untyped-def]
                                                                   fake_client) -> None:
    from basil.app import BasilApp

    fresh = plan(db, bus, clock, tmp_path)
    assert fresh.one_liner().startswith("Fresh start 0 of 4 done")
    held = [{"id": "kind:plan", "type": "kind", "kinds": ["plan"], "label": "plan steps"},
            {"id": "kind:mission", "type": "kind", "kinds": ["mission"], "label": "mission status"}]
    mutes.save(db, held)
    assert fresh.one_liner() == "" and fresh.briefing_data() is None and "muted" in fresh.context_line()
    sent: list[str] = []

    class Note:
        async def notify(self, kind: str, text: str, **kw: Any) -> None:
            sent.append(text)

    clock.freeze(clock.now().replace(hour=11))
    assert await DailyMove(fresh, Note(), clock, db).run() is None and sent == []

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        mutes.save(app.db, held + [{"id": "kind:weather", "type": "kind", "kinds": ["weather"], "label": "weather"}])
        bits = ["Fresh start 3 of 9 done, next: call the bank", "Coaching went behind: 1 of 3 clients",
                "snow starts at 4 PM", "2 emails with suggested steps"]
        assert app._unasked_bits(bits) == ["2 emails with suggested steps"]
        data = {"missions_today": [{"mission": "Coaching", "status": "behind", "move": "Call Joe", "why": ""}]}
        app.briefing._quiet_items(data, scheduled=False)
        assert data["missions_today"] == [{"mission": "Coaching", "move": "Call Joe", "why": ""}]
        assert "behind" not in await app.status_report(unasked=True)
    finally:
        app.db.close()


async def test_e_a_chain_step_survives_its_plan(db, bus, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    fresh = plan(db, bus, clock, tmp_path)
    chains = Chains(db, clock, fresh, OpenLoops(db, bus))
    await fresh.mark(L("jf_clearance"), "done")  # marked on the plan, not the chain
    assert [s["status"] for s in chains.view()[0]["steps"]] == ["done", "current", "waiting"]
    await chains.mark("license", L("fr_check"))
    (tmp_path / "fresh_start.yaml").unlink()  # the plan is retired
    assert [s["status"] for s in chains.view()[0]["steps"]] == ["done", "done", "current"]
    view = await chains.mark("license", "dmv")  # no plan to write to: the chain keeps it itself
    assert view["done"]
