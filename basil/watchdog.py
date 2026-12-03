"""Self-healing (BACKLOG §23): a watchdog that notices a crashed background loop, restarts it, checks it stayed
up, and tells the user only when it couldn't fix it.

The nightly self-check (selfcheck.py) restarts crashed loops once a night at 4 AM; this does the same every two
minutes, so a loop that dies at 9 AM (reminders, the inbox watch, heads-up) is back within minutes, not tomorrow.

* A loop "crashed" when its task ended with an exception. One that ended on its own terms (switched off, a
  one-shot) or was cancelled is left alone.
* Restart, then verify: after a moment the new task must still be running. A restart that raises, a task that
  dies straight away, or a third crash within an hour means it isn't fixable from here: Basil stops restarting
  that loop and tells the user once, with the error. Every fix that worked stays silent (smarter, not naggy) and is
  kept in the watchdog's log for Systems.
* Lock watchers are never restarted automatically (selfcheck.NO_AUTO_RESTART): they're reported, the same rule
  the self-check follows. Nothing here touches the supervisor, the locks, the alarm or the garage.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from typing import Any, Awaitable, Callable

from .selfcheck import NO_AUTO_RESTART

log = logging.getLogger(__name__)

LOG_KEY = "watchdog.log"
MAX_LOG = 30
GIVE_UP = 3            # crashes within WINDOW_S before the watchdog stops restarting a loop
WINDOW_S = 3600.0
VERIFY_S = 1.0


def _why(task: Any) -> str | None:
    """The crash reason if this task ended with an exception, else None (running, cancelled or finished)."""
    if task is None or not task.done() or task.cancelled():
        return None
    exc = task.exception()
    return f"{type(exc).__name__}: {exc}"[:160] if exc is not None else None


class Watchdog:
    def __init__(self, db: Any, clock: Any, jobs: Callable[[], list[tuple[str, Any]]],
                 notify: Callable[[str, str], Awaitable[Any]] | None = None, verify_s: float = VERIFY_S) -> None:
        self.db, self.clock, self.jobs, self.notify = db, clock, jobs, notify
        self.verify_s = verify_s
        self.crashes: dict[str, deque[float]] = {}
        self.given_up: set[str] = set()
        self._task: asyncio.Task[Any] | None = None

    def _record(self, name: str, what: str, why: str) -> dict[str, Any]:
        row = {"at": self.clock.now().isoformat(timespec="minutes"), "job": name, "what": what, "why": why}
        try:
            old = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except ValueError:
            old = []
        self.db.set_setting(LOG_KEY, json.dumps(([row] + [r for r in old if isinstance(r, dict)])[:MAX_LOG]))
        return row

    def history(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except ValueError:
            return []
        return rows if isinstance(rows, list) else []

    async def _tell(self, name: str, text: str) -> None:
        if self.notify is not None:
            try:
                await self.notify("watchdog", text)
            except Exception:  # noqa: BLE001 - the log still has it
                log.exception("watchdog: notify failed")

    async def tick(self) -> list[dict[str, Any]]:
        """One pass over the loops: restart and verify what crashed; report only what couldn't be fixed."""
        out: list[dict[str, Any]] = []
        for name, obj in self.jobs():
            if name in self.given_up:
                continue
            why = _why(getattr(obj, "_task", None))
            if why is None:
                continue
            if name in NO_AUTO_RESTART:
                self.given_up.add(name)
                out.append(self._record(name, "left for the user", why))
                await self._tell(name, f"{name} stopped ({why}). It's near the locks, so I didn't restart it.")
                continue
            now = time.monotonic()
            seen = self.crashes.setdefault(name, deque())
            seen.append(now)
            while seen and now - seen[0] > WINDOW_S:
                seen.popleft()
            if len(seen) >= GIVE_UP:
                self.given_up.add(name)
                out.append(self._record(name, "gave up", why))
                await self._tell(name, f"{name} crashed {len(seen)} times in the last hour, so I stopped restarting "
                                       f"it. Last error: {why}")
                continue
            try:
                obj._task = None
                obj.start()
            except Exception as err:  # noqa: BLE001
                self.given_up.add(name)
                out.append(self._record(name, "restart failed", f"{why}; then {type(err).__name__}: {err}"[:200]))
                await self._tell(name, f"{name} stopped ({why}) and wouldn't restart: {err}"[:300])
                continue
            await asyncio.sleep(self.verify_s)
            again = _why(getattr(obj, "_task", None))
            if again is not None:
                self.given_up.add(name)
                out.append(self._record(name, "died again", again))
                await self._tell(name, f"{name} stopped ({why}); I restarted it and it died again: {again}"[:300])
                continue
            out.append(self._record(name, "restarted", why))
            log.warning("watchdog: restarted %s after %s", name, why)
        return out

    def start(self, every_s: float = 120.0) -> None:
        async def loop() -> None:
            while True:
                await asyncio.sleep(every_s)
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("watchdog tick failed")

        self._task = asyncio.get_running_loop().create_task(loop(), name="watchdog")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
