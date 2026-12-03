"""Clean slate: overdue tasks re-dated one a working day, quiet ones listed, three first; the user's yes; undo."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

from basil.cos.board import TaskBoard
from basil.cos.cleanslate import CleanSlate, next_workdays, plan, register_clean_slate_tools

NOW = datetime(2026, 12, 4, 9, 0)  # a Friday
DAY = 86400


def T(i: int, title: str, due: str = "", state: str = "working", age_days: float = 1, **kw: str) -> dict:  # type: ignore[type-arg]
    return {"id": i, "title": title, "due": due, "state": state, "updated_at": NOW.timestamp() - age_days * DAY, **kw}


def test_workdays_skip_the_weekend() -> None:
    assert next_workdays(date(2026, 12, 4), 3) == [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)]


def test_plan_spreads_overdue_lists_quiet_and_picks_three() -> None:
    tasks = [T(1, "Order the HA Green", "2026-12-01"), T(2, "Call the clerk", "2026-11-28"),
             T(3, "Old idea", age_days=30), T(4, "Answer Dana", state="waiting_on_you", question="?", default_answer="y"),
             T(5, "Write flyer", "2026-12-10"), T(6, "Done thing", "2026-11-01", state="done")]
    p = plan(tasks, NOW.date(), NOW.timestamp())
    assert [(m["id"], m["to"]) for m in p["moves"]] == [(2, "2026-12-07"), (1, "2026-12-08")]  # most overdue first
    assert p["quiet"] == [{"id": 3, "title": "Old idea"}]
    assert [t["title"] for t in p["three"]] == ["Answer Dana", "Call the clerk", "Order the HA Green"]
    assert p["line"].startswith("Clean slate: 2 tasks past their date get new dates") and "1 quiet for 3+ weeks" in p["line"]
    assert plan([T(1, "Fine", "2026-12-20")], NOW.date(), NOW.timestamp())["line"].startswith("Already clean")


class FakeClock:
    def now(self) -> datetime:
        return NOW


async def test_apply_needs_you_and_undo_puts_dates_back(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    board = TaskBoard(db)
    a = await board.add("Call the clerk", due="2026-11-28")
    b = await board.add("Order the HA Green", due="2026-12-01")
    slate = CleanSlate(db, board, FakeClock())
    registry = ToolRegistry()
    register_clean_slate_tools(registry, slate)
    tool = registry.get("clean_slate")
    preview = await tool.handler({}, SimpleNamespace(source="voice"))
    assert len(preview["moves"]) == 2 and board.get(a["id"])["due"] == "2026-11-28"  # a plan changes nothing
    refused = await tool.handler({"action": "apply"}, SimpleNamespace(source="autonomous"))
    assert "only the user" in refused["error"] and board.get(a["id"])["due"] == "2026-11-28"
    await tool.handler({"action": "apply"}, SimpleNamespace(source="voice"))
    assert board.get(a["id"])["due"] == "2026-12-07" and board.get(b["id"])["due"] == "2026-12-08"
    await board.update(b["id"], due="2026-12-20")  # The user changed one since: undo leaves it alone
    out = await tool.handler({"action": "undo"}, SimpleNamespace(source="voice"))
    assert out["put_back"] == 1 and board.get(a["id"])["due"] == "2026-11-28"
    assert board.get(b["id"])["due"] == "2026-12-20"
    assert (await slate.undo())["line"] == "No clean slate to undo."


async def test_quiet_tasks_are_parked_out_of_lists_and_undo_brings_them_back(db) -> None:  # type: ignore[no-untyped-def]
    clock = {"t": NOW.timestamp() - 30 * DAY}
    board = TaskBoard(db, time_fn=lambda: clock["t"])
    old = await board.add("Old idea")
    kept = await board.add("Old idea the user moved back")
    clock["t"] = NOW.timestamp()
    fresh = await board.add("Write flyer")
    slate = CleanSlate(db, board, FakeClock())
    p = slate.plan()
    assert "2 quiet for 3+ weeks parked (out of your list, nothing deleted)" in p["line"]
    assert board.get(old["id"])["state"] == "working"  # the plan changes nothing
    out = await slate.apply()
    assert sorted(out["parked"]) == sorted([old["id"], kept["id"]])
    assert [t["id"] for t in board.list()] == [fresh["id"]]  # parked tasks are out of the list
    assert {t["id"] for t in board.list(include_done=True)} == {fresh["id"]}  # the HUD's list too
    assert {t["id"] for t in board.list("parked")} == {old["id"], kept["id"]}  # but there when asked for
    assert board.counts()["parked"] == 2 and board.get(old["id"]) is not None  # nothing deleted
    await board.update(kept["id"], state="working")  # The user moved one back himself: undo leaves it alone
    await board.update(kept["id"], state="done")
    undone = await slate.undo()
    assert undone["unparked"] == 1 and undone["line"] == "Put back 0 dates and 1 parked task back on your list."
    assert board.get(old["id"])["state"] == "working" and board.get(kept["id"])["state"] == "done"


def test_list_tasks_tool_can_ask_for_parked() -> None:
    from basil.cos.board import TASK_STATES

    assert "parked" in TASK_STATES  # list_tasks and update_task take it through their enum


class DbNotes:  # the Notifier's read and mark-seen, on the real notifications table
    def __init__(self, db):  # type: ignore[no-untyped-def]
        self.db = db

    def list(self, limit: int = 50, unseen_only: bool = False):  # type: ignore[no-untyped-def]
        where = "WHERE seen=0" if unseen_only else ""
        return self.db.query(f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?", (limit,))

    def mark_seen(self, ids):  # type: ignore[no-untyped-def]
        marks = ",".join("?" * len(ids))
        return self.db.execute(f"UPDATE notifications SET seen=1 WHERE id IN ({marks})", ids).rowcount


async def test_clean_slate_clears_day_old_unread_notes_and_undo_brings_them_back(db) -> None:  # type: ignore[no-untyped-def]
    add = "INSERT INTO notifications(ts, kind, text, spoken, held_for_quiet, seen) VALUES(?,?,?,?,?,?)"
    old = db.execute(add, (NOW.timestamp() - 3 * DAY, "info", "Package delivered", 0, 0, 0)).lastrowid
    db.execute(add, (NOW.timestamp() - 3600, "info", "Fresh one", 0, 0, 0))  # under a day: stays unread
    db.execute(add, (NOW.timestamp() - 3 * DAY, "info", "Held for quiet", 0, 1, 0))  # never reached the user: stays
    board = TaskBoard(db)
    slate = CleanSlate(db, board, FakeClock(), DbNotes(db))
    p = slate.plan()
    assert p["old_notifications"] == 1 and p["line"].startswith("Clean slate: nothing past its date; 1 unread notification")
    assert db.query("SELECT seen FROM notifications WHERE id=?", (old,))[0]["seen"] == 0  # the plan changes nothing
    await slate.apply()
    unseen = [r["text"] for r in db.query("SELECT text FROM notifications WHERE seen=0 ORDER BY id")]
    assert unseen == ["Fresh one", "Held for quiet"]
    undone = await slate.undo()
    assert undone["unread_again"] == 1 and undone["line"] == "Put back 0 dates and 1 unread notification."
    assert db.query("SELECT seen FROM notifications WHERE id=?", (old,))[0]["seen"] == 0
    assert CleanSlate(db, board, FakeClock()).plan().get("old_notifications") is None  # no notifier: tasks only
