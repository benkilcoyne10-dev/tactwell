"""Sunrise lamp: one Home Assistant automation that turns a chosen plug or light on at sunrise.

Home Assistant holds the whole setting and runs it, so it works with this PC off; there is no scheduler here. An
automation made by hand is adopted by naming its id in the device map ("sunrise_lamp_automation").
"""
from __future__ import annotations

from typing import Any

import aiohttp

from .offline import HouseOffline

DEFAULT_ID = "sunrise_lamp"
DOMAINS = ("light", "switch")


async def _request(home: Any, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """One call to Home Assistant; None for a 404 (no such automation yet)."""
    if not getattr(home, "enabled", lambda: True)():  # the optional-integration switch, where there is one
        raise HouseOffline("House automations are switched off (Settings, optional integrations).")
    try:
        async with home.session.request(method, f"{home.url}{path}", headers=home.headers, json=body,
                                        timeout=aiohttp.ClientTimeout(total=15, sock_connect=4)) as resp:
            if resp.status == 404:
                return None
            if resp.status == 401:
                raise PermissionError("Home Assistant rejected the token (401). Check HA_TOKEN.")
            resp.raise_for_status()
            return await resp.json()
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise HouseOffline("Home Assistant didn't answer, so check the sunrise lamp before counting on it.") from exc


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _target(config: dict[str, Any] | None) -> str | None:
    action = _first((config or {}).get("actions") or (config or {}).get("action"))
    if not isinstance(action, dict):
        return None
    for holder in (action.get("target"), action.get("data"), action):
        if isinstance(holder, dict) and holder.get("entity_id"):
            return str(_first(holder["entity_id"]))
    return None


def _never(home: Any) -> set[str]:
    """Doors and the garage stay off the list even when one is wired as a switch."""
    entries = [*home.map.get("locks", {}).values(), home.map.get("garage")]
    return {e for e in entries if isinstance(e, str)}


async def read(home: Any) -> dict[str, Any]:
    if getattr(home, "mode", "") != "live" or not hasattr(home, "map"):
        return {"available": False, "why": "Needs a connected Home Assistant."}
    auto_id = str(home.map.get("sunrise_lamp_automation") or DEFAULT_ID)
    states = await _request(home, "GET", "/api/states") or []
    config = await _request(home, "GET", f"/api/config/automation/config/{auto_id}")
    by_id = {s["entity_id"]: s for s in states}
    mine = next((s for s in states if s["entity_id"].startswith("automation.")
                 and str(s.get("attributes", {}).get("id")) == auto_id), None)
    never = _never(home)
    choices = sorted(
        ({"entity_id": e, "name": s.get("attributes", {}).get("friendly_name") or e}
         for e, s in by_id.items() if e.split(".")[0] in DOMAINS and e not in never),
        key=lambda c: str(c["name"]).lower())
    return {
        "available": True,
        "on": bool(mine and mine.get("state") == "on"),
        "entity_id": _target(config),
        "next_sunrise": by_id.get("sun.sun", {}).get("attributes", {}).get("next_rising"),
        "choices": choices,
        "automation": mine["entity_id"] if mine else None,
        "exists": config is not None,
    }


async def save(home: Any, enabled: bool, entity_id: str | None = None) -> dict[str, Any]:
    now = await read(home)
    if not now["available"]:
        raise ValueError(now["why"])
    auto_id = str(home.map.get("sunrise_lamp_automation") or DEFAULT_ID)
    wanted = entity_id or now["entity_id"]
    if enabled and not wanted:
        raise ValueError("Pick a plug or light first.")
    changed = bool(wanted) and (wanted != now["entity_id"] or not now["exists"])
    if changed:
        if wanted not in {c["entity_id"] for c in now["choices"]}:
            raise ValueError("That isn't a plug or light Home Assistant knows.")
        config = await _request(home, "GET", f"/api/config/automation/config/{auto_id}") or {
            "alias": "Sunrise lamp", "mode": "single", "condition": [],
            "trigger": [{"platform": "sun", "event": "sunrise"}]}
        for old in ("action", "actions"):
            config.pop(old, None)
        config["action"] = [{"service": f"{wanted.split('.')[0]}.turn_on", "target": {"entity_id": wanted}}]
        await _request(home, "POST", f"/api/config/automation/config/{auto_id}", config)
        now = await read(home)  # a new automation only now has its entity
    if now["automation"] and now["on"] != enabled:
        await home.call_service("automation", "turn_on" if enabled else "turn_off", {"entity_id": now["automation"]})
        now["on"] = enabled
    elif enabled and not now["automation"]:
        raise HouseOffline("Home Assistant saved it but hasn't loaded it yet. Check again in a moment.")
    return now
