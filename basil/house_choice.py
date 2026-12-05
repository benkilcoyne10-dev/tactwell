"""The first-run question "Do you use Home Assistant?", also under Settings, and whether the house is off or the
demo (simulated) one.

Only a new store is asked, and only while ``HARDWARE_MODE`` is not set. A set ``HARDWARE_MODE`` wins over the
answer. Nothing here touches the network except :func:`find`, which the user has to ask for.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

from . import discover
from .hal.offline import ANSWERED_KEY, CHOICE_KEY, MODE_KEY, chosen_mode

DEVICES_KEY = "house.devices"
HA_ADDRESS = "http://homeassistant.local:8123"  # the address Home Assistant has out of the box; nothing else is tried

# What can be stored. Only Home Assistant is asked about now; the others are older answers, kept as they were saved.
DEVICES = ("home_assistant", "camera", "cast", "alexa")


def _locked(app: Any) -> str:
    if app.settings.hardware_mode_defaulted:
        return ""
    return f"HARDWARE_MODE={app.env_hardware_mode} is set in .env, and it wins. Remove that line to choose here."


def _devices(app: Any) -> list[str]:
    try:
        saved = json.loads(app.db.get_setting(DEVICES_KEY, "[]") or "[]")
    except ValueError:
        return []
    return [d for d in DEVICES if d in saved]


def read(app: Any) -> dict[str, Any]:
    next_start = chosen_mode(app.env_hardware_mode, app.db, app.settings.hardware_mode_defaulted)
    return {
        "ask": bool(app.settings.hardware_mode_defaulted and app.db.get_setting(CHOICE_KEY, "")
                    and not app.db.get_setting(ANSWERED_KEY, "")),
        "devices": _devices(app),
        "house": {"simulator": "demo"}.get(next_start, next_start),
        "restart_needed": next_start != app.hardware.mode,
        "locked": _locked(app),
    }


def save(app: Any, data: dict[str, Any]) -> dict[str, Any]:
    """{"skip": true}, or "devices" (a list, [] for none) and/or "house" ("off" or "demo"). Everything is checked
    before anything is written."""
    skip = data.get("skip") is True
    devices = [] if skip else data.get("devices")
    house = "off" if skip else data.get("house")
    if devices is not None and not (isinstance(devices, list) and all(d in DEVICES for d in devices)):
        raise ValueError("Pick from the listed devices.")
    if house not in (None, "off", "demo"):
        raise ValueError("The house is either off or demo.")
    if devices is None and house is None:
        raise ValueError("Send devices, house, or skip.")
    if house is not None and _locked(app):
        if not skip:
            raise ValueError(_locked(app))
        house = None
    if devices is not None:
        app.db.set_setting(DEVICES_KEY, json.dumps(devices))
    if house is not None:
        app.db.set_setting(CHOICE_KEY, "simulator" if house == "demo" else "off")
        app.db.set_setting(MODE_KEY, "")  # the newer choice replaces an older house switch
    app.db.set_setting(ANSWERED_KEY, "1")
    return read(app)


NOTHING_FOUND = ("Nothing found on this network. Check that your devices are on and on the same network as this PC, "
                 "then look again.")


async def find() -> dict[str, Any]:
    """One request to Home Assistant's standard address and one question for Cast speakers. No token, no port scan."""
    ha, speakers = await asyncio.gather(_home_assistant(), asyncio.to_thread(discover.cast_speakers))
    lines = [f"Found Home Assistant at {HA_ADDRESS}."] if ha else []
    if speakers:
        lines.append(f"Found Google Cast: {', '.join(speakers)}. Speaking through them isn't in this download yet.")
    return {"found": ha, "address": HA_ADDRESS, "speakers": speakers, "line": " ".join(lines) or NOTHING_FOUND}


async def _home_assistant() -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as session:
            async with session.get(f"{HA_ADDRESS}/manifest.json", allow_redirects=False) as resp:
                found = resp.status == 200 and (await resp.json(content_type=None)).get("name") == "Home Assistant"
    except Exception:  # noqa: BLE001 - nothing there, or something that isn't Home Assistant
        found = False
    return found
