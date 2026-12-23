"""Per-device keys: the phone, the tablet and anything else that
reaches Basil over the network each get their own revocable key, so a lost phone means revoking one device, not
rotating everything.

* A key is shown once, to the device it's for, and only its SHA-256 hash is kept (the settings table), next to a
  name, when it was made, when it was last used, and whether it's revoked.
* The master token in .env keeps working (Basil never edits .env). Once every device has its own key, the user can
  rotate the master token and nothing he uses breaks.
* A device signed in with its own key can't make keys or revoke other devices; that takes the master token or
  this PC. It may revoke itself.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

PREFIX = "bdk_"  # a device key, never mistaken for the master token
KEY = "auth.device_keys"
TOUCH_EVERY_S = 300  # last-used is written at most every five minutes per device
MAX_DEVICES = 20


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class DeviceKeys:
    def __init__(self, db: Any, time_fn: Any = time.time) -> None:
        self.db = db
        self._time = time_fn

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(data))

    def mint(self, name: str) -> dict[str, Any]:
        """A new key for one device: returned once (with "key"), kept only as a hash."""
        data = self._load()
        live = [i for i, d in data.items() if not d.get("revoked")]
        # every press of "Connect a phone" makes a key, so the oldest one no phone ever used gives way
        unused = [i for i in live if data[i].get("last_seen") == data[i].get("created")]
        if len(live) >= MAX_DEVICES and unused:
            del data[min(unused, key=lambda i: float(data[i].get("created") or 0))]
        elif len(live) >= MAX_DEVICES:
            raise ValueError(f"{MAX_DEVICES} devices already have keys; revoke one first")
        key = PREFIX + secrets.token_urlsafe(32)
        dev_id = secrets.token_hex(4)
        now = self._time()
        clean = " ".join(str(name or "Device").split())[:40] or "Device"
        data[dev_id] = {"name": clean, "hash": _hash(key), "created": now, "last_seen": now, "revoked": None}
        self._save(data)
        return {"id": dev_id, "name": clean, "key": key}

    def check(self, key: str) -> str | None:
        """The device a key belongs to, or None (wrong, revoked, or not a device key)."""
        if not key or not key.startswith(PREFIX):
            return None
        want = _hash(key)
        data = self._load()
        for dev_id, d in data.items():
            if not d.get("revoked") and secrets.compare_digest(str(d.get("hash", "")), want):
                now = self._time()
                seen = float(d.get("last_seen") or 0)
                # the very first use is always written: "Connect a phone" is waiting to see it
                if now - seen >= TOUCH_EVERY_S or (now > seen and seen == d.get("created")):
                    d["last_seen"] = now
                    self._save(data)
                return dev_id
        return None

    def revoked(self, dev_id: str) -> bool:
        """True once this device's key has been revoked (an unreadable store says no: its key already fails)."""
        try:
            return bool(self._load().get(str(dev_id), {}).get("revoked"))
        except Exception:  # noqa: BLE001
            return False

    def revoke(self, dev_id: str) -> bool:
        data = self._load()
        d = data.get(str(dev_id))
        if d is None or d.get("revoked"):
            return False
        d["revoked"] = self._time()
        self._save(data)
        return True

    def list(self) -> list[dict[str, Any]]:
        """Every device, newest first, never with its hash."""
        rows = [{"id": i, **{k: v for k, v in d.items() if k != "hash"}} for i, d in self._load().items()]
        return sorted(rows, key=lambda r: (bool(r.get("revoked")), -float(r.get("created") or 0)))
