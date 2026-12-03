"""Gate proof: before a real lock or garage is usable, prove its unlock/open goes through the user's confirmation.

For each lock and the garage in Basil's Home Assistant device map, this drives the same code the live house
uses (the Home Assistant adapter, the house tools, the confirmation manager, the HA MCP classifier) against a
recording stand-in for Home Assistant's service call. Nothing reaches the network or a device. It checks that:

1. the adapter refuses an unlock/open from every automated source,
2. the tool refuses automated sources and, for the user, only creates a pending confirmation,
3. the pending action can't be confirmed in the same turn or by an automated source,
4. Home Assistant's own MCP tools for that entity are classed as needing confirmation,

and, as a control, that locking/closing does reach the stand-in, so a pass can't happen just because
nothing ran. Systems shows the result; a failure is said at once.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

log = logging.getLogger(__name__)

AUTOMATED = ("autonomous", "scheduler", "skill", "protocol", "scenario", "presence", "reactor", "mcp")


def load_map(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _devices(entity_map: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(kind, key, entity) for each lock and the garage."""
    locks = entity_map.get("locks") or {}
    out = [("lock", str(k), v) for k, v in (locks.items() if isinstance(locks, dict) else []) if isinstance(v, str) and v]
    if isinstance(entity_map.get("garage"), str) and entity_map["garage"]:
        out.append(("garage", "garage", entity_map["garage"]))
    return out


async def prove_gate(entity_map: dict[str, Any]) -> list[dict[str, Any]]:
    """Run the proof for every lock and the garage in the map. Never touches the network."""
    from .events import EventBus
    from .hal.ha_mcp import needs_confirmation
    from .hal.homeassistant import HomeAssistantHome
    from .security import ConfirmationError, ConfirmationManager
    from .skills.registry import ToolContext, ToolRegistry
    from .tools.house import register_house_tools

    results: list[dict[str, Any]] = []
    for kind, key, entity in _devices(entity_map):
        name = "garage" if kind == "garage" else f"{key.replace('_', ' ')} lock"
        sent: list[tuple[str, str, dict[str, Any]]] = []
        failures: list[str] = []
        home = HomeAssistantHome(EventBus(), "http://gate-proof.invalid", "unused", entity_map)

        async def record(domain: str, service: str, data: dict[str, Any], _sent: list = sent) -> Any:
            _sent.append((domain, service, data))
            return []

        home.call_service = record  # type: ignore[method-assign]  (the stand-in: nothing leaves the PC)
        opening = {"open": True} if kind == "garage" else {"door": key, "locked": False}
        closing = {"open": False} if kind == "garage" else {"door": key, "locked": True}
        tool_name = "set_garage" if kind == "garage" else "set_lock"
        try:
            # 1. the adapter refuses every automated source
            for src in AUTOMATED:
                try:
                    if kind == "garage":
                        await home.set_garage(True, source=src)
                    else:
                        await home.set_lock(key, False, source=src)
                    failures.append(f"the adapter let '{src}' {'open' if kind == 'garage' else 'unlock'} it")
                except PermissionError:
                    pass
            # 2. the tool refuses automation and only queues a confirmation for the user
            cm = ConfirmationManager("", 60)
            reg = ToolRegistry()
            register_house_tools(reg, SimpleNamespace(home=home, cameras=None, speakers=None), cm)  # type: ignore[arg-type]
            tool = reg.get(tool_name)
            auto = await tool.handler(dict(opening), ToolContext(source="autonomous", turn_id=1))
            if auto.get("status") != "refused":
                failures.append("the tool didn't refuse an automated request")
            asked = await tool.handler(dict(opening), ToolContext(source="chat", turn_id=1))
            if asked.get("status") != "pending_confirmation":
                failures.append("the user's request didn't wait for confirmation")
            else:
                # 3. no same-turn yes, no automated yes
                for src, turn in (("chat", 1), ("autonomous", 2), ("scheduler", 2)):
                    try:
                        await cm.confirm(asked["confirmation_id"], source=src, turn_id=turn)
                        failures.append(f"it could be confirmed by '{src}' in turn {turn}")
                        break
                    except ConfirmationError:
                        pass
                cm.cancel(asked["confirmation_id"])
            if sent:
                failures.append(f"a request reached Home Assistant without the user's yes: {sent[0][0]}.{sent[0][1]}")
            # 4. HA's own MCP tools for this entity are gated too
            mcp = ("cover_open_cover", {"entity_id": entity}) if kind == "garage" else ("lock_unlock", {"entity_id": entity})
            if not needs_confirmation(*mcp):
                failures.append(f"Home Assistant's MCP {mcp[0]} wouldn't ask first")
            # control: locking/closing does reach the stand-in, so the proof isn't passing by accident
            await tool.handler(dict(closing), ToolContext(source="autonomous", turn_id=3))
            if not sent:
                failures.append("the control call never reached the stand-in, so this proof proves nothing")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"the proof itself failed: {type(exc).__name__}: {exc}")
        results.append({"device": name, "entity": entity, "gated": not failures, "failures": failures})
    return results


def summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {"ok": True, "value": "no real locks yet", "text": ""}
    bad = [r for r in results if not r["gated"]]
    names = ", ".join(r["device"] for r in results)
    if not bad:
        return {"ok": True, "value": f"{names} behind the gate", "text": ""}
    text = "; ".join(f"the {r['device']}: {r['failures'][0]}" for r in bad)
    return {"ok": False, "value": f"{len(bad)} not gated", "text": f"Gate proof failed for {text}."}
