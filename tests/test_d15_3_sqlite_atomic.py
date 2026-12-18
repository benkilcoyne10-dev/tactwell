"""D15-3: deletes that span tables land whole or not at all, and a write killed halfway never damages the database.

A failure partway through (here a test trigger stands in for a crash, a full disk or a locked file) used to leave
half a delete behind: a person's notes gone but the person kept, a client gone but their forms and testimonials
left with no owner, health days gone but the body log kept.
"""
from __future__ import annotations

import os
import random
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time

import pytest

from basil.db import Database
from basil.keep import Keep
from basil.cos.crm import ClientCRM
from basil.cos.people import People
from basil.cos.testimonials import SCHEMA as TESTIMONIALS


def fail_on_delete(db: Database, table: str) -> None:
    db.execute(f"CREATE TRIGGER zz_fail BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'disk gave out'); END")


def test_removing_a_person_keeps_their_notes_if_it_fails(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "basil.db")
    people = People(db, clock, seed=())
    who = people.upsert("Sam Rivera", relation="friend")
    people.add_note(who["id"], "gift", "a good flashlight")
    before = db.one("SELECT COUNT(*) AS n FROM people")["n"]
    fail_on_delete(db, "people")
    with pytest.raises(sqlite3.IntegrityError):
        people.remove(who["id"])
    assert db.one("SELECT COUNT(*) AS n FROM people")["n"] == before
    assert db.one("SELECT COUNT(*) AS n FROM person_notes WHERE person_id=?", (who["id"],))["n"] == 1  # not half removed


def test_removing_a_client_takes_their_testimonials_or_nothing(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "basil.db")
    crm = ClientCRM(db, clock)
    db.conn.executescript(TESTIMONIALS)
    client = crm.add("Jordan Lee", stage="paying")
    db.execute("INSERT INTO testimonials(client_id, name, words, day) VALUES(?, 'Jordan Lee', 'Great coach', '2026-12-01')", (client["id"],))
    fail_on_delete(db, "testimonials")
    with pytest.raises(sqlite3.IntegrityError):
        crm.remove(client["id"])
    assert db.one("SELECT COUNT(*) AS n FROM clients")["n"] == 1  # the client is still there to delete again
    assert db.one("SELECT COUNT(*) AS n FROM testimonials")["n"] == 1


def test_deleting_health_days_is_all_or_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "basil.db")
    db.execute("INSERT INTO health_daily(date, steps) VALUES('2026-12-01', 4000)")
    db.execute("INSERT INTO body_log(date, weight_lb) VALUES('2026-12-01', 180)")
    keep = Keep(db, tmp_path / "workspace", tmp_path / "basil.db")
    token = keep.arm("health")["token"]
    fail_on_delete(db, "body_log")
    with pytest.raises(sqlite3.IntegrityError):
        keep.delete("health", token)
    assert db.one("SELECT COUNT(*) AS n FROM health_daily")["n"] == 1  # nothing went, so a retry deletes both
    assert db.one("SELECT COUNT(*) AS n FROM body_log")["n"] == 1


WRITER = textwrap.dedent('''
    import sys
    sys.path.insert(0, sys.argv[2])
    from basil.db import Database
    db = Database(sys.argv[1])
    db.execute("CREATE TABLE IF NOT EXISTS parent(id INTEGER PRIMARY KEY, n INTEGER NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS child(parent INTEGER NOT NULL, i INTEGER NOT NULL)")
    print("ready", flush=True)
    while True:
        with db.transaction():
            pid = db.execute("INSERT INTO parent(n) VALUES(20)").lastrowid
            for i in range(20):
                db.execute("INSERT INTO child(parent, i) VALUES(?, ?)", (pid, i))
''')


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_write_killed_halfway_leaves_a_whole_database(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "stress.db"
    script = tmp_path / "writer.py"
    script.write_text(WRITER, encoding="utf-8")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rnd = random.Random(15)
    for _ in range(25):
        proc = subprocess.Popen([sys.executable, "-B", str(script), str(path), root], stdout=subprocess.PIPE)
        assert proc.stdout is not None and proc.stdout.readline().strip() == b"ready"
        time.sleep(rnd.uniform(0.005, 0.08))
        proc.send_signal(signal.SIGKILL)
        proc.wait(10)
        proc.stdout.close()
        db = Database(path)
        assert db.one("PRAGMA integrity_check")["integrity_check"] == "ok"
        short = db.query("SELECT p.id FROM parent p LEFT JOIN child c ON c.parent = p.id GROUP BY p.id "
                         "HAVING COUNT(c.parent) != 20")
        assert short == []
        db.close()
    assert Database(path).one("SELECT COUNT(*) AS n FROM parent")["n"] > 0
