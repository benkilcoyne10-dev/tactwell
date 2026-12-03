"""Basil's weekly report card: what he did for the user in the last seven days, the misses included.

Counted from Basil's own stores: asks answered, mail sorted (real mail only), things done on his own, next steps
nudged, heads-ups and notices raised, reminders delivered, and errors in his log. A count he has no record for is
left out, never guessed. Said when the user asks, and sent once on Sunday evening. Plain code, no model call.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .featureday import NOT_PEOPLE

from ..autonomy.ladder import LOG_KEY

log = logging.getLogger(__name__)


def log_errors(log_path: Path, since: datetime) -> int | None:
    """ERROR lines since ``since`` in basil.log and its rotated files; None when there's no log to read."""
    files = sorted(log_path.parent.glob(log_path.name + "*"))
    if not files:
        return None
    cutoff = since.strftime("%Y-%m-%d %H:%M:%S")
    count = 0
    for f in files:
        with f.open(encoding="utf-8", errors="replace") as fh:
            # "2026-11-29 21:04:19,632 ERROR name: ..." (traceback lines don't start with a date)
            count += sum(1 for line in fh if line[24:30] == "ERROR " and line[:2] == "20" and line[:19] >= cutoff)
    return count


def _n(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def own_actions(db: Any, since: datetime) -> int | None:
    """What the autonomy ladder logged as done without asking. House steps are left out: the log doesn't say whether
    the house behind them was real or the simulator."""
    # shortcut: the ladder keeps its newest 60 entries, so a busier week reads low; count from its own table if so
    try:
        items = json.loads(db.get_setting(LOG_KEY, "[]") or "[]")
        cutoff = since.isoformat(timespec="minutes")[:16]
        return sum(1 for d in items if str(d.get("at", "")) >= cutoff
                   and d.get("category") not in ("house_scenes", "safe_house_steps"))
    except (ValueError, AttributeError, TypeError):
        return None


def report(db: Any, now: datetime, log_path: Path | None = None) -> dict[str, Any]:
    since = now - timedelta(days=7)
    ts = since.timestamp()

    def count(sql: str) -> int | None:
        try:
            return int(db.query(sql, (ts,))[0]["n"])
        except Exception:  # noqa: BLE001  # that store doesn't exist yet: leave the line out
            return None

    counts = {
        "asks": count("SELECT COUNT(*) AS n FROM episodes WHERE role = 'user' AND ts >= ? "
                      "AND session NOT LIKE 'zz-%' AND session NOT LIKE 'staff-%' "  # his asks, not background turns
                      f"AND session NOT IN ({', '.join(repr(s) for s in NOT_PEOPLE)})"),
        "mail": count("SELECT COUNT(*) AS n FROM inbox_items WHERE created_at >= ? AND source != 'fixture' "
                      "AND status != 'new'"),
        "notices": count("SELECT COUNT(*) AS n FROM notifications WHERE ts >= ?"),
        "reminders": count("SELECT COUNT(*) AS n FROM reminders WHERE status = 'fired' AND due_at >= ?"),
        "errors": log_errors(log_path, since) if log_path else None,
        "own": own_actions(db, since),
        "steps": count("SELECT COUNT(*) AS n FROM notifications WHERE ts >= ? AND kind = 'fresh_start'"),
    }
    words = {"asks": lambda n: f"{_n(n, 'ask')} from you", "mail": lambda n: f"{_n(n, 'email')} sorted",
             "own": lambda n: f"{_n(n, 'thing')} done on my own",
             "steps": lambda n: f"{_n(n, 'next step')} nudged",
             "notices": lambda n: f"{_n(n, 'notice')} raised",
             "reminders": lambda n: f"{_n(n, 'reminder')} delivered"}
    did = [words[k](counts[k]) for k in words if counts[k]]
    say = "My last seven days: " + (", ".join(did) if did else "nothing on record") + "."
    if counts["errors"] is not None:
        say += f" Misses: {_n(counts['errors'], 'error')} in my log." if counts["errors"] else " No errors in my log."
    return {"since": since.isoformat(timespec="minutes"), "counts": counts, "say": say}


class WeeklyCard:
    """Sunday from 6 PM: the report card once, as a notice (quiet hours hold it like any other)."""

    def __init__(self, db: Any, clock: Any, log_path: Path, notify: Any) -> None:
        self.db, self.clock, self.log_path, self.notify = db, clock, log_path, notify
        self._task: asyncio.Task[None] | None = None

    async def send_if_due(self) -> str | None:
        now = self.clock.now()
        today = now.date().isoformat()
        if now.weekday() != 6 or now.hour < 18 or self.db.get_setting("reportcard.sent", "") == today:
            return None
        out = await asyncio.to_thread(report, self.db, now, self.log_path)  # reads every log file
        if not any(v for k, v in out["counts"].items() if k != "errors"):
            return None  # an empty week has nothing to tell him
        await self.notify("report_card", out["say"])
        self.db.set_setting("reportcard.sent", today)
        return str(out["say"])

    def start(self, every_s: float = 1800.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.send_if_due()
                except Exception:  # noqa: BLE001
                    log.exception("weekly report card failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="report-card")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_reportcard_tools(registry: Any, db: Any, clock: Any, log_path: Path) -> None:
    from ..skills.registry import Tool, obj_schema

    async def card(a: dict[str, Any], c: Any) -> Any:
        return {**await asyncio.to_thread(report, db, clock.now(), log_path),
                "note": "Short and honest: say it as written."}

    registry.register(Tool(
        "basil_report_card", "Basil's own report card for the last seven days: asks answered, mail sorted, notices, "
        "reminders and errors (\"how did you do this week?\", \"your report card\"). Not the user's week.",
        obj_schema({}, []), card, category="info"))
