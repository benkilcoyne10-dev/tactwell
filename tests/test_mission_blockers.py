"""Mission Control's blockers: what stands between a mission and a real status, read from its data only."""
from __future__ import annotations

from datetime import datetime

from basil.cos.missions import Missions, blockers


def _row(**kw):
    base = {"status": "on_track", "unit": "signatures", "target": 150, "target_note": "", "days_left": 20,
            "proposed": False}
    return {**base, **kw}


def test_no_data_no_target_overdue_deadline_and_proposal_each_block():
    assert blockers(_row(), {"value": 3}) == []
    assert blockers(_row(), None) == ["no signatures on file yet"]
    assert blockers(_row(target=None, target_note="the clerk's range plus 25%"), {"value": 3}) == \
        ["no target yet (the clerk's range plus 25%)"]
    assert blockers(_row(unit="list items"), {"value": 3, "overdue": 1}) == ["1 item past its date"]
    assert blockers(_row(), {"value": 3, "overdue": 2}) == ["2 items past their date"]
    assert blockers(_row(days_left=-3), {"value": 3}) == ["the deadline passed 3 days ago"]
    assert blockers(_row(days_left=-1), {"value": 3}) == ["the deadline passed 1 day ago"]
    assert blockers(_row(proposed=True), {"value": 3}) == ["waiting for your yes"]


def test_a_done_mission_has_no_blockers():
    assert blockers(_row(status="done", proposed=True, days_left=-5), None) == []


class _Clock:
    def now(self):
        return datetime(2026, 11, 28, 9, 0)


def test_every_mission_on_the_board_carries_blockers(db):
    board = Missions(db, _Clock()).board()  # no sources wired: every seed has no data and waits for the user
    for r in board["missions"]:
        assert "waiting for your yes" in r["blockers"]
        assert any(b.startswith("no ") for b in r["blockers"])
