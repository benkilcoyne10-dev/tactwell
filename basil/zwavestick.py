"""Z-Wave stick firmware on Going live: worth knowing before the lock is paired.

Home Assistant's docs ask 800-series sticks (the user's SONOFF PZG23 is one) for firmware 7.23.2 or newer
(https://www.home-assistant.io/docs/z-wave/controllers/). The version comes from Z-Wave JS through Home
Assistant's WebSocket command ``zwave_js/network_status`` (read only, admin token), under
``controller.firmware_version``. Anything unreadable, or a version this rule can't judge, adds no row.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

import aiohttp

MINIMUM = (7, 23, 2)


async def network_status(url: str, token: str, entry_id: str, timeout: float = 4.0) -> dict[str, Any]:
    """``zwave_js/network_status``'s result, on its own short connection."""
    ws_url = url.rstrip("/").replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"

    async def run() -> dict[str, Any]:
        async with aiohttp.ClientSession() as session, session.ws_connect(ws_url) as ws:
            await ws.receive_json()  # auth_required
            await ws.send_json({"type": "auth", "access_token": token})
            if (await ws.receive_json()).get("type") != "auth_ok":
                raise PermissionError("Home Assistant WebSocket auth failed")
            await ws.send_json({"id": 1, "type": "zwave_js/network_status", "entry_id": entry_id})
            while True:
                reply = await ws.receive_json()
                if reply.get("id") == 1 and reply.get("type") == "result":
                    if not reply.get("success"):
                        raise RuntimeError(f"zwave_js/network_status failed: {reply.get('error')}")
                    return reply.get("result") or {}

    return await asyncio.wait_for(run(), timeout)


def assess(version: Any) -> tuple[str, str] | None:
    """(status, detail) for a firmware version, or None when it can't be judged."""
    parts = tuple(int(p) for p in re.findall(r"\d+", str(version or ""))[:3])
    if len(parts) < 2 or parts[0] < 7:  # another numbering scheme: the 7.x minimum says nothing about it
        return None
    if len(parts) == 2 and parts == MINIMUM[:2]:
        return None  # "7.23" alone doesn't say whether it's .1 or .2
    shown = ".".join(map(str, parts))
    if parts < MINIMUM[:len(parts)]:
        return "warn", f"{shown}, older than 7.23.2"
    return "done", shown


async def firmware(url: str, token: str, entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    """The stick's (status, detail) read live, or None when there's no Z-Wave JS or it can't be read."""
    entry = next((e for e in entries if e.get("domain") == "zwave_js" and e.get("state") in (None, "loaded")
                  and e.get("entry_id")), None)
    if entry is None:
        return None
    try:
        result = await network_status(url, token, str(entry["entry_id"]))
        return assess((result.get("controller") or {}).get("firmware_version"))
    except Exception:  # noqa: BLE001  (unreadable: say nothing)
        return None
