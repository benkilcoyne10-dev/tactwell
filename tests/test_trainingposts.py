"""Content from real training (BACKLOG §23): post drafts from the user's logged sets, never posted, never invented."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from basil.cos.lifts import LiftLog
from basil.cos.trainingposts import TrainingPosts, register_trainingpost_tools, spoken


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, p: str) -> Path:
        return self.root / p

    def write(self, p: str, text: str) -> None:
        self.path(p).parent.mkdir(parents=True, exist_ok=True)
        self.path(p).write_text(text, encoding="utf-8")


@pytest.fixture
def lifts(tmp_path, clock):  # type: ignore[no-untyped-def]
    from basil.db import Database

    return LiftLog(Database(tmp_path / "t.db"), clock)


def log(lifts: LiftLog, day: str, exercise: str, weight: float, reps: int) -> None:
    lifts.db.execute("INSERT INTO lift_sets(day, exercise, weight, reps, created_at) VALUES(?,?,?,?,?)",
                     (day, exercise, weight, reps, float(len(lifts.db.query("SELECT id FROM lift_sets")))))


def seed(lifts: LiftLog) -> None:
    log(lifts, "2026-11-19", "squat", 215, 5)
    log(lifts, "2026-11-19", "pull-up", 0, 8)
    log(lifts, "2026-11-26", "squat", 205, 5)
    log(lifts, "2026-11-26", "squat", 225, 5)
    log(lifts, "2026-11-26", "pull-up", 0, 10)
    log(lifts, "2026-11-26", "unlabeled", 135, 8)  # a Garmin set not named yet: left out


def test_facts_are_only_the_logged_numbers(lifts) -> None:  # type: ignore[no-untyped-def]
    seed(lifts)
    f = TrainingPosts(lifts).facts()
    assert f["day"] == "2026-11-26"
    assert [x["exercise"] for x in f["lifts"]] == ["squat", "pull-up"]
    squat, pull = f["lifts"]
    assert squat == {"exercise": "squat", "sets": 2, "top": "225×5", "change": "+10 lb on the top set since 2026-11-19",
                     "pr": True}
    assert pull["change"] == "+2 reps on the top set since 2026-11-19" and pull["pr"] is False  # bodyweight: no PR
    assert TrainingPosts(lifts).facts("2026-11-19")["lifts"][0]["change"] == ""  # nothing before it


def test_draft_saves_to_the_workspace_with_one_line_for_owner(lifts, tmp_path) -> None:  # type: ignore[no-untyped-def]
    seed(lifts)
    ws = Workspace(tmp_path / "ws")
    d = TrainingPosts(lifts, ws).draft()
    assert d["saved"] and d["path"] == "drafts/2026-11-26-training-post.md"
    text = ws.path(d["path"]).read_text(encoding="utf-8")
    assert "Not posted" in text and text.count("[") == 1  # the one line only the user can write
    assert d["text"].startswith("New best on squat Thursday: 225×5.")  # 2026-11-26, named by its own day
    assert "- Squat: 2 sets, top 225×5 (+10 lb on the top set since 2026-11-19)" in d["text"]
    assert "135" not in d["text"]  # the unnamed Garmin set
    assert TrainingPosts(lifts, ws).draft()["path"] == "drafts/2026-11-26-training-post-2.md"  # never overwrites
    assert "new best on squat" in spoken(d) and "Nothing's posted" in spoken(d)


def test_no_sets_means_no_draft(lifts) -> None:  # type: ignore[no-untyped-def]
    d = TrainingPosts(lifts).draft()
    assert d["saved"] is False and "text" not in d
    assert spoken(d) == "There are no logged sets to write a post from yet."


def test_a_flat_day_says_so_plainly(lifts) -> None:  # type: ignore[no-untyped-def]
    log(lifts, "2026-11-20", "bench press", 185, 5)
    log(lifts, "2026-11-27", "bench press", 185, 5)
    d = TrainingPosts(lifts).draft()
    assert d["text"].startswith("Friday's session: 1 lift") and "Not every day is a jump" in d["text"]


def test_tool_and_request_phrases(lifts, tmp_path) -> None:  # type: ignore[no-untyped-def]
    seed(lifts)
    tools: dict[str, Any] = {}
    register_trainingpost_tools(SimpleNamespace(register=lambda t: tools.__setitem__(t.name, t)),
                                TrainingPosts(lifts, Workspace(tmp_path / "ws")))
    t = tools["training_post_draft"]
    out = asyncio.run(t.handler({}, SimpleNamespace(source="chat")))
    assert out["saved"] and "never post" in out["note"]
    assert asyncio.run(t.handler({"day": "yesterday"}, None)) == {"error": "day is YYYY-MM-DD"}


def test_a_plural_name_is_the_same_lift_for_a_new_best() -> None:
    import sqlite3

    from basil.cos.trainingposts import TrainingPosts

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE lift_sets(id INTEGER PRIMARY KEY, day, exercise, weight, reps, created_at)")
    conn.executemany("INSERT INTO lift_sets(day, exercise, weight, reps, created_at) VALUES(?,?,?,?,0)",
                     [("2026-11-01", "squats", 315, 5), ("2026-11-15", "squat", 225, 5)])

    class Db:
        def one(self, sql, args=()):  # type: ignore[no-untyped-def]
            return conn.execute(sql, args).fetchone()

        def query(self, sql, args=()):  # type: ignore[no-untyped-def]
            return conn.execute(sql, args).fetchall()

    lifts = type("Lifts", (), {"db": Db(), "last_session": lambda self, ex, day: None})()
    [lift] = TrainingPosts(lifts).facts("2026-11-15")["lifts"]
    assert lift["pr"] is False
