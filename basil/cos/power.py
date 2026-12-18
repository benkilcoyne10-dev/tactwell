"""Power watch: the laptop Basil lives on, plugged in or on battery.

Basil can run on a laptop, and everything (the overnight builds included) stops when it sleeps, so he watches
its power the way JARVIS watches the suit's: one line when it's low on battery (once per discharge: plugging
in re-arms it), and one at 8:45 PM when it's unplugged a quarter hour before the overnight builds start. The
reading comes from Windows (vitals.battery); a machine with no battery never says anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

LOW = 25
EVENING = (20, 45)  # a quarter hour before the overnight builds
KEY = "power.watch"
# "is your laptop plugged in?", "what's the laptop battery": his phone's battery is another question
ASKED = re.compile(r"^(?:(?:is (?:your|the|my) (?:laptop|computer|pc)|are you) (?:plugged in|charging|on battery)"
                   r"|(?:what(?:'s| is)|how(?:'s| is)) (?:your|the|my) (?:laptop|computer|pc)(?:'s)? battery(?: at| level| doing)?"
                   r"|(?:what(?:'s| is) the |how(?:'s| is) (?:the|my) )?(?:laptop|computer|pc) battery(?: at| level)?"
                   r"|(?:what(?:'s| is)|how(?:'s| is)) your battery(?: at| level| doing)?"
                   r"|how much battery (?:do you have|have you got|does (?:your|the|my) (?:laptop|computer|pc) have)(?: left)?)\??$", re.I)
# "how much free space do you have": the disk Basil is on. A bare "how much space is left" could be anything
ASKED_DISK = re.compile(r"^how much (?:free (?:disk )?space|disk space|(?:free )?storage|space is free) "
                        r"(?:is (?:there|left)(?= on)|is (?:there|left)|is(?= on)|do (?:you|i) have(?: left)?|have you got(?: left)?)"
                        r"(?: on (?:your|the|this) (?:laptop|computer|pc|disk|drive))?\??$", re.I)


def _span(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m:02d} m" if h else f"{m} minutes"


class PowerWatch:
    def __init__(self, db: Any, clock: Any, notifier: Any, read: Callable[[], dict[str, Any] | None] | None = None,
                 disk: Callable[[str], Any] = shutil.disk_usage) -> None:
        from ..vitals import battery

        self.db = db
        self.clock = clock
        self.notifier = notifier
        self.read = read or battery
        self.disk = disk
        self._task: asyncio.Task[Any] | None = None

    def _state(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            raw = {}
        return raw if isinstance(raw, dict) else {}

    async def tick(self) -> str:
        """Check the battery once; returns what was said (or "")."""
        b = self.read()
        if not b:
            return ""
        st = self._state()
        if b.get("plugged"):
            if st.get("low"):
                st["low"] = False  # charging again: the next time it runs low is worth saying
                self.db.set_setting(KEY, json.dumps(st))
            return ""
        now = self.clock.now()
        pct = int(b.get("percent") or 0)
        said = ""
        left = f", about {_span(b['minutes_left'])} left" if b.get("minutes_left") else ""  # Windows' own figure
        if pct <= LOW and not st.get("low"):
            said = f"My laptop is at {pct}% on battery{left}. When it sleeps, I go quiet until it's plugged in."
            st["low"] = True
        elif (now.hour, now.minute) >= EVENING and now.hour < 21 and st.get("evening") != now.date().isoformat():
            said = (f"My laptop is on battery at {pct}%{left}. The overnight builds start at 9 and stop when it sleeps, "
                    "so it needs a charger for tonight's.")
            st["evening"] = now.date().isoformat()
        if not said:
            return ""
        self.db.set_setting(KEY, json.dumps(st))
        if self.notifier is not None:
            await self.notifier.notify("power", said, speak=False)
        return said

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        """The laptop's power, read from Windows now, with no model."""
        said = text.replace("\u2019", "'").strip()
        if ASKED_DISK.match(said):
            try:
                d = self.disk(str(Path(__file__).anchor))
            except OSError:
                return "I can't read the disk right now.", "disk"
            return f"{d.free / 2**30:.0f} GB free of {d.total / 2**30:.0f} GB on this PC.", "disk"
        if not ASKED.match(said):
            return None
        b = self.read()
        if not b:
            return "I can't read a battery on this computer.", "power"
        pct = int(b.get("percent") or 0)
        if b.get("plugged"):
            return f"Plugged in, battery at {pct}%.", "power"
        left = f", about {_span(b['minutes_left'])} left" if b.get("minutes_left") else ""
        return f"On battery at {pct}%{left}.", "power"

    def start(self, interval: float = 300.0) -> None:
        if self.read() is None:
            return  # a desktop, or not Windows: nothing to watch

        async def loop() -> None:
            await asyncio.sleep(30)
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("power watch tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="power-watch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def battery_capacity() -> tuple[int, int] | None:
    """(design, full charge) in mWh from Windows' own battery report; None with no battery or no report."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "battery.xml"
        try:
            subprocess.run(["powercfg", "/batteryreport", "/xml", "/output", str(out)], check=True, timeout=30,
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return read_capacity(out.read_text(encoding="utf-8", errors="replace"))
        except (OSError, subprocess.SubprocessError):
            return None


def read_capacity(report: str) -> tuple[int, int] | None:
    design = re.search(r"<DesignCapacity>(\d+)</DesignCapacity>", report)
    full = re.search(r"<FullChargeCapacity>(\d+)</FullChargeCapacity>", report)
    if not design or not full or not int(design[1]) or not int(full[1]):
        return None
    return int(design[1]), int(full[1])
