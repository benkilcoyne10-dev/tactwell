"""Nightly backups: a consistent copy of Basil's database plus the user's hand-edited files, kept for two weeks.

The database is copied with SQLite's online backup API, so it's safe while Basil is running. Secrets
(.env, Google and Garmin tokens) are deliberately left out: they can be re-created by signing in again,
and a backup folder full of credentials is a worse risk than losing them.

Once a week the restore drill copies the newest backup into a scratch folder and reads it back, so a backup is
known to work before it's needed. The drill never writes to the live data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

MANIFEST = "backup.manifest"  # what the newest backup was meant to hold
DRILL = "backup.drill"  # the last restore drill's result
DRILL_DAYS = 7
TOLD = "backup.told"  # the day a backup problem was last said
SHRUNK = 0.5  # a copy with under half the last backup's rows keeps the old backups


class BackupError(RuntimeError):
    """A backup or a restore that must not go ahead; the message is for the user."""


def backup_files(cfg: Any) -> list[Path]:
    """What goes beside the database each night (and comes back with a restore). No keys or tokens."""
    data = Path(cfg.data_dir)
    return [Path(cfg.seed_profile), Path(cfg.fresh_start_plan or data / "fresh_start.yaml"), data / "key_dates.yaml",
            Path(cfg.home_layout), Path(cfg.workspace_dir), data / "records", data / "scans",  # filed and scanned papers
            Path(cfg.skills_dir), data / "home_photos", Path(cfg.mindmap_seed), Path("voices/lines"),
            Path(cfg.ha_entity_map)]


def _read_db(path: Path) -> tuple[int, int]:
    """(tables, rows) of a restored database, every table read; raises when it isn't sound."""
    conn = sqlite3.connect(path)
    try:
        verdict = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if verdict != "ok":
            raise ValueError(f"integrity check: {verdict[:120]}")
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        rows = sum(conn.execute('SELECT COUNT(*) FROM "{}"'.format(n.replace('"', '""'))).fetchone()[0]
                   for n in names)
        return len(names), rows
    finally:
        conn.close()


def _days(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("????-??-??") if p.is_dir()) if folder.is_dir() else []


def _newest_good(folder: Path) -> tuple[Path, int] | None:
    """The newest backup whose database reads back with rows in it, and how many."""
    for day in reversed(_days(folder)):
        if (day / "basil.db").is_file():
            try:
                rows = _read_db(day / "basil.db")[1]
            except (OSError, sqlite3.Error, ValueError):
                continue
            if rows:
                return day, rows
    return None


