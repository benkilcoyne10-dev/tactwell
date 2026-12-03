"""The install order for the user's Black Friday gear (the user, Nov 28 2026: "As packages come in create an [order] in which
to install them").

Everything he ordered on Nov 27, in the order it has to go in: the hub first, then the radios on it, then what
pairs to them, the network before the cameras, the tablet before the speakerphones that pair to it. As boxes are
delivered, an item whose box category matches is marked "probably here" (Amazon's mails name a category, "Tablets
+1", never every item). The user ticks "here" and "installed", and the plan always says what's ready next: an item is
ready when it's here and everything it depends on is installed. A delivery that makes something ready gets one
heads-up, never more.
"""
from __future__ import annotations

import json
import re
from typing import Any

KEY = "installplan.state"  # {item key: {"here": bool, "installed": bool, "told": bool}}

# key, name, the box category words that mean it may be in a delivered box, what it needs installed first, the step
ITEMS: tuple[dict[str, Any], ...] = (
    {"key": "ha_green", "name": "Home Assistant Green", "box": r"ameridroid", "needs": (),
     "step": "Ethernet to the router and power; open homeassistant.local:8123 and make your account."},
    {"key": "zigbee", "name": "SONOFF ZBDongle-E (Zigbee)", "box": r"electronics|computer", "needs": ("ha_green",),
     "step": "Into the Green on a USB extension cable (away from the Green itself), then add ZHA."},
    {"key": "zwave", "name": "SONOFF PZG23 (Z-Wave)", "box": r"electronics|computer", "needs": ("ha_green",),
     "step": "Into the Green's other USB port, then add Z-Wave JS."},
    {"key": "plugs", "name": "ThirdReality smart plugs (4)", "box": r"electronics|smart home|tools|home improvement",
     "needs": ("zigbee",), "step": "Pair these first: they extend the Zigbee mesh for the sensors."},
    {"key": "sensors", "name": "ThirdReality contact + motion sensors", "box": r"electronics|smart home|security",
     "needs": ("plugs",), "step": "Pair them near the Green, then mount them on the doors and in the hall."},
    {"key": "lock", "name": "Schlage BE469 (front door)", "box": r"door hardware|hardware|tools|home improvement",
     "needs": ("zwave",), "step": "Install on the front door, then add it with S2 security from the Z-Wave page."},
    {"key": "garage", "name": "meross MSG100HK garage opener", "box": r"electronics|smart home|garage",
     "needs": ("ha_green",), "step": "Wire it to the opener and pair it through HomeKit in Home Assistant."},
    {"key": "poe", "name": "TP-Link PoE switch", "box": r"electronics|computer|networking|office", "needs": (),
     "step": "Next to the router: one cable from the router, then power."},
    {"key": "cable", "name": "AULLOV outdoor Ethernet cable (3 × 100 ft)", "box": r"electronics|computer|office|video",
     "needs": (), "step": "Run the camera lines before you mount anything."},
    {"key": "cameras", "name": "Reolink RLC-520A + RLC-510A", "box": r"security cameras|video surveillance|camera",
     "needs": ("poe", "cable"), "step": "Plug each into the PoE switch, set a password in the Reolink app, then mount."},
    {"key": "tablet", "name": "Galaxy Tab A11+ (the wall station)", "box": r"tablet", "needs": (),
     "step": "Charge it, join the Wi-Fi, and open Basil on it."},
    {"key": "luna", "name": "EMEET Luna (2)", "box": r"electronics|office|computer|tablet", "needs": ("tablet",),
     "step": "Pair one to the tablet for far-field listening; the second goes where you want Basil's ears next."},
)
_BY_KEY = {i["key"]: i for i in ITEMS}


class InstallPlan:
    def __init__(self, db: Any, packages: Any = None, notify: Any = None) -> None:
        self.db, self.packages, self.notify = db, packages, notify

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(data))

    def _delivered_boxes(self) -> list[str]:
        try:
            rows = self.packages.arriving() if self.packages is not None else []
        except Exception:  # noqa: BLE001
            rows = []
        return [str(r.get("label") or r.get("sender") or "") for r in rows if r.get("status") == "delivered"]

    def mark(self, key: str, here: bool | None = None, installed: bool | None = None) -> dict[str, Any]:
        if key not in _BY_KEY:
            raise KeyError(key)
        data = self._load()
        s = data.setdefault(key, {})
        if here is not None:
            s["here"] = bool(here)
        if installed is not None:
            s["installed"] = bool(installed)
            if installed:
                s["here"] = True
        self._save(data)
        return self.plan()

    def plan(self) -> dict[str, Any]:
        data = self._load()
        boxes = self._delivered_boxes()
        rows = []
        for item in ITEMS:
            s = data.get(item["key"], {})
            maybe = not s.get("here") and any(re.search(item["box"], b, re.I) for b in boxes)
            installed = bool(s.get("installed"))
            blocked = [_BY_KEY[n]["name"] for n in item["needs"] if not data.get(n, {}).get("installed")]
            here = bool(s.get("here"))
            state = ("installed" if installed else "ready" if here and not blocked else
                     "waiting" if here else "maybe here" if maybe else "on the way")
            rows.append({"key": item["key"], "name": item["name"], "step": item["step"], "state": state,
                         "needs": blocked})
        ready = [r for r in rows if r["state"] == "ready"]
        done = sum(1 for r in rows if r["state"] == "installed")
        return {"items": rows, "next": ready[0] if ready else None, "installed": done, "total": len(rows)}

    async def on_packages(self) -> str | None:
        """After a package scan: one heads-up the first time something becomes ready (or probably arrived)."""
        data = self._load()
        p = self.plan()
        fresh = [r for r in p["items"] if r["state"] in ("ready", "maybe here") and not data.get(r["key"], {}).get("told")]
        if not fresh:
            return None
        for r in fresh:
            data.setdefault(r["key"], {})["told"] = True
        self._save(data)
        first = fresh[0]
        line = (f"{first['name']} looks like it's here. In the install order it goes: {first['step']}"
                if first["state"] == "maybe here" else f"Ready to install next: {first['name']}. {first['step']}")
        if self.notify is not None:
            await self.notify(line)
        return line
