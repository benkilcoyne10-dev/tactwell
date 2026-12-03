"""One Zigbee stack check: which stack owns the dongle, ZHA or Zigbee2MQTT, read from Home Assistant.

One USB coordinator can only be driven by one stack. If both ZHA and Zigbee2MQTT are set up, one of them is
fighting for the stick (usually showing as ZHA stuck in setup_retry, or Z2M's bridge offline), and devices
drop out at random. Systems shows the owner and flags the clash.

ZHA shows up as a config entry (domain ``zha``). Zigbee2MQTT runs as an add-on and talks to HA over MQTT, so it
shows up as its bridge entities (``*.zigbee2mqtt_bridge_*``); an MQTT entry alone doesn't mean Zigbee2MQTT.
Read only: Basil never removes or changes an integration.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

TTL_S = 600
BAD = ("unavailable", "unknown", "off")


def _z2m_bridge(states: list[dict[str, Any]]) -> dict[str, Any] | None:
    bridge = [s for s in states if "zigbee2mqtt_bridge" in str(s.get("entity_id", ""))]
    if not bridge:
        return None
    conn = next((s for s in bridge if str(s.get("entity_id", "")).endswith("connection_state")), None)
    if conn is not None:
        up = str(conn.get("state", "")).lower() not in BAD
    else:
        up = any(str(s.get("state", "")).lower() not in BAD for s in bridge)
    return {"up": up, "entities": len(bridge)}


def zigbee_stack(entries: list[dict[str, Any]], states: list[dict[str, Any]]) -> dict[str, Any]:
    """{'owner': 'ZHA'|'Zigbee2MQTT'|'both'|'none', 'ok': bool, 'detail': str, 'error': str}."""
    zha = [e for e in entries if e.get("domain") == "zha"]
    zha_up = any(e.get("state") in (None, "loaded") for e in zha)
    z2m = _z2m_bridge(states)
    if zha and z2m:
        working = [name for name, up in (("ZHA", zha_up), ("Zigbee2MQTT", z2m["up"])) if up]
        hint = (f"{working[0]} looks like it has the stick; remove the other" if len(working) == 1
                else "keep one and remove the other")
        return {"owner": "both", "ok": False, "detail": "ZHA and Zigbee2MQTT are both set up",
                "error": f"One dongle can't serve both stacks: {hint} (switching later means re-pairing devices)."}
    if zha:
        title = str(zha[0].get("title") or "ZHA")
        if not zha_up:
            return {"owner": "ZHA", "ok": False, "detail": f"ZHA · {title}",
                    "error": f"ZHA is {zha[0].get('state')}: check the dongle is plugged in and nothing else uses it."}
        return {"owner": "ZHA", "ok": True, "detail": f"ZHA owns the dongle · {title}", "error": ""}
    if z2m:
        if not z2m["up"]:
            return {"owner": "Zigbee2MQTT", "ok": False, "detail": "Zigbee2MQTT",
                    "error": "Zigbee2MQTT's bridge is offline: check the add-on's log for the dongle."}
        return {"owner": "Zigbee2MQTT", "ok": True, "detail": "Zigbee2MQTT owns the dongle", "error": ""}
    return {"owner": "none", "ok": False, "detail": "no Zigbee stack set up yet",
            "error": "Add the dongle as ZHA in Settings, Devices & services (the day-one playbook has the steps)."}


class ZigbeeCheck:
    """Caches the answer for Systems so the HUD's polling doesn't hit Home Assistant every few seconds."""

    def __init__(self, entries: Callable[[], Awaitable[list[dict[str, Any]]]],
                 states: Callable[[], Awaitable[list[dict[str, Any]]]], now: Callable[[], float] = time.time) -> None:
        self._entries, self._states, self._now = entries, states, now
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> dict[str, Any]:
        async with self._lock:
            if self._cache and self._now() - self._cache[0] < TTL_S:
                return self._cache[1]
            try:
                entries, states = await asyncio.gather(self._entries(), self._states())
                out = zigbee_stack(entries or [], states or [])
            except PermissionError:
                out = {"owner": "unknown", "ok": False, "detail": "can't read integrations",
                       "error": "Home Assistant's token needs an admin user to list integrations."}
            except Exception as exc:  # noqa: BLE001
                out = {"owner": "unknown", "ok": False, "detail": "Home Assistant unreachable",
                       "error": type(exc).__name__}
            self._cache = (self._now(), out)
            return out

    async def systems_line(self) -> dict[str, Any]:
        out = await self.get()
        return {"name": "Zigbee", "ok": out["ok"], "detail": out["detail"],
                **({"error": out["error"]} if out.get("error") and not out["ok"] else {})}
