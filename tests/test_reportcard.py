"""Basil's weekly report card: real counts only, errors from his log, nothing guessed."""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from basil.autonomy.ladder import LOG_KEY
from basil.cos.reportcard import WeeklyCard, log_errors, report

NOW = datetime(2026, 12, 6, 18, 0, tzinfo=ZoneInfo("America/Chicago"))


def test_counts_the_week_and_leaves_out_what_has_no_record(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    now, old = NOW.timestamp() - 3600, NOW.timestamp() - 9 * 86400
    for ts, session, role in ((now, "owner", "user"), (now, "owner", "assistant"), (now, "zz-test-1", "user"),
                              (old, "owner", "user")):
        db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,'x')", (ts, session, role))
    log = tmp_path / "basil.log"
    log.write_text("2026-12-05 10:00:00,000 ERROR basil.x: boom\n  Traceback ERROR \n"
                   "2026-12-05 11:00:00,000 INFO basil.x: ERROR word\n", encoding="utf-8")
    (tmp_path / "basil.log.1").write_text("2026-11-01 10:00:00,000 ERROR basil.x: old\n"
                                          "2026-12-01 10:00:00,000 ERROR basil.x: boom\n", encoding="utf-8")
    out = report(db, NOW, log)
    assert out["counts"]["asks"] == 1 and out["counts"]["errors"] == 2
    assert out["say"] == "My last seven days: 1 ask from you. Misses: 2 errors in my log."


async def test_sunday_evening_once_with_own_actions_and_nudged_steps(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    sent: list[tuple[str, str]] = []

    async def notify(kind: str, text: str) -> None:
        sent.append((kind, text))

    now = [NOW.replace(hour=17)]  # Sunday, too early
    card = WeeklyCard(db, SimpleNamespace(now=lambda: now[0]), tmp_path / "basil.log", notify)
    assert await card.send_if_due() is None
    now[0] = NOW
    assert await card.send_if_due() is None  # an empty week says nothing
    db.set_setting(LOG_KEY, json.dumps([
        {"at": "2026-12-05T09:00-06:00", "category": "reminders", "text": "x"},
        {"at": "2026-12-05T09:00-06:00", "category": "house_scenes", "text": "maybe simulated"},
        {"at": "2026-11-01T09:00-06:00", "category": "drafts", "text": "old"}]))
    db.execute("INSERT INTO notifications(ts, kind, text) VALUES(?, 'fresh_start', 'x')", (NOW.timestamp() - 60,))
    line = await card.send_if_due()
    assert line == "My last seven days: 1 thing done on my own, 1 next step nudged, 1 notice raised."
    assert await card.send_if_due() is None and sent == [("report_card", line)]


def test_no_log_means_no_error_claim(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert log_errors(tmp_path / "basil.log", NOW) is None
    out = report(db, NOW, tmp_path / "basil.log")
    assert out["say"] == "My last seven days: nothing on record."
