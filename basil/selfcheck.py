"""Self-maintenance: every night Basil checks himself, fixes what's safe to fix, and reports in the morning.

Runs inside Basil at 4 AM (after the 3 AM backup), no Claude Code session and no model call. It checks:

* services: the same green/amber/red map as Systems (Google, Garmin, push, overnight runs, ...)
* background jobs: any of Basil's loops (reminders, inbox, heads-up, backups, ...) that crashed
* disk: free space where Basil keeps his data
* battery: how much the laptop's battery still holds, said once when it falls under 70% of new
* restart: a Windows update waiting to restart this PC, said once with the hours it can happen
* sign-in: said once if Windows is set not to sign the user back in after an update, since Basil starts at sign-in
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
DISK_KEY, DISK_SAID_KEY = "selfcheck.disk_history", "selfcheck.disk_said"  # one reading a day
DISK_DAYS, DISK_MIN_DAYS, DISK_AHEAD = 14, 5, 14
WORN_UNDER, WORN_KEY = 70, "selfcheck.battery_worn"
RESTART_KEY = "selfcheck.restart_pending"
SIGNIN_KEY = "selfcheck.signin_off"
NO_AUTO_RESTART = frozenset({"lockpin", "lockincl"})  # lock-related watchers: reported, never auto-restarted
_LOGLINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (ERROR|CRITICAL) ([\w.]+): (.*)$")


_STATUS_ASK = re.compile(r"^(?:what(?:'s| is) your status|how are your systems|are you (?:all )?(?:ok|okay) "
                         r"(?:over there|in there)|run me your status|when was your last self[- ]?check)$", re.I)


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


_UPDATE = r"SOFTWARE\Microsoft\WindowsUpdate"


def _registry(name: str) -> Any:
    """One Windows Update value this account may read, or None."""
    try:
        import winreg

        if name == "RebootRequired":  # a key, there only while an installed update waits for a restart
            key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired"
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key))
            return True
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _UPDATE + r"\UX\Settings") as settings:
            return winreg.QueryValueEx(settings, name)[0]
    except (ImportError, OSError):
        return None


def pending_restart(read: Callable[[str], Any] = _registry) -> tuple[int, ...] | bool:
    """False when no update is waiting; else the active hours (start, end) Windows won't restart in, or ()."""
    if not read("RebootRequired"):
        return False
    hours = read("ActiveHoursStart"), read("ActiveHoursEnd")
    return (int(hours[0]), int(hours[1])) if None not in hours else ()


def _hour(h: int) -> str:
    return f"{h % 12 or 12} {'AM' if h % 24 < 12 else 'PM'}"


def _signin_policy() -> Any:
    try:
        import winreg

        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as policies:
            return winreg.QueryValueEx(policies, "DisableAutomaticRestartSignOn")[0]
    except (ImportError, OSError):
        return None


def _signin_optouts() -> list[Any]:
    """The Settings switch, one value per Windows account that has touched it."""
    found: list[Any] = []
    try:
        import winreg

        base = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\UserARSO"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as users:
            for i in range(winreg.QueryInfoKey(users)[0]):
                try:
                    with winreg.OpenKey(users, winreg.EnumKey(users, i)) as user:
                        found.append(winreg.QueryValueEx(user, "OptOut")[0])
                except OSError:
                    continue
    except (ImportError, OSError):
        pass
    return found


def signin_after_update_off(policy: Callable[[], Any] = _signin_policy,
                            optouts: Callable[[], list[Any]] = _signin_optouts) -> bool:
    return policy() == 1 or 1 in optouts()


