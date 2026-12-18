"""Long run: fired reminders and timers stay in the table (a busy house adds about 25 a day), and the reminder
loop asks for the due ones every second. That question has to use an index, not read every row ever set."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from basil.events import EventBus
from basil.tools.reminders import ReminderService


async def test_the_every_second_due_check_reads_through_an_index(db: Any, clock: Any) -> None:
    svc = ReminderService(db, EventBus(), clock)
    now = clock.now().timestamp()
    db.conn.executemany("INSERT INTO reminders(kind, text, due_at, status, created_at, fired_at) "
                        "VALUES('timer', 'Timer', ?, 'fired', ?, ?)",
                        [(now - i * 3600, now - i * 3600, now - i * 3600) for i in range(1, 400)])
    svc.add("pack lunches", clock.now() + timedelta(minutes=5))
    asked: list[str] = []
    real = db.query

    def spy(sql: str, params: Any = ()) -> Any:
        asked.append(sql)
        return real(sql, params)

    db.query = spy  # type: ignore[method-assign]
    await svc.check_due()
    db.query = real  # type: ignore[method-assign]
    due = [q for q in asked if "FROM reminders" in q and "due_at<=" in q.replace(" ", "")]
    assert due, asked
    plan = " ".join(str(tuple(r)) for r in db.conn.execute("EXPLAIN QUERY PLAN " + due[0], (now,)).fetchall())
    assert "USING INDEX" in plan or "USING COVERING INDEX" in plan, plan
    assert svc.list() and svc.list()[0]["text"] == "pack lunches"
