import threading

import pytest

from basil.db import Database
from basil.integrations.health import HealthStore


def days(db):
    return [r["date"] for r in db.query("SELECT date FROM health_daily ORDER BY date")]


def test_import_commits_once():
    db = Database(":memory:")
    sql: list[str] = []
    db.conn.set_trace_callback(sql.append)
    out = HealthStore(db).import_csv_text("date,steps\n2026-11-29,100\n2026-11-30,200\n")
    assert out["rows"] == 2 and days(db) == ["2026-11-29", "2026-11-30"]
    assert sum(s == "COMMIT" for s in sql) == 1 and not db.conn.in_transaction


def test_failed_import_leaves_everything_as_it_was():
    db = Database(":memory:")
    store = HealthStore(db)
    store.upsert_daily("2026-11-01", source="demo", steps=1)
    with pytest.raises(ValueError):
        store.import_csv_text("name,steps\nx,1\n")  # no date column
    assert days(db) == ["2026-11-01"] and not db.conn.in_transaction


def test_other_threads_wait_and_nested_transactions_join():
    db = Database(":memory:")
    other = threading.Thread(target=db.set_setting, args=("k", "other"))
    with pytest.raises(RuntimeError):
        with db.transaction():
            with db.transaction():
                db.set_setting("mine", "1")
            other.start()
            other.join(0.2)
            assert other.is_alive()  # its write can't slip into this transaction
            raise RuntimeError("stop")
    other.join(2)
    assert db.get_setting("k") == "other" and db.get_setting("mine") is None