class SelfCheck:
    def __init__(self, db: Any, clock: Any, data_dir: Path, services: Callable[[], list[dict[str, Any]]] | None = None,
                 jobs: Callable[[], list[tuple[str, Any]]] | None = None, backups: Any = None, notify: Any = None,
                 at_hour: int = 4, disk_usage: Callable[[str], Any] = shutil.disk_usage,
                 battery: Callable[[], tuple[int, int] | None] | None = None,
                 restart: Callable[[], tuple[int, ...] | bool | None] | None = None,
                 signin_off: Callable[[], bool] | None = None) -> None:
        self.netwatch: Any = None  # set by the app, for the status ask
        self.db = db
        self.clock = clock
        self.data_dir = Path(data_dir)
        self.services = services
        self.jobs = jobs
        self.backups = backups
        self.notify = notify
        self.at_hour = at_hour
        self._disk = disk_usage
        self._battery = battery
        self._pending = restart
        self._signin_off = signin_off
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
        detail = f"{free:.1f} GB free"
        filling = self._disk_pace(free)
        if filling:
            said = self.db.get_setting(DISK_SAID_KEY, "")
            self.db.set_setting(DISK_SAID_KEY, "1")
            detail += f"; {filling}"
            if status == "ok" and not said:
                status = "warn"
        else:
            self.db.set_setting(DISK_SAID_KEY, "")
        return _check("disk", "Disk", status, detail)

    def _disk_pace(self, free: float) -> str:
        """Keeps one free-space and folder-size reading a day. A line only when, at the pace of the last two
        weeks, the disk is full within two weeks."""
        today = self.clock.now().date()
        folders = {d.name: sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) / 1e9
                   for d in (self.data_dir.iterdir() if self.data_dir.is_dir() else []) if d.is_dir()}
        try:
            history = dict(json.loads(self.db.get_setting(DISK_KEY, "") or "{}"))
        except (ValueError, TypeError):
            history = {}
        history[today.isoformat()] = {"free": free, "folders": folders}
        since = (today - timedelta(days=DISK_DAYS)).isoformat()
        history = {day: row for day, row in sorted(history.items()) if day >= since}
        self.db.set_setting(DISK_KEY, json.dumps(history))
        first = next(iter(history))
        span = (today - datetime.strptime(first, "%Y-%m-%d").date()).days
        if span < DISK_MIN_DAYS:
            return ""
        rate = (history[first]["free"] - free) / span  # GB a day
        if rate <= 0 or free / rate > DISK_AHEAD:
            return ""
        full = today + timedelta(days=int(free / rate))
        line = f"at this pace it's full around {full:%b} {full.day}"
        grew = {name: size - history[first]["folders"].get(name, 0.0) for name, size in folders.items()}
        if grew and max(grew.values()) >= 0.1:
            name = max(grew, key=grew.__getitem__)
            line += f"; data\\{name} grew most (+{grew[name]:.1f} GB in {span} days)"
        else:
            line += "; Basil's own folders aren't what's filling it"
        return line

    def _wear(self) -> dict[str, Any] | None:
        got = self._battery() if self._battery else None
        if not got:
            return None  # no battery, or no reading: nothing to say
        pct = round(100 * got[1] / got[0])
        if pct >= WORN_UNDER:
            self.db.set_setting(WORN_KEY, "")
            return _check("battery", "Battery", "ok", f"holds {pct}% of what it did new")
        said = self.db.get_setting(WORN_KEY, "")
        self.db.set_setting(WORN_KEY, "1")
        return _check("battery", "Battery", "ok" if said else "warn",
                      f"holds {pct}% of what it did new, so a power cut is covered for less time")

    def _restart_due(self) -> dict[str, Any] | None:
        hours = self._pending() if self._pending else None
        if hours is None or hours is False:
            if hours is False:
                self.db.set_setting(RESTART_KEY, "")
            return None
        said = self.db.get_setting(RESTART_KEY, "")
        self.db.set_setting(RESTART_KEY, "1")
        when = f", and can do it between {_hour(hours[1])} and {_hour(hours[0])}" if hours else " on its own"
        return _check("restart", "Windows update", "ok" if said else "warn",
                      f"waiting to restart this PC{when}")

    def _signin(self) -> dict[str, Any] | None:
        if not (self._signin_off and self._signin_off()):
            if self._signin_off:
                self.db.set_setting(SIGNIN_KEY, "")
            return None
        said = self.db.get_setting(SIGNIN_KEY, "")
        self.db.set_setting(SIGNIN_KEY, "1")
        return _check("signin", "Sign-in after updates", "ok" if said else "warn",
                      "Windows won't sign you back in after an update restart, so Basil stays down until you sign in")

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
                         ("battery", self._wear), ("restart", self._restart_due), ("signin", self._signin),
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

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """"What's your status?": the last real self-check and the internet line. Runs no check."""
        if not person or not _STATUS_ASK.match(t.strip(" .?!")):
            return None
        report = self.last()
        if report is None:
            said = "I haven't run a self-check yet."
        else:
            at, today = datetime.fromisoformat(report["at"]), self.clock.now().date()
            days = (today - at.date()).days
            day = "today" if days == 0 else "yesterday" if days == 1 else f"on {at:%B} {at.day}"
            said = f"Self-check {day} at {_hour(at.hour)}: {report['summary']}"
        net = self.netwatch
        return said + (f" {net.summary()}" if net is not None and net.online is not None else ""), "status"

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
