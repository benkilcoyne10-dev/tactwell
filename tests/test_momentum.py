"""Mission momentum: this week against the week before, from readings, inputs and focus hours."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.momentum import Momentum, score
from basil.tools.briefing import BriefingService

TODAY = date(2026, 12, 15)
SIGS = {"id": "school-board", "name": "School board", "unit": "signatures", "kind": "total", "value": 60,
        "status": "behind", "pace": {"need_per_day": 4.0}}


def test_faster_than_last_week_is_up_with_the_share_of_the_needed_pace():
    out = score(SIGS, {"2026-12-01": 10, "2026-12-08": 20}, [], (0, 0), TODAY)  # +40 after +10; needs 28 a week
    assert (out["dir"], out["chip"], out["pct"]) == ("up", "↑ 143%", 143)
    assert out["line"] == ("Momentum up, 143% of the pace needed: +40 signatures in 7 days, +10 the 7 before.")


def test_inputs_and_hours_vote_too_and_a_split_is_level():
    talks = [{"name": "voter conversations", "week": 2, "last": 5}, {"name": "signature outings", "week": 0, "last": 0}]
    row = {**SIGS, "pace": None}
    down = score(row, {}, talks, (0, 0), TODAY)  # no readings a week old: the inputs alone decide
    assert down["dir"] == "down" and down["pct"] is None
    assert "voter conversations 2, 5 the week before" in down["line"]
    level = score(row, {}, talks, (180, 60), TODAY)
    assert level["dir"] == "flat" and "3.0 focus hours, 1.0 the week before" in level["line"]


def test_a_weekly_habit_compares_its_own_counts():
    row = {"id": "strength", "unit": "training days", "kind": "rate", "value": 3, "target": 4}
    out = score(row, {"2026-12-08": 1}, [], (0, 0), TODAY)
    assert out["dir"] == "up" and out["pct"] == 75


def test_nothing_to_compare_means_no_arrow():
    assert score(SIGS, {"2026-12-14": 50}, [], (0, 0), TODAY) is None  # readings only a day old
    assert score({**SIGS, "value": None}, {}, [{"name": "x", "week": 0, "last": 0}], (0, 0), TODAY) is None


class Focus:
    def __init__(self):
        self.blocks = []

    def history(self, days=7):
        return {"blocks": self.blocks}


def test_turned_only_on_the_day_the_arrow_changes_and_the_brief_says_it_then(db):
    clock, focus = Clock("America/Chicago"), Focus()
    momentum = Momentum(db, clock, None, focus)
    mission = {"id": "school-board", "name": "School board", "people": [], "places": []}

    def run(day, this, last):
        clock.freeze(datetime(2026, 12, day, 8, tzinfo=ZoneInfo("America/Chicago")))
        focus.blocks = [{"start": f"2026-12-{day - ago:02d}T09:00", "minutes": m, "label": "School board"}
                        for ago, m in ((1, this), (8, last)) if m]
        row = {"id": "school-board", "name": "School board", "status": "behind", "value": None,
               "next_move": {"move": "Get signatures"}}
        momentum.add([row], {}, [mission])
        return row

    assert run(15, 120, 60)["momentum"]["turned"] is False  # the first arrow isn't a change
    assert run(16, 60, 60)["momentum"]["turned"] is False   # level
    assert run(17, 120, 60)["momentum"]["turned"] is False  # up again after a level day: not a change
    row = run(18, 30, 90)
    assert row["momentum"]["dir"] == "down" and row["momentum"]["turned"] is True
    brief = BriefingService.__new__(BriefingService)
    brief.missions = type("M", (), {"board": lambda self: {"missions": [row]}})()
    assert brief.mission_moves()[0]["momentum_turned"].startswith("Momentum down")
    row = run(19, 30, 90)
    assert row["momentum"]["turned"] is False
    assert "momentum_turned" not in brief.mission_moves()[0]


def test_the_mission_board_carries_it(db):
    from basil.cos.missions import Missions

    clock = Clock("America/Chicago")
    missions = Missions(db, clock)
    missions.momentum = Momentum(db, clock)
    assert all("momentum" in r for r in missions.board()["missions"])
