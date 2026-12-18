"""A Bluetooth scan with made-up devices, and a Bluetooth reader that returns it."""
from __future__ import annotations

import json
import time

from basil.bluetooth import Bluetooth

NOW = time.time()


ISO = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(s))  # noqa: E731


SCAN = {
    "radio": "On",
    "audio": [],
    "devices": [
        # a Pixel shows twice: its classic side (connected, with a class of device) and its LE side
        {"name": "Pixel 10", "mac": "AA11", "le": False, "connected": True, "battery": None, "cod": 5915148, "last": None},
        {"name": "Pixel 10", "mac": "AA12", "le": True, "connected": False, "battery": None, "cod": None, "last": ISO(NOW - 3600)},
        {"name": "HARPOON WL V2", "mac": "BB", "le": True, "connected": False, "battery": 15, "cod": None, "last": ISO(NOW - 7200)},
        {"name": "Xbox Wireless Controller", "mac": "CC", "le": True, "connected": False, "battery": 8, "cod": None,
         "last": ISO(NOW - 90 * 86400)},
        {"name": "Microsoft Bluetooth Mouse", "mac": "DD", "le": True, "connected": True, "battery": 46, "cod": None, "last": None},
    ],
}


def runner_for(scan: dict, said: list[str] | None = None):  # type: ignore[no-untyped-def]
    async def run(script: str) -> str:
        if said is not None:
            said.append(script)
        if "SetStateAsync" in script:
            return "Allowed"
        return json.dumps(scan)
    return run


def make(scan: dict = SCAN, db=None, said: list[str] | None = None) -> Bluetooth:  # type: ignore[no-untyped-def]
    return Bluetooth(db=db, runner=runner_for(scan, said), platform="win32", time_fn=lambda: NOW)
