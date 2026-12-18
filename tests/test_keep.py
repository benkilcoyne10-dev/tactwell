"""What I keep: counts and date ranges per kind, export without blobs, and delete only on two taps."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.db import Database
from basil.keep import ARM_SECONDS, KINDS, Keep
from basil.server import create_app
from tests.conftest import FakeAnthropic


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 28, 4, 0).timestamp()

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def keep(tmp_path: Path):  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "k.db")
    nov1, nov20 = datetime(2026, 11, 1, 9).timestamp(), datetime(2026, 11, 20, 9).timestamp()
    for i, ts in enumerate((nov1, nov20)):
        db.execute("INSERT INTO memories(kind, content, created_at, updated_at, embedding) VALUES ('fact', ?, ?, ?, ?)",
                   (f"m{i}", ts, ts, b"\x00\x01"))
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES (?, 'hud', 'user', 'hi')", (nov1,))
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES (?, 'zz-test-1', 'user', 'test')", (nov20,))
    for d in ("2026-10-15", "2026-11-27"):
        db.execute("INSERT INTO health_daily(date, steps) VALUES (?, 9000)", (d,))
    db.execute("INSERT INTO workouts(date, kind) VALUES ('2026-11-26', 'run')")
    db.execute("CREATE TABLE IF NOT EXISTS mindmap_nodes(id INTEGER PRIMARY KEY, status TEXT, source_ref TEXT)")
    db.execute("INSERT INTO mindmap_nodes(status, source_ref) VALUES ('active', 'memory:1'), ('active', 'calendar:x')")
    ws = tmp_path / "ws"
    (ws / "notes").mkdir(parents=True)
    (ws / "notes" / "a.md").write_text("first note", encoding="utf-8")
    clock = Clock()
    k = Keep(db, ws, tmp_path / "k.db", now=clock)
    k.clock = clock  # type: ignore[attr-defined]
    yield k
    db.close()


def by_key(inv: dict) -> dict:  # type: ignore[type-arg]
    return {k["key"]: k for k in inv["kinds"]}


def test_counts_and_ranges(keep: Keep) -> None:
    kinds = by_key(keep.inventory())
    assert set(kinds) == set(KINDS)
    assert kinds["memories"]["count"] == 2
    assert (kinds["memories"]["first"], kinds["memories"]["last"]) == ("2026-11-01", "2026-11-20")
    assert kinds["health"]["count"] == 2 and kinds["health"]["first"] == "2026-10-15"
    assert kinds["workouts"]["count"] == 1
    assert kinds["notes"]["count"] == 1 and not kinds["notes"]["deletable"]
    assert kinds["inbox"]["count"] == 0  # table not created in this db: zero, not an error
    for k in kinds.values():
        assert k["what"] and k["where"]




def test_test_traffic_never_counts_as_conversations(keep: Keep) -> None:
    conv = by_key(keep.inventory())["conversations"]
    assert conv["count"] == 1 and conv["last"] == "2026-11-01"


def test_export_drops_blobs(keep: Keep) -> None:
    out = keep.export("memories")
    assert out["count"] == 2 and all("embedding" not in r for r in out["rows"])
    notes = keep.export("notes")
    assert notes["rows"][0]["text"] == "first note"
    assert all(r["session"] != "zz-test-1" for r in keep.export("conversations")["rows"])


def test_delete_needs_two_taps(keep: Keep) -> None:
    with pytest.raises(PermissionError):
        keep.delete("memories", "")  # no first tap
    armed = keep.arm("memories")
    assert armed["count"] == 2 and "can't be undone" in armed["ask"]
    with pytest.raises(PermissionError):
        keep.delete("memories", "guess")  # wrong token, and it disarms
    with pytest.raises(PermissionError):
        keep.delete("memories", armed["token"])  # the right token no longer works after a wrong one
    assert by_key(keep.inventory())["memories"]["count"] == 2
    armed = keep.arm("memories")
    out = keep.delete("memories", armed["token"])
    assert out["deleted"] == 2 and by_key(keep.inventory())["memories"]["count"] == 0
    nodes = keep.db.query("SELECT status, source_ref FROM mindmap_nodes ORDER BY id")
    assert nodes == [{"status": "archived", "source_ref": "memory:1"}, {"status": "active", "source_ref": "calendar:x"}]
    with pytest.raises(PermissionError):
        keep.delete("memories", armed["token"])  # once only


def test_confirmation_expires(keep: Keep) -> None:
    armed = keep.arm("health")
    keep.clock.t += ARM_SECONDS + 1  # type: ignore[attr-defined]
    with pytest.raises(PermissionError):
        keep.delete("health", armed["token"])
    assert by_key(keep.inventory())["health"]["count"] == 2


def test_token_is_per_kind(keep: Keep) -> None:
    armed = keep.arm("health")
    with pytest.raises(PermissionError):
        keep.delete("workouts", armed["token"])
    assert by_key(keep.inventory())["workouts"]["count"] == 1


def test_conversation_delete_spares_test_rows(keep: Keep) -> None:
    keep.delete("conversations", keep.arm("conversations")["token"])
    assert keep.db.one("SELECT COUNT(*) AS n FROM episodes")["n"] == 1  # the zz-test row isn't the user's to see or wipe


def test_notes_cannot_be_bulk_deleted(keep: Keep) -> None:
    with pytest.raises(PermissionError):
        keep.arm("notes")


def test_unknown_kind(keep: Keep) -> None:
    with pytest.raises(KeyError):
        keep.kind("passwords")


def test_no_model_tool_reaches_it() -> None:
    root = Path(__file__).resolve().parents[1] / "basil"
    users = [p.name for p in root.rglob("*.py") if "keep.delete(" in p.read_text(encoding="utf-8") or
             ".keep.arm(" in p.read_text(encoding="utf-8")]
    assert users == ["server.py"]


async def test_api_round_trip(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        basil.db.execute("INSERT INTO workouts(date, kind) VALUES ('2026-11-25', 'lift')")
        inv = await (await client.get("/api/keep")).json()
        assert by_key(inv)["workouts"]["count"] >= 1
        exp = await client.get("/api/keep/workouts/export")
        assert exp.status == 200 and "attachment" in exp.headers["Content-Disposition"]
        first = await client.post("/api/keep/workouts/delete", json={})
        armed = await first.json()
        assert first.status == 200 and armed["token"] and "deleted" not in armed
        bad = await client.post("/api/keep/workouts/delete", json={"token": "nope"})
        assert bad.status == 409
        armed = await (await client.post("/api/keep/workouts/delete", json={})).json()
        done = await (await client.post("/api/keep/workouts/delete", json={"token": armed["token"]})).json()
        assert done["deleted"] >= 1
        assert (await client.post("/api/keep/notes/delete", json={})).status == 409
        assert (await client.get("/api/keep/passwords/export")).status == 404
    finally:
        await client.close()
        await basil.stop()


async def test_the_list_is_counted_off_the_event_loop(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    seen: list[int] = []
    real = basil.keep.inventory
    basil.keep.inventory = lambda: (seen.append(threading.get_ident()), real())[1]  # type: ignore[method-assign]
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await client.get("/api/keep")).status == 200
        assert seen and seen[0] != threading.get_ident()
    finally:
        await client.close()
        await basil.stop()
