"""Two-week trial funnel: day 3 check-in and day 10 conversation on the right days, per lead."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.trials import TrialFunnel, register_trial_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO
from tests.test_not_naggy import NAGGING


def build(db, moment):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(moment)
    return TrialFunnel(db, clock), clock


def test_touchpoints_land_on_the_right_days(db):
    funnel, clock = build(db, datetime(2027, 1, 11, 9, tzinfo=CHICAGO))
    card = funnel.add("Alex", "2027-01-11")
    assert card["day"] == 1 and card["ends"] == "2027-01-24"
    assert [(s["label"], s["date"]) for s in card["steps"]] == [("day 3 check-in", "2027-01-13"),
                                                                ("day 10 conversation", "2027-01-20")]
    assert funnel.heads_up() == []
    clock.freeze(datetime(2027, 1, 13, 9, tzinfo=CHICAGO))
    line = funnel.heads_up()[0]["text"]
    assert line == "Alex: day 3 check-in today (trial day 3 of 14)" and not NAGGING.search(line)
    funnel.mark("alex", "checkin")
    assert funnel.heads_up() == []
    clock.freeze(datetime(2027, 1, 21, 9, tzinfo=CHICAGO))
    late = funnel.heads_up()[0]
    assert late["text"] == "Alex's trial ends Sun with no day 10 conversation logged" and late["tone"] == "warn"
    funnel.mark("Alex", "convo")
    assert funnel.heads_up() == []


def test_close_and_conversion(db):
    funnel, _ = build(db, datetime(2027, 1, 25, 9, tzinfo=CHICAGO))
    funnel.add("Alex", "2027-01-11")
    funnel.add("Jordan", "2027-01-12")
    funnel.close("Alex", "joined")
    funnel.close("Jordan", "passed")
    s = funnel.summary()
    assert s["open"] == [] and s["closed"] == 2 and s["joined"] == 1 and s["conversion"] == 0.5
    with pytest.raises(KeyError):
        funnel.mark("Alex", "convo")  # closed leads aren't open trials
    with pytest.raises(ValueError):
        funnel.add("A")


async def test_headsup_and_tool(db):
    funnel, clock = build(db, datetime(2027, 1, 13, 9, tzinfo=CHICAGO))
    reg = ToolRegistry()
    register_trial_tools(reg, funnel)
    await reg.execute("coaching_trials", {"action": "add", "name": "Sam", "start": "2027-01-11"}, ToolContext())
    hu = HeadsUp(clock, db)
    hu.trials = funnel
    assert any(i["kind"] == "coaching" and i["text"].startswith("Sam: day 3") for i in await hu.items())
    out = (await reg.execute("coaching_trials", {"action": "done", "name": "Sam", "step": "checkin"},
                             ToolContext())).data
    assert out["lead"]["steps"][0]["status"] == "done"
    listed = (await reg.execute("coaching_trials", {}, ToolContext())).data
    assert listed["open"][0]["name"] == "Sam" and listed["conversion"] is None
