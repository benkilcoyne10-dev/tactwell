"""Basil suggests his own upgrades: findings from a mocked week of conversations, the roadmap lines, once a week,
and suggestions only built once the user stars them. Temp BACKLOG files only."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from basil.cos.upgrades import TAG, UpgradeScout, is_suggested
from basil.db import Database
from basil.roadmap import parse, pick_next

NOW = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.t = now

    def now(self) -> datetime:
        return self.t


def ep(db: Database, days_ago: float, session: str, role: str, content: str, meta: dict | None = None) -> None:
    db.execute("INSERT INTO episodes(ts, session, role, content, meta) VALUES(?,?,?,?,?)",
               ((NOW - timedelta(days=days_ago)).timestamp(), session, role, content, json.dumps(meta or {})))


def week(db: Database) -> None:
    for d in (1, 2, 3):  # the same ask on three days
        ep(db, d, "console", "user", "Basil, what's the Northside High gym schedule this week?")
        ep(db, d, "console", "assistant", "Here it is...", {"tools": ["web_search"], "failed": []})
    for d in (1, 1.5, 4):  # a flaky tool
        ep(db, d, "phone", "assistant", "Sorry, that didn't work.", {"tools": ["flight_status"],
                                                                     "failed": ["flight_status"]})
    for d in (2, 5):  # a capability gap
        ep(db, d, "phone", "user", "order more creatine from Amazon")
        ep(db, d, "phone", "assistant", "I can't place orders, but here's the link.")
    for d in (1, 2, 3):  # small talk is never a feature request
        ep(db, d, "voice", "user", "Good morning!")
        ep(db, d, "voice", "assistant", "Morning. I can't see your sleep yet, Garmin hasn't synced.")
    ep(db, 1, "zz-test-x", "user", "what's the Northside High gym schedule this week?")  # test sessions never count
    ep(db, 9, "console", "user", "what's the Northside High gym schedule this week?")  # outside the week


def test_findings(tmp_path: Path) -> None:
    db = Database(tmp_path / "u.db")
    week(db)
    found = UpgradeScout(db, Clock(), None).findings()
    kinds = {f["kind"]: f for f in found}
    assert set(kinds) == {"repeat", "tool_error", "cant"}
    assert "asked 3× on 3 days" in kinds["repeat"]["evidence"]  # the zz-test and 9-day-old asks left out
    assert kinds["tool_error"]["name"] == "Fix the flight_status tool"
    assert "order more creatine" in kinds["cant"]["evidence"]


def test_repeats_no_fast_path_could_answer_are_left_out(tmp_path: Path) -> None:
    db = Database(tmp_path / "u.db")
    for d in (1, 2, 3):
        ep(db, d, "voice", "user", "explain in four sentences why the sky is blue.")  # no tool: only a model can
        ep(db, d, "voice", "assistant", "Sunlight scatters...", {"tools": [], "failed": []})
        ep(db, d, "console", "user", "About 'GitHub scout: 4 ideas': let's try idea 4")  # a reply to one card
        ep(db, d, "console", "assistant", "Added.", {"tools": ["update_task"], "failed": []})
    assert UpgradeScout(db, Clock(), None).findings() == []


def test_suggest_appends_unstarred_items_once(tmp_path: Path) -> None:
    db = Database(tmp_path / "u.db")
    week(db)
    backlog = tmp_path / "BACKLOG.md"
    backlog.write_text("# Roadmap\n\n## 21. Overnight queue\n- [ ] [BUILD] **Old**: x. {S, NOW} ★★\n", encoding="utf-8")
    scout = UpgradeScout(db, Clock(), backlog)
    added = scout.suggest()
    assert len(added) == 3 and all(TAG in line and "★" not in line and "Evidence:" in line for line in added)
    items = parse(backlog.read_text(encoding="utf-8"))[0]["items"]
    assert len(items) == 4 and all(is_suggested(i) for i in items[1:]) and items[1]["kind"] == "build"
    assert scout.suggest() == []  # never suggested twice


def test_suggestions_wait_for_a_star(tmp_path: Path) -> None:
    text = ("## 21. Q\n- [ ] [BUILD] **Fix the flight_status tool**: it failed. Evidence: 3x. (suggested by Basil) "
            "{S, NOW}\n- [ ] [BUILD] **Real item**: yes. {M, DEC}\n")
    sections = parse(text)
    item, _ = pick_next(sections, now=NOW.replace(tzinfo=None))
    assert item["name"] == "Real item"  # the suggestion, though smaller and sooner, waits
    item, why = pick_next(sections, starred=["21-fix-the-flight-status-tool"], now=NOW.replace(tzinfo=None))
    assert item["name"] == "Fix the flight_status tool" and why == "the user starred it"
    only = parse("## 21. Q\n- [ ] [BUILD] **S**: s. (suggested by Basil) {S, NOW}\n")
    assert pick_next(only, now=NOW.replace(tzinfo=None)) == (None, "nothing open")


async def test_once_a_week(tmp_path: Path) -> None:
    db = Database(tmp_path / "u.db")
    week(db)
    backlog = tmp_path / "BACKLOG.md"
    backlog.write_text("## 21. Q\n", encoding="utf-8")
    clock = Clock()
    scout = UpgradeScout(db, clock, backlog)
    assert len(await scout.weekly()) == 3
    db.execute("DELETE FROM episodes")
    ep(db, 0, "console", "user", "x")
    assert await scout.weekly() == []  # same ISO week
    clock.t = NOW + timedelta(days=7)
    assert await scout.weekly() == []  # a new week, nothing new to suggest
    assert db.get_setting("upgrades.week") == "2026-W49"


def test_a_lapsed_sign_in_or_an_unlinked_room_is_not_a_broken_tool(tmp_path: Path) -> None:
    db = Database(tmp_path / "b.db")
    for d in (1, 2, 3):
        ep(db, d, "console", "assistant", "The Google sign-in has expired, so I can\u2019t read it.",
           {"failed": ["calendar_events"]})
        ep(db, d, "console", "assistant", "They aren\u2019t linked to any lights yet.", {"failed": ["set_light"]})
        ep(db, d, "console", "assistant", "That didn't work.", {"failed": ["flight_status"]})
    names = [f["name"] for f in UpgradeScout(db, Clock(), None).findings() if f["kind"] == "tool_error"]
    assert names == ["Fix the flight_status tool"]
