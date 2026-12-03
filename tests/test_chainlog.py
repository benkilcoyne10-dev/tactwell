"""The gate log and the action log are hash-chained, and a break is reported."""
from __future__ import annotations

import pytest

from basil import chainlog
from basil.cos.securitywatch import check_logs
from basil.db import Database
from basil.gatelog import GateLog


def action(db, n: int) -> None:
    chainlog.append(db, "actions", {"ts": 1000.0 + n, "device": f"light {n}", "action": "on", "source": "user"})


def test_an_untouched_log_adds_up_and_old_rows_are_left_alone(db) -> None:
    db.execute("INSERT INTO actions(ts, device, action) VALUES(1, 'old', 'on')")  # from before the chain
    assert chainlog.verify(db, "actions") == ""
    for n in range(3):
        action(db, n)
    assert chainlog.verify(db, "actions") == "" and check_logs(db)["status"] == "ok"


@pytest.mark.parametrize("tamper", [
    "UPDATE actions SET action='off' WHERE id=2",
    "DELETE FROM actions WHERE id=2",
    "DELETE FROM actions WHERE id=1",
    "DELETE FROM actions WHERE id=3",
    "DELETE FROM actions",
    "INSERT INTO actions(ts, device, action) VALUES(1, 'x', 'on')",
    "DELETE FROM settings WHERE key='chain.actions'",
    "UPDATE settings SET value='{' WHERE key='chain.actions'",
])
def test_any_change_behind_basils_back_is_reported(db, tamper: str) -> None:
    for n in range(3):
        action(db, n)
    db.execute(tamper)
    assert chainlog.verify(db, "actions")
    found = check_logs(db)
    assert found["status"] == "bad" and "Action log" in found["detail"]
    action(db, 9)  # logging carries on, and a later row doesn't hide the break
    assert chainlog.verify(db, "actions")


def test_pruning_old_gate_rows_keeps_the_chain(db) -> None:
    clock = [1_000_000.0]
    log = GateLog(db, time_fn=lambda: clock[0])
    log.add({"event": "requested", "id": "a"})
    log.add({"event": "confirmed", "id": "a"})
    clock[0] += 100 * 86400
    log.add({"event": "requested", "id": "b"})
    assert [r["action_id"] for r in log.recent()] == ["b"]
    assert chainlog.verify(db, "gate_log") == ""


def test_owner_deleting_a_log_starts_a_new_chain(db) -> None:
    action(db, 1)
    db.execute("DELETE FROM actions")
    chainlog.reset(db, "actions")
    action(db, 2)
    assert chainlog.verify(db, "actions") == ""


def test_an_older_database_gains_the_column(tmp_path) -> None:
    path = tmp_path / "old.db"
    old = Database(path)
    old.execute("DROP TABLE actions")
    old.execute("CREATE TABLE actions(id INTEGER PRIMARY KEY, ts REAL, device TEXT, action TEXT, source TEXT)")
    old.close()
    new = Database(path)
    action(new, 1)
    assert chainlog.verify(new, "actions") == ""
    new.close()
