""""If this PC died today, what would I lose?": what exists only on this disk. Read-only, no model call.

Git is asked what isn't on a remote and the backup record when a restore was last proven; nothing is changed
or fetched. The nightly backup lives beside the database, so it is named as lost too.
"""
from __future__ import annotations

import asyncio
import re
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

_ASK = re.compile(r"^(?:basil[, ]+)?(?:if (?:this|the|my) (?:pc|computer|laptop) (?:died|broke|got stolen|was stolen)"
                  r"(?: today| tonight| right now)?,? )?what would (?:i|we) lose(?: if (?:this|the|my) "
                  r"(?:pc|computer|laptop) (?:died|broke|got stolen|was stolen)(?: today| tonight)?)?$", re.I)
_GOOD = re.compile(r"^(?:basil[, ]+)?(?:are (?:my|the|your) backups (?:good|ok|okay|fine|working)|"
                   r"(?:how are|check) (?:my|the|your) backups)$", re.I)
_LAST = re.compile(r"^(?:basil[, ]+)?(?:when was (?:my|the|your) (?:last|latest|newest) backup|"
                   r"when did you (?:last back(?:ed)? (?:(?:yourself|everything) )?up|back up last)|did you (?:back(?: (?:yourself|everything))? up|do a backup) (?:today|tonight|last night))$", re.I)
NEEDS_PC = re.compile(r"\b(?:pc|computer|laptop)\b", re.I)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10,
                          check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def code_line(repo: Path, run: Callable[..., str] = git) -> str:
    try:
        if not run(repo, "remote").strip():
            return "My code has no copy off this PC."
        unpushed = int(run(repo, "rev-list", "--count", "HEAD", "--not", "--remotes").strip())
        loose = len(run(repo, "status", "--porcelain").splitlines())
    except (OSError, ValueError, subprocess.SubprocessError):
        return "I couldn't ask Git what's been pushed."
    if not (unpushed or loose):
        return "My code is all on the remote, as of the last push I know of."
    parts = [_n(unpushed, "commit") + " never pushed"] * bool(unpushed)
    parts += [_n(loose, "file change") + " never committed"] * bool(loose)
    return f"Of my code: {' and '.join(parts)}."


class IfPcDied:
    def __init__(self, backups: Any, repo: Path, run: Callable[..., str] = git, house: Any = None) -> None:
        self.backups, self.repo, self.run, self.house = backups, repo, run, house

    def good(self) -> str:
        """The last restore drill, and the age of Home Assistant's own backup when its sensor was read."""
        drill = self.backups._saved("backup.drill")
        try:
            day = date.fromisoformat(drill["at"])
            tail = "passed" if drill["ok"] else f"failed: {'; '.join(drill.get('problems', [])[:2])}"
            said = f"My last restore drill, {day:%B} {day.day}, {tail}."
        except (KeyError, TypeError, ValueError):
            said = "No restore drill has run yet."
        last = getattr(self.house, "last", None)
        if last is not None:
            days = (self.house.clock.now().date() - last.date()).days
            ago = "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"
            said += f" Home Assistant's last automatic backup was {ago}."
        return said

    def last_backup(self) -> str:
        latest = self.backups.latest()
        if not latest:
            return "I haven't made a backup yet."
        try:
            at = datetime.fromtimestamp((self.backups.folder / latest["date"] / "basil.db").stat().st_mtime)
            clock = f" at {at:%I:%M %p}".replace(" at 0", " at ")
        except OSError:
            clock = ""
        day = date.fromisoformat(latest["date"])
        return f"My last backup was {day:%A}, {day:%B} {day.day}{clock}. It's kept on this PC."

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        said = " ".join(text.replace("’", "'").split()).strip(" .?!")
        if person and _GOOD.match(said):
            return self.good(), "backups_good"
        if person and _LAST.match(said):
            return await asyncio.to_thread(self.last_backup), "last_backup"
        if not (person and _ASK.match(said) and NEEDS_PC.search(said)):
            return None
        code = await asyncio.to_thread(code_line, self.repo, self.run)
        drill = self.backups._saved("backup.drill")
        try:
            day = date.fromisoformat(drill["date" if drill.get("date") else "at"])
            proven = (f" The last restore I proved was {day:%B} {day.day}." if drill.get("ok")
                      else " The last restore drill failed.")
        except (KeyError, TypeError, ValueError):
            proven = " No restore has been proven yet."
        return ("My database, your papers and scans, and the nightly backups are all on this disk, so they'd go. "
                f"{code}{proven}"), "if_pc_died"
