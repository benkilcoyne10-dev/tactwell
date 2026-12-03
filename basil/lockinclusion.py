"""Lock inclusion check: did the Z-Wave lock join securely?

A Z-Wave lock that joins without security shows up in Home Assistant but won't lock or unlock: it ignores
commands that aren't encrypted. From the outside it looks like a flaky lock. Basil asks Z-Wave JS (through
Home Assistant's WebSocket, read only) for each mapped lock's security class once its interview is done, and
if it joined insecure, says the one fix, once. Nothing here operates a lock.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

log = logging.getLogger(__name__)

SETTING = "lockincl."  # lockincl.<entity_id> = {"secure": bool, "class": str}
# Z-Wave JS SecurityClass values
CLASSES = {0: "S2 Unauthenticated", 1: "S2 Authenticated", 2: "S2 Access Control", 7: "S0 Legacy"}
FIX = ("exclude it from Z-Wave JS, factory-reset the lock, then include it again within a couple of feet of the "
       "Z-Wave stick and pick S2 when it asks (S0 if S2 isn't offered). A secure include can take a minute.")


def assess_node(name: str, node: dict[str, Any]) -> dict[str, Any]:
    """From a ``zwave_js/node_status`` result: is the lock secure? ``ready`` False means try again later."""
    if not node.get("ready", True):
        return {"ready": False, "secure": None, "class": "", "text": ""}
    cls = node.get("highest_security_class")
    secure = bool(node.get("is_secure")) and cls is not None
    label = CLASSES.get(cls, f"class {cls}") if cls is not None else "none"
    if secure:
        text = f"The {name} joined Z-Wave securely ({label})."
        if cls == 7:
            text += " S0 works, just more slowly than S2."
    else:
        text = (f"The {name} joined Z-Wave without security, so it will ignore lock and unlock commands. "
                f"To fix it: {FIX}")
    return {"ready": True, "secure": secure, "class": label, "text": text}


class LockInclusionCheck:
    def __init__(self, home: Any, db: Any, notifier: Any, entity_map: dict[str, Any] | None = None,
                 interval_s: float = 1800) -> None:
        self.home = home
        self.db = db
        self.notifier = notifier
        self.map = entity_map if entity_map is not None else (getattr(home, "map", None) or {})
        self.interval_s = interval_s
        self._task: asyncio.Task[None] | None = None

    @property
    def available(self) -> bool:
        return callable(getattr(self.home, "ws_command", None))

    def locks(self) -> list[tuple[str, str]]:
        locks = self.map.get("locks") or {}
        return [(f"{str(k).replace('_', ' ')} lock", v) for k, v in locks.items() if isinstance(v, str) and v]

    def results(self) -> dict[str, dict[str, Any]]:
        out = {}
        for _, entity in self.locks():
            raw = self.db.get_setting(SETTING + entity)
            if raw:
                try:
                    out[entity] = json.loads(raw)
                except ValueError:
                    pass
        return out

    async def check(self) -> list[dict[str, Any]]:
        """Check each mapped lock not yet checked; return what was said."""
        if not self.available:
            return []
        said: list[dict[str, Any]] = []
        done = self.results()
        for name, entity in self.locks():
            if entity in done:
                continue
            try:
                entry = await self.home.ws_command({"type": "config/entity_registry/get", "entity_id": entity})
                if (entry or {}).get("platform") != "zwave_js" or not entry.get("device_id"):
                    self.db.set_setting(SETTING + entity, json.dumps({"secure": None, "class": "not Z-Wave"}))
                    continue
                node = await self.home.ws_command({"type": "zwave_js/node_status", "device_id": entry["device_id"]})
            except Exception as exc:  # noqa: BLE001  (HA offline, entity not there yet): try next round
                log.info("lock inclusion check for %s skipped: %s", entity, exc)
                continue
            out = assess_node(name, node or {})
            if not out["ready"]:
                continue  # still interviewing
            self.db.set_setting(SETTING + entity, json.dumps({"secure": out["secure"], "class": out["class"]}))
            if not out["secure"]:
                said.append(await self.notifier.notify("security", out["text"], urgent=False))
        return said

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("lock inclusion check failed")
            if self.locks() and len(self.results()) >= len(self.locks()):
                await asyncio.sleep(self.interval_s * 4)  # all checked; look again rarely for new locks
            else:
                await asyncio.sleep(self.interval_s)

    def start(self) -> None:
        if self.available and self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="lock-inclusion-check")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
