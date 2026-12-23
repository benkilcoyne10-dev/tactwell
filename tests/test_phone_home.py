"""The phone's home screen, server side: what was handled in the last day, and the words so far while talking."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

from basil.cos import inbox as inbox_mod
from basil.cos.ownwork import own_work
from basil.undo import SCHEMA as UNDO_SCHEMA
from tests.test_phone_app import make

NOW = datetime(2026, 11, 26, 9, 0).timestamp()
HOUR = 3600


def _db(db: Any) -> Any:
    db.conn.executescript(inbox_mod.SCHEMA_SQL)
    db.conn.executescript(UNDO_SCHEMA)
    return db


def _at(hours_ago: float) -> str:
    return datetime.fromtimestamp(NOW - hours_ago * HOUR).isoformat(timespec="minutes")


def test_handled_reads_the_last_day_and_offers_only_undos_that_work(db) -> None:  # type: ignore[no-untyped-def]
    db = _db(db)
    for i, (hours, status) in enumerate(((1, "pending"), (2, "undone"), (8, "pending")), start=1):
        db.execute("INSERT INTO undo_journal(id, ts, kind, label, status) VALUES(?,?,?,?,?)",
                   (i, NOW - hours * HOUR, "house", "x", status))
    done = [{"at": _at(1), "text": "Turned the porch light off", "undo_id": 1},
            {"at": _at(2), "text": "Moved a reminder", "undo_id": 2},  # already undone
            {"at": _at(8), "text": "Set the thermostat", "undo_id": 3},  # past the undo window
            {"at": _at(30), "text": "Too old"}, {"at": "bad", "text": "No time"}]
    db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES('Compare movers','done',0,0,?)",
               (NOW - 3 * HOUR,))
    for i, (status, summary) in enumerate((("quiet", "a sale"), ("open", "a bill"), ("quiet", "(not triaged)"), ("new", ""))):
        db.execute("INSERT INTO inbox_items(msg_id, status, summary, created_at) VALUES(?,?,?,?)",
                   (str(i), status, summary, NOW - HOUR))
    out = own_work(db, done, lambda: NOW)
    assert out["own"] == [{"text": "Turned the porch light off", "undo_id": 1}, {"text": "Moved a reminder"},
                          {"text": "Set the thermostat"}, {"text": "Finished: Compare movers"}]
    assert out["more"] == 1 and out["items"] == []  # the mail line waits behind "more"
    assert own_work(db, [], lambda: NOW)["own"][-1]["text"] == "Read 2 new emails: 1 needs you"


def test_a_quiet_day_claims_nothing(db) -> None:  # type: ignore[no-untyped-def]
    assert own_work(_db(db), [], lambda: NOW) == {"items": [], "more": 0, "own": []}


async def test_words_so_far_are_only_words(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil, client = await make(settings, clock, "turn off the kitchen", "never asked")
    said: list[Any] = []
    basil.bus.subscribe("voice.transcript", lambda e: said.append(e))
    try:
        before = basil.db.one("SELECT COUNT(*) AS n FROM episodes")["n"]
        assert await (await client.post("/api/voice/partial", data=b"RIFFhalf")).json() == {"text": "turn off the kitchen"}
        assert said == [] and basil.db.one("SELECT COUNT(*) AS n FROM episodes")["n"] == before
        assert await (await client.post("/api/voice/partial", data=b"")).json() == {"text": ""}
        assert await (await client.post("/api/voice/partial", data=b"x" * 1_000_000)).json() == {"text": ""}

        gate = asyncio.Event()

        class Slow:
            async def transcribe(self, audio: bytes) -> str:
                await gate.wait()
                return "slow"

        basil.voice.stt = Slow()
        first = asyncio.create_task(client.post("/api/voice/partial", data=b"RIFFone"))
        await asyncio.sleep(0.05)
        assert await (await client.post("/api/voice/partial", data=b"RIFFtwo")).json() == {"text": ""}  # one at a time
        gate.set()
        assert await (await first).json() == {"text": "slow"}

        class Broken:
            async def transcribe(self, audio: bytes) -> str:
                raise RuntimeError("no engine")

        basil.voice.stt = Broken()
        assert await (await client.post("/api/voice/partial", data=b"RIFFx")).json() == {"text": ""}
        # the phone's list and the Today card are two addresses: the phone's one is own_work, over HTTP too
        basil.db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES('Compare movers','done',0,0,?)",
                         (time.time() - 60,))
        assert (await (await client.get("/api/handled/own")).json())["own"] == [{"text": "Finished: Compare movers"}]
        assert (await (await client.get("/api/handled")).json())["own"] == []
    finally:
        await client.close()
        await basil.stop()


async def test_no_address_is_registered_twice(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """The first of two handlers wins without a word and the second feature is never seen (Handled for you, 0.2.3)."""
    basil, client = await make(settings, clock, "x", "ok")
    try:
        seen = [(r.method, r.resource.canonical) for r in client.app.router.routes() if r.resource and r.method != "HEAD"]
        assert [k for k in set(seen) if seen.count(k) > 1] == []
    finally:
        await client.close()
        await basil.stop()


def test_the_today_card_offers_only_undos_that_work(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.autonomy.ladder import AutonomyLadder
    from basil.cos.handled import Handled

    ladder, now = AutonomyLadder(_db(db), clock), clock.now().timestamp()
    for i, (hours, status) in enumerate(((1, "pending"), (2, "undone"), (8, "pending")), start=1):
        db.execute("INSERT INTO undo_journal(id, ts, kind, label, status) VALUES(?,?,?,?,?)",
                   (i, now - hours * HOUR, "house", "x", status))
        ladder.record("house", f"job {i}", i)
    own = Handled(db, clock, ladder=ladder, time_fn=lambda: now).view()["own"]
    assert {o["text"]: o["undo_id"] for o in own} == {"job 1": 1, "job 2": None, "job 3": None}
