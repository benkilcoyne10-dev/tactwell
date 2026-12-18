"""A data folder that 0.1.6 filled opens in this version with nothing lost, renamed or reset.

tests/fixtures/data_016/ is frozen: basil.sql is the whole database of an invented person (Robin) after a few weeks on
0.1.6, made by running 0.1.6 itself and using its own pages (tasks, reminders, notes, house rules, settings, the
autonomy ladder, the house manual and facts, people, habits, open loops, a health import and a chat), plus one paired
phone whose key 0.1.6's own code made from a fixed, made-up value. Don't regenerate it to make a test pass: fix the
upgrade so the old data reads back.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from basil.app import BasilApp
from basil.clock import Clock
from basil.config import Settings

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "data_016"
EXPECTED = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))
# settings rows the app itself rewrites while it runs (a call counter, health beats, a self check): new values are fine
RUNNING_STATE = {"outbound.hosts", "hb.brain", "selfcheck.last", "selfcheck.last_day", "notify.last_raised",
                 "backup.manifest", "bond.met"}
# the switchboard settings 0.1.6 had; any other one is new in this version
OLD_SWITCHES = {"wit", "voice_speed", "night_volume", "quiet_hours", "autonomy", "garage_auto_close", "music_near",
                "spend_cap", "paid_background"}


def tables(path: Path) -> dict[str, dict[str, Any]]:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                           "AND name NOT LIKE 'sqlite_%'")]
        return {t: {"columns": [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')],
                    "rows": [dict(r) for r in con.execute(f'SELECT rowid AS _rowid, * FROM "{t}"')]}
                for t in names}
    finally:
        con.close()


def opened(settings: Settings, clock: Clock) -> BasilApp:
    return BasilApp(settings, None, clock=clock, background=False, mcp_config={})


@pytest.fixture
def real(settings: Settings) -> Settings:
    """The test settings with the sample rows off, as on a real PC."""
    return dataclasses.replace(settings, sample_data=False)


@pytest.fixture
def old_folder(real: Settings, tmp_path: Path) -> dict[str, dict[str, Any]]:
    """The data folder holds Robin's 0.1.6 database and files; returns what was in the database before 0.2.0 opened it."""
    db = Path(real.db_path)
    # the leftovers removed below are only ever this test's own: never a real data folder
    assert db.resolve().is_relative_to(tmp_path.resolve()), db
    db.parent.mkdir(parents=True, exist_ok=True)
    for leftover in db.parent.glob(db.name + "*"):
        leftover.unlink()
    con = sqlite3.connect(db)
    con.executescript((FIXTURE / "basil.sql").read_text(encoding="utf-8"))
    con.close()
    shutil.copy2(FIXTURE / "key_dates.yaml", db.parent / "key_dates.yaml")
    return tables(db)


@pytest.fixture
def upgraded(real: Settings, clock: Clock, old_folder: dict[str, Any]) -> Any:
    app = opened(real, clock)
    yield app
    app.db.conn.close()


def test_every_old_row_is_still_there_with_its_values(upgraded: BasilApp, old_folder: dict[str, Any]) -> None:
    now = tables(Path(upgraded.db.path))
    lost, changed = [], []
    for table, before in old_folder.items():
        assert table in now, f"the {table} table is gone"
        gone_cols = [c for c in before["columns"] if c not in now[table]["columns"]]
        assert not gone_cols, f"{table} lost columns {gone_cols}"
        after = {r["_rowid"]: r for r in now[table]["rows"]}
        for row in before["rows"]:
            other = after.get(row["_rowid"])
            if other is None:
                lost.append((table, row))
            elif table == "settings" and row["key"] in RUNNING_STATE:
                continue
            elif any(other[c] != row[c] for c in before["columns"]):
                changed.append((table, row, other))
    assert lost == [] and changed == []


