"""Power watch: the laptop Basil lives on, plugged in or on battery.

Basil runs on the user's laptop, and everything (the overnight builds included) stops when it sleeps, so he watches
its power the way JARVIS watches the suit's: one line when it's low on battery (once per discharge: plugging
in re-arms it), and one at 8:45 PM when it's unplugged a quarter hour before the overnight builds start. The
reading comes from Windows (vitals.battery); a machine with no battery never says anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

log = logging.getLogger(__name__)

LOW = 25
EVENING = (20, 45)  # a quarter hour before the overnight builds
KEY = "power.watch"


def _span(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m:02d} m" if h else f"{m} minutes"


class PowerWatch:
    def __init__(self, db: Any, clock: Any, notifier: Any, read: Callable[[], dict[str, Any] | None] | None = None) -> None:
        from ..vitals import battery

        self.db = db
        self.clock = clock
        self.notifier = notifier
        self.read = read or battery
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
        if pct <= LOW and not st.get("low"):
            left = f", about {_span(b['minutes_left'])} left" if b.get("minutes_left") else ""
            said = f"My laptop is at {pct}% on battery{left}. When it sleeps, I go quiet until it's plugged in."
            st["low"] = True
        elif (now.hour, now.minute) >= EVENING and now.hour < 21 and st.get("evening") != now.date().isoformat():
            said = (f"My laptop is on battery at {pct}%. The overnight builds start at 9 and stop when it sleeps, "
                    "so it needs a charger for tonight's.")
            st["evening"] = now.date().isoformat()
        if not said:
            return ""
        self.db.set_setting(KEY, json.dumps(st))
        if self.notifier is not None:
            await self.notifier.notify("power", said, speak=False)
        return said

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
