"""Home Assistant backup watch: the Green's own backups (Basil's restore drill covers only his files).

Read only: the backup integration's "Last successful automatic backup" sensor
(https://www.home-assistant.io/integrations/backup/), which counts automatic backups, not manual ones. When it
is three days old, Basil says so once and Systems shows it. A house with no such sensor, or one that can't be
read, says nothing. Nothing here starts, restores or deletes a backup.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

SUFFIX = "_last_successful_automatic_backup"
SAID = "habackup.said"  # the last success already spoken about ("never" when there has been none)
NEVER_SINCE = "habackup.never_since"
LIMIT = timedelta(days=3)


class HABackupWatch:
    def __init__(self, states: Callable[[], Awaitable[list[dict[str, Any]]]], db: Any, notifier: Any, clock: Any,
                 enabled: bool = True, interval_s: float = 3600) -> None:
        self._states, self.db, self.notifier, self.clock, self.interval_s = states, db, notifier, clock, interval_s
        self.enabled = enabled  # False with no house: never starts, says nothing
        self.line: dict[str, Any] | None = None  # the Systems line from the last check
        self.last: datetime | None = None  # the last automatic success it saw
        self._task: asyncio.Task[None] | None = None

    async def check(self) -> dict[str, Any] | None:
        """Read the sensor; return what was said, or None."""
        try:
            states = await self._states()
        except Exception as exc:  # noqa: BLE001  (unreachable: keep quiet, try next round)
            log.debug("backup watch: Home Assistant unreadable: %s", exc)
            self.line = None
            return None
        raw = next((str(s.get("state")) for s in states or []
                    if str(s.get("entity_id", "")).startswith("sensor.") and str(s["entity_id"]).endswith(SUFFIX)),
                   None)
        now = self.clock.now()
        self.last = None
        if raw == "unknown":  # never succeeded: count the three days from when Basil first saw that
            since = self.db.get_setting(NEVER_SINCE)
            if not since:
                since = now.isoformat()
                self.db.set_setting(NEVER_SINCE, since)
            late = now - datetime.fromisoformat(since) >= LIMIT
            key, detail = "never", "no successful automatic backup yet"
        else:
            try:
                last = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                age = now - last
            except (ValueError, TypeError):  # no sensor, "unavailable", or a shape this can't read
                self.line = None
                return None
            self.db.set_setting(NEVER_SINCE, "")
            late = age >= LIMIT
            local = self.last = last.astimezone(now.tzinfo)
            key = raw
            detail = f"last automatic backup {local.strftime('%b')} {local.day}"
        self.line = {"name": "Home Assistant backup", "ok": not late, "detail": detail,
                     **({"error": detail} if late else {})}
        if not late or self.db.get_setting(SAID) == key:
            return None
        said = (f"Home Assistant hasn't made a successful automatic backup since {detail.split('backup ', 1)[1]}."
                if key != "never" else "Home Assistant has made no successful automatic backup in the three days "
                                       "I've been watching.")
        out = await self.notifier.notify("security", said)  # a kind that also reaches the phone
        self.db.set_setting(SAID, key)
        return out

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("Home Assistant backup watch failed")
            await asyncio.sleep(self.interval_s)

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="ha-backup-watch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