def test_what_robin_set_reads_back(upgraded: BasilApp) -> None:
    values = upgraded.switchboard.values()
    assert {k: values[k] for k in ("wit", "voice_speed", "night_volume", "quiet_hours", "autonomy",
                                    "garage_auto_close", "spend_cap", "paid_background")} == {
        "wit": "off", "voice_speed": 1.2, "night_volume": 0.3, "quiet_hours": {"start": "21:45", "end": "06:30"},
        "autonomy": "suggest", "garage_auto_close": 20.0, "spend_cap": 2.5, "paid_background": "off"}
    assert upgraded.db.get_setting("assistant.name") == "Juniper"
    assert upgraded.db.get_setting("assistant.avatar") == "acorn"
    assert upgraded.ladder.level("reminders") == "ask" and upgraded.ladder.level("drafts") == "ask"
    off = upgraded.flags.off()
    assert "21-today-stays-fast" in off  # switched off by Robin
    assert {"23-spotify", "23-news-radar", "23-google-workspace"} <= set(off)  # off since the first start
    assert upgraded.needs_name() is False


def test_rules_notes_and_chat_history_are_kept(upgraded: BasilApp) -> None:
    rules = [r["content"] for r in upgraded.learning.rules()]
    assert rules == ["Never turn the hallway light on after 11 pm"]
    notes = {m["content"] for m in upgraded.memory.list(limit=50)}
    assert {"The spare house key is with the neighbour at number 12", "Robin prefers oat milk",
            "Bins go out on Tuesday night", "The dishwasher salt is under the sink"} <= notes
    said = [r["content"] for r in upgraded.db.query("SELECT content FROM episodes WHERE role='user' ORDER BY id")]
    assert "my sister Ada is visiting on the 27th" in said and "what should I make for dinner with leeks" in said
    assert len(upgraded.db.query("SELECT id FROM episodes")) == 8


def test_the_rest_of_robins_things_are_kept(upgraded: BasilApp) -> None:
    tasks = {t["title"]: t for t in upgraded.db.query("SELECT * FROM tasks")}
    assert set(tasks) == {"Fix the side gate latch", "Renew the library card", "Book the chimney sweep"}
    reminders = sorted(r["text"] for r in upgraded.db.query("SELECT text FROM reminders"))
    assert len(reminders) == 2
    things = {e["thing"] for e in upgraded.house_manual.entries()}
    assert {"furnace filter", "water shutoff"} <= things
    facts = {f["key"]: f.get("value") for f in upgraded.house_facts.list()["facts"]}
    assert facts["trash_day"] == "Tuesday night" and facts["wifi_router"] == "hall closet, top shelf"
    people = {p["name"]: p for p in upgraded.people.list()}
    assert "Sam Ortiz" in people
    assert [h["name"] for h in upgraded.habits.list()] == ["Stretch", "Read 20 pages"]
    assert upgraded.habits.days("stretch") == {"2026-12-17"}
    assert {r["what"] for r in upgraded.loops.list()} == {"Return the ladder", "Send the recipe"}
    days = {r["date"]: r["steps"] for r in upgraded.db.query("SELECT date, steps FROM health_daily")}
    assert days == {"2026-11-30": 8412, "2026-12-01": 5120, "2026-12-02": 10233}


def test_a_paired_phone_still_signs_in(upgraded: BasilApp) -> None:
    assert upgraded.device_keys.check(EXPECTED["paired_phone_key"])
    assert not upgraded.device_keys.check("bdk_a-key-that-was-never-made")


def test_new_settings_get_what_a_new_install_gets(upgraded: BasilApp, real: Settings, clock: Clock,
                                                   tmp_path: Path) -> None:
    fresh_settings = dataclasses.replace(real, data_dir=tmp_path / "fresh", workspace_dir=tmp_path / "fresh" / "ws",
                                         skills_dir=tmp_path / "fresh" / "skills")
    fresh_settings.ensure_dirs()
    fresh = opened(fresh_settings, clock)
    try:
        new_keys = set(upgraded.switchboard.values()) - OLD_SWITCHES
        assert new_keys, "this version adds settings, so there is something to check"
        assert {k: upgraded.switchboard.values()[k] for k in new_keys} == {k: fresh.switchboard.values()[k]
                                                                         for k in new_keys}
    finally:
        fresh.db.conn.close()


def test_new_settings_that_act_on_their_own_start_safe(upgraded: BasilApp) -> None:
    values = upgraded.switchboard.values()
    assert values["request_stats"] == "off"  # counting requests waits for a yes
    # the sensor lights and leaving/arriving only switch what the house map lists, and 0.1.6's map lists nothing
    home_map = getattr(upgraded.hardware.home, "map", None) or {}
    assert not any(home_map.get(k) for k in ("lights_on_motion", "lights_on_door", "leave_off", "arrive_on"))
    assert values["paid_background"] == "off"
