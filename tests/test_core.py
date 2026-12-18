"""Settings, .env parsing, PIN hashing, confirmations, the event bus, the clock, the DB and schemas."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from basil.clock import Clock
from basil.config import Settings, load_dotenv
from basil.db import Database
from basil.events import EventBus
from basil.security import ConfirmationError, ConfirmationManager, hash_pin, verify_pin
from basil.skills.schema import SchemaError, validate


# ------------------------------------------------------------------ config
def test_dotenv_parses_quotes_comments_and_export(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nexport A=1\nB="two words"\nC=three # note\nD=\'x#y\'\nbad line\nA=ignored\n')
    target: dict[str, str] = {"PRESET": "keep"}
    parsed = load_dotenv(env_file, target)
    assert parsed["B"] == "two words"
    assert target["A"] == "1"  # first value wins, existing keys are never overridden
    assert target["C"] == "three"
    assert target["D"] == "x#y"
    assert "bad line" not in target
    assert load_dotenv(tmp_path / "missing.env", target) == {}


def test_settings_from_env_defaults_and_overrides() -> None:
    s = Settings.from_env({}, dotenv=None)
    assert s.hardware_mode == "simulator"
    assert s.model == "claude-opus-5-5"
    assert s.effective_autonomy == "act"
    assert s.quiet_start == "22:00" and s.quiet_end == "08:00"
    live = Settings.from_env({"HARDWARE_MODE": "LIVE", "BASIL_AUTONOMY": "auto", "BASIL_API_TOKEN": "t",
                              "BASIL_QUIET_START": "23:00", "BASIL_CHECKIN_TIMES": "09:00,13:00"}, dotenv=None)
    assert live.hardware_mode == "live"
    assert live.effective_autonomy == "suggest"
    assert live.api_token == "t"
    assert live.quiet_start == "23:00"
    assert live.checkin_times == ("09:00", "13:00")


def test_settings_reject_bad_values() -> None:
    with pytest.raises(ValueError):
        Settings(hardware_mode="cloud")
    with pytest.raises(ValueError):
        Settings(autonomy="yolo")


def test_ensure_dirs(tmp_path: Path) -> None:
    s = Settings(data_dir=tmp_path / "d", workspace_dir=tmp_path / "d/w", skills_dir=tmp_path / "d/s")
    s.ensure_dirs()
    assert (tmp_path / "d" / "media").is_dir() and (tmp_path / "d/w").is_dir()
    assert s.db_path == tmp_path / "d" / "basil.db"


# ------------------------------------------------------------------ PIN and confirmations
def test_pin_hash_roundtrip() -> None:
    encoded = hash_pin("48213957")  # eight digits: four turned up in the random hex by chance
    assert encoded.startswith("pbkdf2_sha256$")
    assert "48213957" not in encoded
    assert verify_pin("48213957", encoded)
    assert not verify_pin("48213958", encoded)
    assert not verify_pin(None, encoded)
    assert not verify_pin("4821", "garbage")
    assert hash_pin("4821") != encoded  # salted


async def test_confirmation_needs_a_separate_turn_without_pin() -> None:
    ran: list[str] = []

    async def run() -> str:
        ran.append("x")
        return "unlocked"

    cm = ConfirmationManager()
    action = cm.request("unlock", "Unlock the front door", {"door": "front"}, run, turn_id=3)
    with pytest.raises(ConfirmationError, match="separate reply"):
        await cm.confirm(action.id, turn_id=3)
    with pytest.raises(ConfirmationError):
        await cm.confirm(action.id, turn_id=None)
    assert await cm.confirm(action.id, turn_id=4) == "unlocked"
    assert ran == ["x"]
    with pytest.raises(ConfirmationError, match="No pending"):
        await cm.confirm(action.id, turn_id=5)


async def test_confirmation_hud_button_and_autonomous_refusal() -> None:
    async def run() -> str:
        return "ok"

    cm = ConfirmationManager()
    a = cm.request("open_garage", "Open the garage", {}, run, turn_id=1)
    with pytest.raises(ConfirmationError, match="Autonomous"):
        await cm.confirm(a.id, source="autonomous", turn_id=9)
    with pytest.raises(ConfirmationError):
        await cm.confirm(a.id, source="scheduler", turn_id=9)
    assert await cm.confirm(a.id, source="hud_button") == "ok"


async def test_confirmation_pin_and_lockout() -> None:
    now = [1000.0]

    async def run() -> str:
        return "done"

    cm = ConfirmationManager(hash_pin("1234"), max_failures=3, lockout_s=60, time_fn=lambda: now[0])
    assert cm.pin_required
    a = cm.request("unlock", "Unlock", {}, run)
    for _ in range(3):
        with pytest.raises(ConfirmationError, match="PIN"):
            await cm.confirm(a.id, pin="0000")
    with pytest.raises(ConfirmationError, match="locked"):
        await cm.confirm(a.id, pin="1234")
    now[0] += 61
    assert await cm.confirm(a.id, pin="1234", turn_id=0) == "done"  # PIN replaces the separate-turn rule


async def test_confirmation_expiry_cancel_and_on_change() -> None:
    now = [0.0]
    changes: list[int] = []

    async def run() -> None:
        return None

    cm = ConfirmationManager(ttl_s=10, time_fn=lambda: now[0])
    cm.on_change = lambda: changes.append(1)
    a = cm.request("unlock", "Unlock", {}, run)
    b = cm.request("unlock", "Unlock back", {}, run)
    assert {x.id for x in cm.list_pending()} == {a.id, b.id}
    assert cm.cancel(b.id) and not cm.cancel(b.id)
    now[0] = 11
    assert cm.list_pending() == []
    assert len(changes) == 3
    assert a.to_dict()["description"] == "Unlock"


# ------------------------------------------------------------------ events
async def test_bus_patterns_history_wait_and_errors(bus: EventBus) -> None:
    got: list[str] = []

    async def async_handler(event) -> None:
        got.append("async:" + event.topic)

    def broken(event) -> None:
        raise RuntimeError("subscriber bug")

    unsub = bus.subscribe("device.*", lambda e: got.append(e.topic))
    bus.subscribe("device.*", async_handler)
    bus.subscribe("*", broken)
    await bus.publish("device.changed", {"x": 1})
    await bus.publish("brain.text", {})
    unsub()
    await bus.publish("device.changed", {"x": 2})
    assert got.count("device.changed") == 1
    assert "async:device.changed" in got
    assert [e.data["x"] for e in bus.history("device.*")] == [1, 2]

    waiter = asyncio.create_task(bus.wait_for("gym.*", predicate=lambda e: e.data.get("n") == 2, timeout=2))
    await asyncio.sleep(0)
    await bus.publish("gym.session_started", {"n": 1})
    await bus.publish("gym.session_started", {"n": 2})
    assert (await waiter).data["n"] == 2
    with pytest.raises(asyncio.TimeoutError):
        await bus.wait_for("never", timeout=0.05)


async def test_bus_spawn_and_close(bus: EventBus) -> None:
    started = asyncio.Event()

    async def forever() -> None:
        started.set()
        await asyncio.sleep(3600)

    bus.spawn(forever(), name="forever")
    await started.wait()
    await bus.close()


# ------------------------------------------------------------------ clock
def test_clock_freeze_advance_and_time_of_day() -> None:
    c = Clock("America/Chicago")
    assert not c.simulated
    c.freeze(datetime(2026, 11, 26, 13, 0))
    assert c.now().hour == 13
    c.advance(timedelta(minutes=90))
    assert (c.now().hour, c.now().minute) == (14, 30)
    c.set_time_of_day("02:00")
    assert c.now().hour == 2 and c.is_night()
    c.set_time_of_day("12:00")
    assert not c.is_night()
    c.reset()
    assert not c.simulated

    live = Clock()
    live.set_time_of_day("03:15")
    assert live.now().strftime("%H:%M") == "03:15"
    assert live.simulated


# ------------------------------------------------------------------ database
def test_db_settings_and_queries(db: Database) -> None:
    assert db.get_setting("missing", "d") == "d"
    db.set_setting("k", "v")
    db.set_setting("k", "v2")
    assert db.get_setting("k") == "v2"
    db.execute("INSERT INTO tasks(title, state, created_at, updated_at) VALUES ('t', 'working', 0, 0)")
    assert db.one("SELECT title FROM tasks")["title"] == "t"
    assert db.one("SELECT * FROM tasks WHERE id=999") is None
    assert len(db.query("SELECT * FROM tasks")) == 1


def test_db_migrates_old_memories_table(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, kind TEXT, content TEXT, tags TEXT, importance REAL,"
                 " source TEXT, key TEXT, embedding BLOB, created_at REAL, updated_at REAL, last_used REAL,"
                 " use_count INTEGER DEFAULT 0)")
    conn.execute("INSERT INTO memories(kind, content) VALUES ('fact', 'old fact')")
    conn.commit()
    conn.close()
    database = Database(path)
    row = database.one("SELECT * FROM memories")
    assert row["provenance"] == "stated" and row["status"] == "active" and row["evidence"] == ""
    database.close()


# ------------------------------------------------------------------ schema validation
def test_schema_validator() -> None:
    schema = {"type": "object", "required": ["door"], "additionalProperties": False,
              "properties": {"door": {"type": "string", "enum": ["front", "back"]},
                             "n": {"type": "integer", "minimum": 0, "maximum": 5},
                             "tags": {"type": "array", "items": {"type": "string"}}}}
    validate({"door": "front", "n": 3, "tags": ["a"]}, schema)
    validate({"door": "front", "n": 2.0}, schema)
    for bad in ({}, {"door": "side"}, {"door": "front", "n": 9}, {"door": "front", "n": True},
                {"door": "front", "x": 1}, {"door": "front", "tags": [1]}, {"door": 5}):
        with pytest.raises(SchemaError):
            validate(bad, schema)
    validate(None, {"type": ["string", "null"]})
    validate("anything", {})
