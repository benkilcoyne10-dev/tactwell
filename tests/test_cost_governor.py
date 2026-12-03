"""Cost governor: per-feature monthly spend from the ledger, the user's budgets, and the fall-back to the local brain
for a feature past its budget. Fake usage only; no network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from basil.brain import governor
from basil.brain.jobs import try_local
from basil.usage import UsageLedger

NOV28 = date(2026, 11, 28)


def _spend(db, day, purpose, out_tokens):
    UsageLedger(db, lambda: day).record("claude-opus-5-5", {"input_tokens": 0, "output_tokens": out_tokens}, purpose)


def test_month_costs_per_feature_this_month_only(db):
    _spend(db, date(2026, 10, 31), "rewind", 100000)  # last month: not counted
    _spend(db, date(2026, 11, 2), "rewind", 50000)    # $1.00 at $20/M out
    _spend(db, NOV28, "rewind", 25000)                # $0.50
    _spend(db, NOV28, "chat", 10000)                  # $0.20
    costs = governor.month_costs(db, NOV28)
    assert round(costs["rewind"], 4) == 1.5 and round(costs["chat"], 4) == 0.2


def test_budgets_set_clear_and_reject_bad_values(db):
    assert governor.budgets(db) == {}
    assert governor.set_budget(db, "rewind", 1.234) == {"rewind": 1.23}
    assert governor.set_budget(db, "rewind", None) == {}
    for bad in (("", 1.0), ("rewind", -1.0)):
        try:
            governor.set_budget(db, *bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_over_budget_only_with_a_budget_and_the_status_line(db):
    _spend(db, NOV28, "rewind", 100000)  # $2.00
    assert not governor.over_budget(db, "rewind", NOV28)  # no budget: never over
    governor.set_budget(db, "rewind", 2.0)
    governor.set_budget(db, "war_council", 1.0)
    assert governor.over_budget(db, "rewind", NOV28)
    assert not governor.over_budget(db, "war_council", NOV28)
    s = governor.status(db, NOV28)
    assert s["month"] == "2026-11" and s["total"] == 2.0 and s["over"] == ["rewind"]
    assert s["line"] == "$2.00 so far in November; over budget: rewind (still on Claude: no local brain)"
    assert s["features"][0] == {"purpose": "rewind", "cost": 2.0, "budget": 2.0, "over": True}
    assert {"purpose": "war_council", "cost": 0.0, "budget": 1.0, "over": False} in s["features"]


async def test_a_feature_over_budget_falls_back_to_local_even_with_the_switch_on_claude(db):
    class _Local:
        async def ready(self):
            return True

        async def complete(self, system, user, max_tokens=400):
            return "Local, because the budget ran out."

    brain = SimpleNamespace(background_mode=lambda: "claude", local=_Local(),
                            ledger=SimpleNamespace(db=db, _today=lambda: NOV28))
    assert await try_local(brain, "rewind", "s", "u") is None  # under budget: The user's switch (Claude) holds
    _spend(db, NOV28, "rewind", 100000)
    governor.set_budget(db, "rewind", 1.0)
    assert await try_local(brain, "rewind", "s", "u") == "Local, because the budget ran out."
    assert await try_local(brain, "war_council", "s", "u") is None  # other features unaffected


def test_the_month_total_counts_days_from_before_per_feature_costs(db):
    import json
    # a row written before purpose_cost existed: priced from its tokens
    db.set_setting("usage:2026-11-10", json.dumps({"claude-opus-5-5": {"output": 50000, "calls": 1,
                                                                        "purposes": {"chat": 1}}}))
    _spend(db, NOV28, "rewind", 25000)
    s = governor.status(db, NOV28)
    assert s["total"] == 1.5 and s["line"].startswith("$1.50 so far in November")


def test_turn_purpose_names_each_background_feature():
    from basil.brain.engine import turn_purpose

    assert [turn_purpose(s, "s1") for s in ("chat", "voice", "hud", "cli")] == ["chat"] * 4
    assert turn_purpose("scheduler", "checkin") == "scheduler:checkin"
    assert turn_purpose("scheduler", "checkin:evening") == "scheduler:checkin"
    assert turn_purpose("autonomous", "autonomous") == "autonomous"
    assert turn_purpose("staff", "staff-garlic") == "staff"
    assert turn_purpose("scheduler", "default") == "scheduler" and turn_purpose("skill", "") == "skill"


def _brain_with_ledger(settings, bus, db, claude, engine=None):
    from tests.test_local_engine import make_brain

    b = make_brain(settings, bus, claude, engine, "claude")
    b.ledger = UsageLedger(db, lambda: NOV28)
    return b


async def test_engine_turns_are_recorded_under_their_feature(settings, bus, db):
    from tests.conftest import FakeAnthropic, text_message

    claude = FakeAnthropic(script=[text_message("Mine."), text_message("Check-in."), text_message("Named.")])
    b = _brain_with_ledger(settings, bus, db, claude)
    await b.ask("hi", session="s", source="chat")
    await b.ask("anything?", session="checkin", source="scheduler")
    await b.ask("digest", session="x", source="autonomous", purpose="night digest")
    spent = governor.month_costs(db, NOV28)
    assert set(spent) == {"chat", "scheduler:checkin", "night digest"} and all(v > 0 for v in spent.values())


async def test_a_background_turn_over_budget_goes_local_and_owner_stays_on_claude(settings, bus, db):
    from basil.brain.local_engine import LocalEngine
    from basil.skills.registry import ToolRegistry
    from tests.conftest import FakeAnthropic, text_message
    from tests.test_local_engine import FakeModelServer, words

    claude = FakeAnthropic(script=[text_message("Claude check-in."), text_message("Claude for the user.")])
    async with FakeModelServer([words("Local check-in.")], model="basil") as fake:
        b = _brain_with_ledger(settings, bus, db, claude,
                               LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"))
        first = await b.ask("anything?", session="checkin", source="scheduler")  # no budget: Claude
        governor.set_budget(db, "scheduler:checkin", 0.0)  # The user's cap: nothing more on Claude this month
        assert b.first_mind("scheduler", purpose="scheduler:checkin") == "local"
        assert b.first_mind("scheduler", purpose="autonomous") == "claude"  # other features unaffected
        assert b.first_mind("scheduler", prefer="claude", purpose="scheduler:checkin") == "claude"
        second = await b.ask("anything now?", session="checkin", source="scheduler")
        governor.set_budget(db, "chat", 0.0)  # a budget never moves the user's own turns
        mine = await b.ask("hi", session="s", source="chat")
    assert first.engine == "claude" and second.engine == "local" and second.text == "Local check-in."
    assert mine.engine == "claude" and len(claude.stream_calls) == 2


def test_the_governor_never_breaks_a_turn_without_a_ledger(settings, bus):
    from tests.conftest import FakeAnthropic
    from tests.test_local_engine import make_brain

    b = make_brain(settings, bus, FakeAnthropic(), None, "claude")
    assert b.feature_over_budget("scheduler") is False and b.first_mind("scheduler") == "claude"
    b.ledger = SimpleNamespace(db=SimpleNamespace(get_setting=lambda *a: 1 / 0), _today=lambda: NOV28)
    assert b.feature_over_budget("scheduler") is False


async def test_the_cost_tools_answer_and_only_owner_sets_a_budget(db):
    from basil.brain.taint import is_safe
    from basil.skills.registry import ToolContext, ToolRegistry

    reg = ToolRegistry()
    governor.register_governor_tools(reg, db, lambda: NOV28)
    _spend(db, NOV28, "rewind", 50000)  # $1.00
    out = await reg.get("basil_costs").handler({}, ToolContext(source="voice"))
    assert out["line"] == "$1.00 so far in November" and out["top"][0]["purpose"] == "rewind"
    assert is_safe("basil_costs") and not is_safe("set_feature_budget")
    setter = reg.get("set_feature_budget")
    assert not setter.skill_callable
    for src in ("autonomous", "scheduler", "staff", "skill"):
        assert "error" in await setter.handler({"feature": "rewind", "usd": 0.5}, ToolContext(source=src))
    assert governor.budgets(db) == {}
    done = await setter.handler({"feature": "rewind", "usd": 0.5}, ToolContext(source="voice"))
    assert done["budgets"] == {"rewind": 0.5} and "over budget: rewind" in done["status"]
    assert (await setter.handler({"feature": "rewind"}, ToolContext(source="chat")))["budgets"] == {}
    assert "error" in await setter.handler({"feature": " ", "usd": 1}, ToolContext(source="chat"))


def test_the_ledger_still_prices_rows_with_purpose_costs(db):
    led = UsageLedger(db, lambda: NOV28)
    assert round(led.record("claude-opus-5-5", {"input_tokens": 1000000, "output_tokens": 0}, "chat"), 4) == 4.0
    assert round(led.today_cost(), 4) == 4.0  # the extra purpose_cost field never counts as tokens


def test_the_status_line_says_what_each_feature_past_its_budget_really_does(db):
    for purpose in ("rewind", "curiosity", "chat", "scheduler:checkin", "staff"):
        _spend(db, NOV28, purpose, 1000)
        governor.set_budget(db, purpose, 0.0)
    line = governor.status(db, NOV28, local=True)["line"]
    for part in ("rewind (local brain first)", "scheduler:checkin (local brain first)",
                 "curiosity (Claude calls paused)", "staff (Claude calls paused)", "chat (still on Claude)"):
        assert part in line
    assert "rewind (still on Claude: no local brain)" in governor.status(db, NOV28)["line"]


def test_a_staff_watch_is_budgeted_as_staff(db):
    _spend(db, NOV28, "staff", 100000)  # $2.00
    assert not governor.over_budget(db, "staff_watch", NOV28)
    governor.set_budget(db, "staff", 1.0)
    assert governor.over_budget(db, "staff_watch", NOV28)


def test_features_that_cannot_go_local_stop_calling_claude_past_their_budget(db):
    from basil.cos.inbox import InboxAgent
    from basil.cos.review import WeeklyReview
    from basil.memory.curiosity import Curiosity

    for cls, purpose, check in ((InboxAgent, "inbox", lambda o: o._over_budget()),
                                (Curiosity, "curiosity", lambda o: o._over_budget()),
                                (WeeklyReview, "review", lambda o: not o._can_ask())):
        over: set[str] = set()
        fake = SimpleNamespace(brain=SimpleNamespace(available=True, over_budget=lambda: False,
                                                     feature_over_budget=lambda p, over=over: p in over))
        assert not check(_bare(cls, fake.brain)), purpose
        over.add(purpose)
        assert check(_bare(cls, fake.brain)), purpose


def _bare(cls, brain):
    o = cls.__new__(cls)
    o.brain = brain
    return o


async def test_unprompted_camera_descriptions_stop_at_the_camera_budget_and_questions_do_not():
    from basil.vision.analyzer import VisionAnalyzer

    analyzer = VisionAnalyzer("m", client=None)
    analyzer.month_over = lambda: True
    paused = await analyzer.analyze(b"x", "porch")
    assert paused["summary"] == "Camera descriptions are paused: this month's camera budget is used up."
