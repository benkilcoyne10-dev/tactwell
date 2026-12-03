"""Diagnostics on request: "Basil, run diagnostics" answers at once, with no model call.

Services up (the service map), how long the last answer took (from the conversation log), today's spend, uptime,
the last error and when (Basil's log), the database size and the last backup. The asking screen jumps to
Basil → Systems, where the same numbers have their gauges.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)
_ASK = re.compile(r"^(?:please )?(?:run (?:a |the )?(?:full )?(?:diagnostics?|diagnostic check|system check|systems check)|"
                  r"diagnostics?(?: please)?|systems? check|how are your systems(?: doing)?|status of your systems)$")
NOT_PEOPLE = ("autonomous", "briefing", "scheduler", "skill", "scout", "review", "hold")


def is_request(text: str) -> bool:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower()).rstrip("?.! ")
    return bool(_ASK.match(re.sub(r"\s+", " ", t)))


def last_error(log_path: Path) -> dict[str, str] | None:
    """The newest ERROR line in Basil's log: when, and what (the summary part)."""
    if not log_path.is_file():
        return None
    with log_path.open("rb") as f:
        f.seek(max(0, log_path.stat().st_size - 300_000))
        lines = f.read().decode("utf-8", errors="replace").splitlines()
    for line in reversed(lines):
        if " ERROR " in line[:60]:
            return {"at": line[:16], "message": line[24:].split(": ", 1)[-1].strip()[:160]}
    return None


def last_answer_seconds(db: Any) -> float | None:
    """How long Basil took to answer the user the last time: his message to Basil's reply, same session."""
    try:
        rows = db.query("SELECT ts, session, role FROM episodes ORDER BY id DESC LIMIT 60")
    except Exception:  # noqa: BLE001
        return None
    for i, r in enumerate(rows):
        if r["role"] != "assistant" or str(r["session"]).startswith("zz-") or r["session"] in NOT_PEOPLE:
            continue
        asked = next((q for q in rows[i + 1:] if q["session"] == r["session"] and q["role"] == "user"), None)
        if asked is not None and 0 <= float(r["ts"]) - float(asked["ts"]) < 600:
            return round(float(r["ts"]) - float(asked["ts"]), 1)
    return None


def _ago(when: str, now: datetime) -> str:
    try:
        moment = datetime.strptime(when, "%Y-%m-%d %H:%M")
    except ValueError:
        return when
    clock = moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    return clock if moment.date() == now.date() else f"{moment:%a} {clock}"


class Diagnostics:
    def __init__(self, db: Any, clock: Any, data_dir: Path, services: Callable[[], list[dict[str, Any]]],
                 spend: Callable[[], dict[str, Any]], uptime_min: Callable[[], float], backups: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.data_dir = Path(data_dir)
        self.services = services
        self.spend = spend
        self.uptime_min = uptime_min
        self.backups = backups

    def report(self) -> dict[str, Any]:
        try:
            nodes = self.services()
        except Exception:  # noqa: BLE001
            nodes = []
        db_file = self.data_dir / "basil.db"
        try:
            spend = (self.spend() or {}).get("cost")
        except Exception:  # noqa: BLE001
            spend = None
        backup = None
        backups = self.backups() if callable(self.backups) else self.backups  # the app hands a getter
        if backups is not None:
            try:
                backup = backups.latest()
            except Exception:  # noqa: BLE001
                backup = None
        return {
            "services": [{"label": n.get("label"), "status": n.get("status"), "detail": n.get("detail")} for n in nodes],
            "up": sum(1 for n in nodes if n.get("status") == "green"), "total": len(nodes),
            "answer_s": last_answer_seconds(self.db), "spend_today": spend, "uptime_min": self.uptime_min(),
            "last_error": last_error(self.data_dir / "logs" / "basil.log"),
            "db_mb": round(db_file.stat().st_size / 1024 ** 2, 1) if db_file.is_file() else None,
            "backup": backup.get("date") if backup else None,
        }

    def spoken(self, r: dict[str, Any] | None = None) -> str:
        r = r or self.report()
        now = self.clock.now()
        down = [s for s in r["services"] if s["status"] != "green"]
        parts = [f"All {r['total']} services up." if r["total"] and not down else
                 f"{r['up']} of {r['total']} services up; " + "; ".join(f"{s['label']}: {s['detail'] or s['status']}"
                                                                     for s in down[:3]) + "."]
        if r["answer_s"] is not None:
            parts.append(f"My last answer took {r['answer_s']:g} seconds.")
        if r["spend_today"] is not None:
            parts.append(f"${r['spend_today']:.2f} spent today.")
        h, m = divmod(int(r["uptime_min"] or 0), 60)
        parts.append(f"Up {h} h {m:02d} m." if h else f"Up {m} min.")
        err = r["last_error"]
        parts.append(f"Last error at {_ago(err['at'], now)}: {err['message']}." if err else "No errors in the log.")
        if r["db_mb"] is not None:
            parts.append(f"Database {r['db_mb']:g} MB" + (f", last backup {r['backup']}." if r["backup"] else ", no backup yet."))
        return " ".join(parts)
