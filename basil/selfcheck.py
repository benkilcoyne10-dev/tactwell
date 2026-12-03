"""Self-maintenance: every night Basil checks himself, fixes what's safe to fix, and reports in the morning.

Runs inside Basil at 4 AM (after the 3 AM backup), no Claude Code session and no model call. It checks:

* services: the same green/amber/red map as Systems (Google, Garmin, push, overnight runs, ...)
* background jobs: any of Basil's loops (reminders, inbox, heads-up, backups, ...) that crashed
* disk: free space where Basil keeps his data
* errors: ERROR lines in the last day of basil.log, grouped by where they came from
* the database: SQLite's quick integrity check and its size
* backups: that last night's backup exists
* settings: the JSON settings Basil depends on still parse

and only does fixes that can't hurt: restarting a crashed background loop, and resetting a corrupt JSON
setting to empty after keeping the bad value under ``selfcheck.bad.<key>`` (so it can be put back). It never
deletes files, touches .env, the supervisor, scheduled tasks, locks, the alarm or the garage.

The report is kept for Systems. A morning notice goes out only when something is wrong or was fixed; an
all-clear night stays silent (smarter, not naggy).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

KEY = "selfcheck.last"
DAY_KEY = "selfcheck.last_day"
# settings Basil parses as JSON, and the shape each must have
JSON_SETTINGS: dict[str, type] = {"push.subscriptions": list, "push.action_tokens": dict}
JSON_PREFIXES: dict[str, type] = {"hb.": dict}
DISK_WARN_GB, DISK_BAD_GB = 5.0, 1.0
NO_AUTO_RESTART = frozenset({"lockpin", "lockincl"})  # lock-related watchers: reported, never auto-restarted
_LOGLINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (ERROR|CRITICAL) ([\w.]+): (.*)$")


def _check(key: str, label: str, status: str, detail: str, fixed: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "status": status, "detail": detail, "fixed": fixed}


def log_errors(paths: list[Path], since: datetime, limit: int = 3) -> tuple[int, list[str]]:
    """How many ERROR lines since ``since`` across the log files, and the noisiest sources."""
    count, sources = 0, Counter[str]()
    for path in paths:
        try:
            if not path.is_file() or datetime.fromtimestamp(path.stat().st_mtime) < since:
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _LOGLINE.match(line)
                if not m:
                    continue
                try:
                    at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if at >= since:
                    count += 1
                    sources[f"{m.group(3)}: {m.group(4)[:70]}"] += 1
        except OSError:
            continue
    return count, [f"{s} (×{n})" if n > 1 else s for s, n in sources.most_common(limit)]


class SelfCheck:
    def __init__(self, db: Any, clock: Any, data_dir: Path, services: Callable[[], list[dict[str, Any]]] | None = None,
                 jobs: Callable[[], list[tuple[str, Any]]] | None = None, backups: Any = None, notify: Any = None,
                 at_hour: int = 4, disk_usage: Callable[[str], Any] = shutil.disk_usage) -> None:
        self.db = db
        self.clock = clock
        self.data_dir = Path(data_dir)
        self.services = services
        self.jobs = jobs
        self.backups = backups
        self.notify = notify
        self.at_hour = at_hour
        self._disk = disk_usage
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ the checks
    def _services(self) -> list[dict[str, Any]]:
        if self.services is None:
            return []
        out = []
        for n in self.services():
            if n.get("status") == "red":
                out.append(_check(f"svc:{n['key']}", n["label"], "bad",
                                  f"{n.get('detail', '')}{': ' + n['error'] if n.get('error') else ''}"))
        return out or [_check("services", "Services", "ok", "nothing failing")]

    def _jobs(self) -> list[dict[str, Any]]:
        """Background loops that crashed get restarted (the one fix that's always safe)."""
        out = []
        for name, obj in (self.jobs() if self.jobs else []):
            task = getattr(obj, "_task", None)
            if task is None or not task.done() or task.cancelled():
                continue
            exc = task.exception()
            if exc is None:  # finished on its own terms (switched off, one-shot): not stuck
                continue
            why = f"{type(exc).__name__}: {exc}"[:120]
            if name in NO_AUTO_RESTART:  # anything near the locks waits for the user, even a watcher
                out.append(_check(f"job:{name}", name, "bad", f"stopped ({why}); left for you to look at"))
                continue
            try:
                self._restart(obj)
                out.append(_check(f"job:{name}", name, "fixed", f"had stopped ({why})", "restarted"))
            except Exception as err:  # noqa: BLE001
                out.append(_check(f"job:{name}", name, "bad", f"stopped ({why}); restart failed: {err}"[:200]))
        return out

    def _restart(self, obj: Any) -> None:
        """The check runs in a worker thread; a loop can only be started on the event loop."""
        loop = getattr(self, "_loop", None)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            if loop is not None and loop.is_running():
                async def go() -> None:
                    self._start_again(obj)

                asyncio.run_coroutine_threadsafe(go(), loop).result(10)
                return
        self._start_again(obj)

    @staticmethod
    def _start_again(obj: Any) -> None:
        dead, obj._task = obj._task, None
        try:
            obj.start()
        except BaseException:
            obj._task = dead  # still visibly crashed, so the watchdog keeps trying
            raise

    def _disk_check(self) -> dict[str, Any]:
        usage = self._disk(str(self.data_dir if self.data_dir.exists() else self.data_dir.anchor or "."))
        free = usage.free / 1e9
        status = "bad" if free < DISK_BAD_GB else "warn" if free < DISK_WARN_GB else "ok"
        return _check("disk", "Disk", status, f"{free:.1f} GB free")

    def _errors(self) -> dict[str, Any]:
        logs = self.data_dir / "logs"
        paths = sorted(logs.glob("basil.log*")) if logs.is_dir() else []
        since = self.clock.now().replace(tzinfo=None) - timedelta(days=1)
        n, top = log_errors(paths, since)
        if n == 0:
            return _check("errors", "Errors", "ok", "none in the last day")
        return _check("errors", "Errors", "warn" if n < 20 else "bad",
                      f"{n} in the last day; most: {'; '.join(top)}")

    def _database(self) -> dict[str, Any]:
        row = self.db.one("PRAGMA quick_check")
        verdict = str(next(iter(row.values()))) if row else "?"
        path = Path(getattr(self.db, "path", "") or "")
        size = f", {path.stat().st_size / 1e6:.1f} MB" if path.is_file() else ""
        return _check("db", "Database", "ok" if verdict == "ok" else "bad",
                      ("intact" if verdict == "ok" else f"integrity check: {verdict[:120]}") + size)

    def _backup(self) -> dict[str, Any] | None:
        if self.backups is None:
            return None
        latest = self.backups.latest()
        today = self.clock.now().date()
        if not latest:
            return _check("backup", "Backups", "bad", "no backup yet")
        age = (today - datetime.strptime(latest["date"], "%Y-%m-%d").date()).days
        if age > 1:
            return _check("backup", "Backups", "bad", f"last backup {age} days ago")
        detail = f"{latest['date']}, {latest['kept']} kept"
        drill = getattr(self.backups, "drill_if_due", None)  # weekly: restored into a scratch folder and read back
        if drill is None:
            return _check("backup", "Backups", "ok", detail)
        result = drill()
        if not result["ok"]:
            return _check("backup", "Backups", "bad", result["line"])
        return _check("backup", "Backups", "ok", f"{detail}; {result['line']}")

    def _settings(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT key, value FROM settings")
        out = []
        for row in rows:
            key = row["key"]
            want = JSON_SETTINGS.get(key) or next((t for p, t in JSON_PREFIXES.items() if key.startswith(p)), None)
            if want is None:
                continue
            try:
                ok = isinstance(json.loads(row["value"] or "null"), want)
            except (ValueError, TypeError):
                ok = False
            if ok:
                continue
            self.db.set_setting(f"selfcheck.bad.{key}", str(row["value"])[:20000])  # kept, so it can be put back
            self.db.set_setting(key, "[]" if want is list else "{}")
            out.append(_check(f"setting:{key}", "Settings", "fixed", f"{key} was unreadable",
                              f"reset (old value kept as selfcheck.bad.{key})"))
        return out or [_check("settings", "Settings", "ok", "all readable")]

    # ------------------------------------------------------------------ run + report
    def run(self) -> dict[str, Any]:
        started = time.time()
        checks: list[dict[str, Any]] = []
        for name, fn in (("services", self._services), ("jobs", self._jobs), ("disk", self._disk_check),
                         ("errors", self._errors), ("db", self._database), ("backup", self._backup),
                         ("settings", self._settings)):
            try:
                got = fn()
            except Exception as exc:  # noqa: BLE001  (one broken check never hides the others)
                log.exception("self-check %s failed", name)
                got = _check(name, name.title(), "warn", f"couldn't check ({type(exc).__name__})")
            checks += got if isinstance(got, list) else ([got] if got else [])
        bad = [c for c in checks if c["status"] == "bad"]
        warn = [c for c in checks if c["status"] == "warn"]
        fixed = [c for c in checks if c["status"] == "fixed"]
        report = {"at": self.clock.now().isoformat(timespec="minutes"), "took_ms": round((time.time() - started) * 1000),
                  "status": "bad" if bad else "warn" if warn else "ok", "checks": checks,
                  "summary": summary(bad, warn, fixed)}
        self.db.set_setting(KEY, json.dumps(report))
        self.db.set_setting(DAY_KEY, self.clock.now().date().isoformat())
        return report

    def last(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.db.get_setting(KEY, "") or "null")
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def due(self) -> bool:
        now = self.clock.now()
        return now.hour >= self.at_hour and self.db.get_setting(DAY_KEY, "") != now.date().isoformat()

    async def run_and_report(self) -> dict[str, Any]:
        report = await asyncio.to_thread(self.run)
        if report["status"] != "ok" or any(c["status"] == "fixed" for c in report["checks"]):
            if self.notify is not None:  # held for quiet hours, so it's waiting in the morning
                await self.notify("selfcheck", f"Overnight self-check: {report['summary']}")
        return report

    def start(self, every_s: float = 900.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    if self.due():
                        await self.run_and_report()
                except Exception:  # noqa: BLE001
                    log.exception("self-check failed")
                await asyncio.sleep(every_s)

        self._loop = asyncio.get_running_loop()
        self._task = self._loop.create_task(loop(), name="selfcheck")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def summary(bad: list[dict[str, Any]], warn: list[dict[str, Any]], fixed: list[dict[str, Any]]) -> str:
    """One line: what's wrong, what was fixed. 'All clear' when there's nothing."""
    parts = []
    if bad:
        parts.append("needs a look: " + "; ".join(f"{c['label']} ({c['detail']})" for c in bad[:3]))
    if fixed:
        parts.append("fixed: " + "; ".join(f"{c['label']} {c['fixed']}" for c in fixed[:3]))
    if warn:
        parts.append("worth knowing: " + "; ".join(f"{c['label']} ({c['detail']})" for c in warn[:2]))
    return ". ".join(parts) + "." if parts else "All clear."
