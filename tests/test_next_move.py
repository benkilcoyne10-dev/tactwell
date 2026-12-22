"""Next best move: one action per mission, picked in code from its real status, with a reason that carries numbers
(never a generic nudge). Pure-function tests plus one through the missions engine with fake sources."""
from __future__ import annotations

import re
from datetime import date, datetime

from basil.cos.missions import Missions
from basil.cos.nextmove import candidates, next_move

TODAY = date(2026, 11, 28)  # a Saturday


def _row(**kw):
    base = {"name": "Thing", "unit": "steps", "value": 2, "target": 10, "status": "on_track", "kind": "total",
            "dates": [], "pace": {}, "proposed": False, "days_left": 20, "metric": "manual"}
    return {**base, **kw}


def test_overdue_items_win_and_name_the_count():
    mv = next_move(_row(metric="move_list", unit="list items", dates=[{"date": "2026-12-01", "what": "move-in day"}]),
                   TODAY, {"overdue": 3})
    assert mv["move"] == "Clear the 3 past-date items on the move list"
    assert "3 past their date" in mv["why"] and "20 days" in mv["why"]


def test_trial_clients_are_the_move_for_coaching():
    mv = next_move(_row(metric="paying_clients", unit="paying clients", value=1, target=3), TODAY, {"trial": 2, "lead": 4})
    assert mv["move"] == "Ask your 2 trial clients to sign on as paying"
    assert "1 of 3 paying; 2 more needed" in mv["why"]
    lead_only = next_move(_row(metric="paying_clients", unit="paying clients", value=0, target=3), TODAY, {"lead": 1})
    assert lead_only["move"] == "Book a trial session with your lead"
    two = next_move(_row(metric="paying_clients", unit="paying clients", value=0, target=3), TODAY, {"lead": 2})
    assert two["move"] == "Book a trial session with one of your 2 leads"


def test_a_missing_target_asks_for_one():
    mv = next_move(_row(value=12, target=None, target_note="The user sets one when they want one"), TODAY)
    assert mv["move"] == "Set a target for Thing"
    assert "12 steps" in mv["why"] and "The user sets one" in mv["why"]


def test_strength_well_short_of_the_rolling_target_is_urgent():
    row = _row(kind="rate", unit="training days a week", value=1, target=4, metric="training_days",
               dates=[{"date": "2026-11-29", "what": "a rest day"}])
    mv = next_move(row, TODAY)
    assert mv["move"] == "Train today"
    assert mv["why"] == "1 of 4 days in the last 7; 3 short of the target."
    one_short = candidates(_row(kind="rate", value=3, target=4), TODAY)
    assert one_short[0][0] == 50  # one day short is worth saying, but below anything urgent


def test_a_free_block_gives_the_training_move_a_time():
    row = _row(kind="rate", value=1, target=4)
    free = (datetime(2026, 11, 28, 16, 0), datetime(2026, 11, 28, 18, 30))
    assert next_move(row, TODAY, {"free": free})["move"] == "Train at 4 PM; you're free until 6:30 PM"
    short = (datetime(2026, 11, 28, 16, 0), datetime(2026, 11, 28, 16, 40))
    assert next_move(row, TODAY, {"free": short})["move"] == "Train today"  # 40 minutes can't hold a session


def test_behind_pace_beats_a_date_and_a_proposal():
    row = _row(status="behind", value=20, target=150, unit="list items", pace={"need_per_day": 4.2, "per_day": 1.5},
               dates=[{"date": "2026-12-02", "what": "the internet install"}], proposed=True)
    mv = next_move(row, TODAY)
    assert mv["move"] == "Finish 4 list items today"
    assert "about 4.2 a day vs 1.5 a day lately" in mv["why"]
    assert len(candidates(row, TODAY)) == 3


def test_a_slow_or_falling_pace_is_said_in_words():
    row = _row(status="behind", value=0, target=1, unit="list items", pace={"need_per_day": 0.05, "per_day": -0.464})
    assert next_move(row, TODAY)["why"] == "0 of 1; the deadline needs about 1 every 20 days."


def test_a_close_date_beats_an_on_pace_nudge_and_far_dates_are_ignored():
    row = _row(pace={"need_per_day": 0.4}, dates=[{"date": "2026-11-30", "what": "lease papers due, 5 PM"},
                                                  {"date": "2027-02-16", "what": "the walkthrough"}])
    mv = next_move(row, TODAY)
    assert mv["move"] == "Get ready for lease papers due, 5 PM (Mon Nov 30)"
    assert mv["why"] == "Lease papers due, 5 PM is in 2 days."
    assert not any("walkthrough" in c[1]["move"] for c in candidates(row, TODAY))


def test_nothing_to_say_when_done_or_without_data():
    assert next_move(_row(status="done"), TODAY) is None
    assert next_move(_row(value=None, target=None), TODAY) is None


def test_every_move_carries_a_number_or_a_date():
    rows = [
        (_row(metric="move_list"), {"overdue": 1}),
        (_row(metric="paying_clients", value=0, target=3), {"trial": 1}),
        (_row(value=5, target=None), {}),
        (_row(kind="rate", value=2, target=4), {}),
        (_row(status="at_risk", pace={"need_per_day": 2.0}), {}),
        (_row(dates=[{"date": "2026-12-01", "what": "move-in day"}], pace={}, value=10, target=10), {}),
    ]
    for row, facts in rows:
        mv = next_move(row, TODAY, facts)
        assert mv and re.search(r"\d", mv["move"] + mv["why"]), mv


class _Clock:
    def now(self):
        return datetime(2026, 11, 28, 9, 0)


class _Crm:
    def board(self):
        return {"counts": {"paying": 1, "trial": 2, "lead": 3}}


def test_the_spoken_answer_says_the_move_but_not_twice_for_a_proposal():
    from basil.cos.missions import spoken_one
    said = spoken_one({**_row(), "line": "Coaching: 1 of 3 paying clients, behind.",
                       "next_move": {"move": "Ask your 2 trial clients to sign on as paying", "why": "", "source": ""}})
    assert said.endswith("Next move: ask your 2 trial clients to sign on as paying.")
    said = spoken_one({**_row(proposed=True), "line": "Thing: no real data yet.",
                       "next_move": {"move": "Confirm or edit the Thing mission", "why": "", "source": ""}})
    assert "Next move" not in said and said.endswith("until you confirm it.")


def test_the_engine_puts_a_next_move_on_every_open_mission(db):
    board = Missions(db, _Clock(), crm=_Crm()).board()
    coaching = next(r for r in board["missions"] if r["id"] == "coaching")
    assert coaching["next_move"]["move"] == "Ask your 2 trial clients to sign on as paying"
    assert coaching["next_move"]["source"] == "the coaching CRM"
    for r in board["missions"]:
        assert "next_move" in r


def test_a_slow_goal_is_not_asked_for_today():
    slow = _row(status="on_track", value=1, target=24, unit="books", pace={"need_per_day": 0.06})
    fast = _row(status="on_track", value=18, target=120, unit="miles", pace={"need_per_day": 0.7})
    assert next_move(slow, TODAY)["move"] == "1 more book, on the way to 24"
    assert next_move(fast, TODAY)["move"] == "1 more mile today, on the way to 120"
