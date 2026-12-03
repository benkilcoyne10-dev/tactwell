"""PIN check before real locks go live.

Without a PIN, unlocking a real door takes only a second "yes" in a later turn. That's fine on the simulator,
but once Basil's Home Assistant device map lists a real lock or the garage, the user should set a PIN first. This
reads the map file (no network), shows the gap on Systems, and says it once per new set of devices, with the
one command the user runs himself. Basil never writes the PIN or `.env`.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

COMMAND = r".venv\Scripts\python -m basil set-pin --write .env"
SETTING = "lockpin.warned"


def mapped_secure_devices(path: str | Path) -> list[str]:
    """Locks and the garage cover in the device map file (empty if there's no map or it isn't valid JSON)."""
    p = Path(path)
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    if not isinstance(data, dict):
        return []
    locks = data.get("locks") or {}
    out = [f"{str(k).replace('_', ' ')} lock" for k, v in (locks.items() if isinstance(locks, dict) else []) if v]
    if data.get("garage"):
        out.append("garage")
    return out


def pin_status(settings: Any) -> dict[str, Any]:
    devices = mapped_secure_devices(settings.ha_entity_map)
    pin_set = bool(settings.pin_hash)
    needed = bool(devices) and not pin_set
    if needed:
        names = ", ".join(devices)
        text = (f"Your Home Assistant device map now has real {names}, and no unlock PIN is set: right now a "
                f"second 'yes' is all it takes to open {'them' if len(devices) > 1 else 'it'}. Set one in a terminal "
                f"in the basil folder with {COMMAND}, then restart Basil.")
    elif devices:
        text = f"PIN set for {', '.join(devices)}."
    else:
        text = "No real locks or garage in the device map yet."
    return {"pin_set": pin_set, "devices": devices, "needed": needed, "command": COMMAND, "text": text}


def systems_line(settings: Any) -> dict[str, Any]:
    st = pin_status(settings)
    if st["pin_set"]:
        value = "set"
    elif st["needed"]:
        value = f"not set · {len(st['devices'])} real lock{'s' if len(st['devices']) != 1 else ''} mapped"
    else:
        value = "not set · no real locks yet"
    return {"key": "pin", "label": "Unlock PIN", "value": value, "ok": not st["needed"],
            **({"hint": COMMAND} if st["needed"] else {})}


class LockPinWatch:
    """Says the gap once per new set of mapped devices; quiet once a PIN is set."""

    def __init__(self, settings: Any, db: Any, notifier: Any, interval_s: float = 1800) -> None:
        self.settings = settings
        self.db = db
        self.notifier = notifier
        self.interval_s = interval_s
        self._task: asyncio.Task[None] | None = None

    async def check(self) -> dict[str, Any] | None:
        st = pin_status(self.settings)
        if not st["needed"]:
            return None
        sig = "|".join(sorted(st["devices"]))
        if self.db.get_setting(SETTING) == sig:
            return None
        self.db.set_setting(SETTING, sig)
        return await self.notifier.notify("security", st["text"], urgent=False)

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("lock PIN check failed")
            await asyncio.sleep(self.interval_s)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="lock-pin-check")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