def _opens(path: Path) -> bool:
    """False only when the file isn't a usable database. A lock or a permission problem raises instead."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA quick_check(1)").fetchone()
        return True
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def _in_use(path: Path) -> bool:
    if not path.is_file():
        return False
    conn = sqlite3.connect(path, timeout=1)
    try:
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")  # refused while any other connection has it open
        conn.execute("BEGIN EXCLUSIVE")
        conn.execute("ROLLBACK")
        return False
    except sqlite3.OperationalError:
        return True
    except sqlite3.DatabaseError:
        return False  # damaged: the move below still fails on Windows if something holds it
    finally:
        conn.close()


def _set_aside(db_path: Path, aside: Path) -> None:
    """Move the database and its -wal and -shm together; an old -wal beside a restored file would corrupt it."""
    for suffix in ("", "-wal", "-shm"):
        f = db_path.with_name(db_path.name + suffix)
        if f.exists():
            aside.mkdir(parents=True, exist_ok=True)
            f.replace(aside / f.name)


def _put(source: Path, db_path: Path) -> None:
    tmp = db_path.with_name(db_path.name + ".restoring")
    shutil.copy2(source, tmp)
    tmp.replace(db_path)


def recover_database(db_path: Path, folder: Path) -> str:
    """Before Basil opens his database: a damaged or vanished one comes back from the newest good backup, and the
    old files are kept. Returns what to tell the user, or "". Raises when it is damaged and no backup can be read."""
    db_path, folder = Path(db_path), Path(folder)
    missing = not db_path.is_file() or db_path.stat().st_size == 0
    if not missing:
        try:
            if _opens(db_path):
                return ""
        except sqlite3.OperationalError:
            return ""  # busy or unreadable right now is not damage
    good = _newest_good(folder)
    if good is None:
        if missing:
            return ""  # a first start
        raise BackupError(f"{db_path} is damaged and no backup in {folder} can be read. Nothing was changed.")
    aside = db_path.parent / f"damaged-{time.strftime('%Y%m%d-%H%M%S')}"
    _set_aside(db_path, aside)
    _put(good[0] / "basil.db", db_path)
    note = (f"My database was {'missing' if missing else 'damaged'}, so I restored the {good[0].name} backup. "
            f"Anything newer isn't in it.{f' The old files are in data/{aside.name}.' if aside.exists() else ''}")
    log.error(note)
    return note


def restore(day: Path, db_path: Path, files: list[Path]) -> Path:
    """Put one backup back (the database, then whichever of ``files`` it holds). What it replaces is moved, not
    deleted; returns where to. Basil must be stopped."""
    day, db_path = Path(day), Path(db_path)
    if not (day / "basil.db").is_file():
        raise BackupError(f"{day} has no basil.db")
    aside = db_path.parent / f"replaced-{time.strftime('%Y%m%d-%H%M%S')}"
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(shutil.copy2(day / "basil.db", scratch))
        try:
            _read_db(copy)
        except (sqlite3.Error, ValueError) as exc:
            raise BackupError(f"the {day.name} database can't be read ({exc}); nothing was changed") from exc
        if _in_use(db_path):
            raise BackupError("the database is open. Stop Basil (and his supervisor) first; nothing was changed.")
        _set_aside(db_path, aside)
        _put(copy, db_path)
    for f in files:
        source = day / f.name
        if not source.exists():
            continue
        try:
            if f.exists():
                aside.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(aside / f.name))
            f.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, f)
            else:
                shutil.copy2(source, f)
        except OSError as exc:
            raise BackupError(f"the database WAS restored, but {f.name} wasn't ({exc}), nor any file after it. "
                              f"What was replaced is in {aside}") from exc
    return aside


class Backups:
    notify: Any = None  # async (text) -> None; the app sets it

    def __init__(self, db: Any, folder: Path, files: list[Path], clock: Any, keep: int = 14, at_hour: int = 3) -> None:
        self.warning = ""
        self.db = db
        self.folder = Path(folder)
        self.files = [Path(f) for f in files]
        self.clock = clock
        self.keep = keep
        self.at_hour = at_hour
        self._task: asyncio.Task[Any] | None = None

    def latest(self) -> dict[str, Any] | None:
        days = _days(self.folder)
        if not days:
            return None
        newest = days[-1]
        size = sum(f.stat().st_size for f in newest.rglob("*") if f.is_file())
        return {"date": newest.name, "files": sorted(f.name for f in newest.iterdir()), "bytes": size, "kept": len(days)}

    def run(self) -> dict[str, Any]:
        """Write today's backup and prune old ones. A copy that doesn't read back replaces nothing."""
        self.warning = ""
        day = self.clock.now().date().isoformat()
        target = self.folder / day
        tmp = self.folder / f".{day}.partial"
        for old in self.folder.glob(".*.partial"):  # earlier days' interrupted ones too
            shutil.rmtree(old, ignore_errors=True)
        for old in self.folder.glob(".*.old"):  # a swap that stopped half way: put that day back
            kept = self.folder / old.name[1:-len(".old")]
            if kept.exists():
                shutil.rmtree(old, ignore_errors=True)
            else:
                old.replace(kept)
        tmp.mkdir(parents=True)
        try:
            names, shrunk = self._write(tmp)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        aside = self.folder / f".{day}.old"
        if target.exists():
            target.replace(aside)
        try:
            tmp.replace(target)
        except BaseException:
            if aside.exists():
                aside.replace(target)
            raise
        shutil.rmtree(aside, ignore_errors=True)
        self.db.set_setting(MANIFEST, json.dumps({"date": day, "names": names}))
        if shrunk:
            self.warning = f"Today's backup holds {shrunk}, so I kept every older one."
            log.warning(self.warning)
        else:
            for old in _days(self.folder)[:-self.keep]:
                shutil.rmtree(old, ignore_errors=True)
        info = self.latest() or {}
        log.info("backup written: %s (%s bytes)", target, info.get("bytes"))
        return info

    def _write(self, tmp: Path) -> tuple[list[str], str]:
        """Fill ``tmp``; returns the names in it and, if the database shrank a lot, how it did."""
        before = _newest_good(self.folder)
        dest = sqlite3.connect(tmp / "basil.db")
        try:
            with self.db._lock:  # one writer at a time, as the rest of Basil does
                self.db.conn.backup(dest)
        finally:
            dest.close()
        try:
            rows = _read_db(tmp / "basil.db")[1]
        except (sqlite3.Error, ValueError) as exc:
            raise BackupError(f"Tonight's backup didn't read back ({exc}), so I kept the older ones."[:200]) from exc
        for f in self.files:
            if f.is_file():
                shutil.copy2(f, tmp / f.name)
            elif f.is_dir():  # shortcut: whole folders every night (a few MB); copy changes only if they grow large
                shutil.copytree(f, tmp / f.name)
        shrunk = f"{rows:,} rows, down from {before[1]:,}" if before and rows < before[1] * SHRUNK else ""
        return sorted(p.name for p in tmp.iterdir()), shrunk

    def _saved(self, key: str) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(key, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def drill(self) -> dict[str, Any]:
        """Restore the newest backup (and read the newest code snapshot) and say what did or didn't come back."""
        today = self.clock.now().date()
        latest = self.latest()
        problems: list[str] = []
        tables = rows = 0
        if not latest:
            problems.append("there's no backup to restore")
        else:
            for old in self.folder.glob(".drill-*"):
                shutil.rmtree(old, ignore_errors=True)
            scratch = Path(tempfile.mkdtemp(prefix=".drill-", dir=self.folder))
            try:
                shutil.copytree(self.folder / latest["date"], scratch, dirs_exist_ok=True)
                if not (scratch / "basil.db").is_file():
                    problems.append("basil.db is missing")
                else:
                    try:
                        tables, rows = _read_db(scratch / "basil.db")
                        if not rows:
                            problems.append("the database copy is empty")
                    except (sqlite3.Error, ValueError) as exc:
                        problems.append(f"the database can't be read ({exc})"[:160])
                manifest = self._saved(MANIFEST)
                if manifest.get("date") == latest["date"]:
                    problems += [f"{n} is missing" for n in manifest.get("names", [])
                                 if n != "basil.db" and not (scratch / n).exists()]
                for f in sorted(scratch.glob("*.y*ml")):
                    try:
                        yaml.safe_load(f.read_text(encoding="utf-8"))
                    except (yaml.YAMLError, UnicodeError):
                        problems.append(f"{f.name} can't be read")
            except OSError as exc:
                problems.append(f"the copy failed ({type(exc).__name__})")
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        # a zip still being written isn't a broken one, so only settled snapshots are read
        zips = [p for p in (self.folder.parent / "snapshots").glob("*.zip") if time.time() - p.stat().st_mtime > 600]
        if zips:
            newest = max(zips, key=lambda p: p.stat().st_mtime)
            try:
                with zipfile.ZipFile(newest) as zf:
                    bad = zf.testzip()
                if bad:
                    problems.append(f"code snapshot {newest.name} has a damaged file")
            except (OSError, zipfile.BadZipFile):
                problems.append(f"code snapshot {newest.name} can't be opened")
        line = (f"restore drill failed: {'; '.join(problems[:3])}" if problems else
                f"restore drill passed {today:%b} {today.day} ({tables} tables, {rows:,} rows read back)")
        result = {"at": today.isoformat(), "date": (latest or {}).get("date", ""), "ok": not problems,
                  "problems": problems, "line": line}
        self.db.set_setting(DRILL, json.dumps(result))
        return result

    def drill_if_due(self) -> dict[str, Any]:
        """This week's result: run again after a week, and every time until a failed one passes."""
        last = self._saved(DRILL)
        try:
            fresh = (self.clock.now().date() - date.fromisoformat(last["at"])).days < DRILL_DAYS
        except (KeyError, TypeError, ValueError):
            fresh = False
        return last if fresh and last.get("ok") else self.drill()

    def due(self) -> bool:
        now = self.clock.now()
        latest = self.latest()
        return now.hour >= self.at_hour and (latest is None or latest["date"] != now.date().isoformat())

    async def tick(self) -> None:
        """Back up if due, and say a problem once a day."""
        problem = ""
        try:
            if self.due():
                await asyncio.to_thread(self.run)
                problem = self.warning
        except BackupError as exc:
            log.error("%s", exc)
            problem = str(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("nightly backup failed")
            problem = f"Tonight's backup failed ({type(exc).__name__}). I'll keep trying."
        if not problem or self.notify is None:
            return
        try:
            today = self.clock.now().date().isoformat()
            if self.db.get_setting(TOLD, "") != today:
                await self.notify(problem)
                self.db.set_setting(TOLD, today)
        except Exception:  # noqa: BLE001
            log.exception("couldn't say the backup problem")

    def start(self, every_s: float = 1800.0) -> None:
        async def loop() -> None:
            while True:
                await self.tick()
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="backups")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
