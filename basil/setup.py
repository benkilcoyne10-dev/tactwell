"""Going-live checklist: what's left between the simulator and the real house.

``checklist`` looks at settings and, when Home Assistant is configured, asks it which devices
it has. ``draft_entity_map`` guesses ``config/ha_entities.json`` from those devices and the
home layout, so wiring the real house is a review instead of typing entity ids. The draft is
written next to the real map and never replaces it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import aiohttp

from . import census, zwavestick
from .hal.homeassistant import ha_connector

# Basil room key -> words that identify it in a Home Assistant friendly name or entity id
ROOM_WORDS: dict[str, tuple[str, ...]] = {
    "living_room": ("living", "lounge", "family"),
    "kitchen": ("kitchen",),
    "bedroom": ("primary", "master", "bedroom"),
    "porch": ("porch", "front step", "front_step", "entry", "front light", "outdoor front"),
    "gym": ("gym", "garage"),
}


def _step(id_: str, title: str, status: str, detail: str, how: str = "") -> dict[str, str]:
    return {"id": id_, "title": title, "status": status, "detail": detail, "how": how}


async def ha_states(url: str, token: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout),
                                     connector=ha_connector(url)) as session:
        async with session.get(f"{url.rstrip('/')}/api/states",
                               headers={"Authorization": f"Bearer {token}"}) as resp:
            if resp.status == 401:
                raise PermissionError("Home Assistant rejected the token (401)")
            resp.raise_for_status()
            return await resp.json()


async def ha_entries(url: str, token: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    """Home Assistant's integrations (config entries); read only, needs an admin user's token."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout),
                                     connector=ha_connector(url)) as session:
        async with session.get(f"{url.rstrip('/')}/api/config/config_entries/entry",
                               headers={"Authorization": f"Bearer {token}"}) as resp:
            if resp.status in (401, 403):
                raise PermissionError(f"Home Assistant refused the integrations list ({resp.status})")
            resp.raise_for_status()
            return await resp.json()


AREAS_TEMPLATE = ("{% set ns = namespace(rows=[]) %}{% for a in areas() %}"
                  "{% set ns.rows = ns.rows + [[area_name(a), area_entities(a) | list]] %}{% endfor %}"
                  "{{ ns.rows | to_json }}")


async def ha_areas(url: str, token: str, timeout: float = 4.0) -> list[list[Any]]:
    """``[[area name, [entity ids]]]``. A template render: it reads only, and needs an admin user's token."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout),
                                     connector=ha_connector(url)) as session:
        async with session.post(f"{url.rstrip('/')}/api/template", json={"template": AREAS_TEMPLATE},
                                headers={"Authorization": f"Bearer {token}"}) as resp:
            resp.raise_for_status()
            return json.loads(await resp.text())


# The user's day one on the Green, in order ( ZHA first, Schlage on S2 close to the
# stick, the meross opener through HomeKit Device without the meross app or an iPhone).
DAY_ONE: list[tuple[str, str, tuple[str, ...], str]] = [
    ("zigbee", "Zigbee stick (ZHA)", ("zha",),
     "Settings, Devices & services: the ZBDongle-E is usually discovered; add it as ZHA. Pick one Zigbee stack "
     "and stay with it (switching to Zigbee2MQTT later means re-pairing everything)."),
    ("zwave", "Z-Wave stick (Z-Wave JS)", ("zwave_js",),
     "Add Z-Wave JS for the SONOFF PZG23. For the Schlage: factory-reset it, then include it within a couple of feet "
     "of the stick and choose S2 (S0 if S2 isn't offered). Basil checks it joined securely."),
    ("wiz", "WiZ bulbs", ("wiz",),
     "WiZ bulbs on the same Wi-Fi show up as discovered; add each, then name them by room so Basil's map "
     "draft finds them."),
    ("garage", "Garage opener (HomeKit Device)", ("homekit_controller",),
     "Don't set up the meross opener in the meross app. It appears as a HomeKit Device discovery; pair it "
     "with the 8-digit code on the device or box (type it if the QR won't scan)."),
    ("companion", "Companion app on your phone", ("mobile_app",),
     "Install Home Assistant on the Android phone and sign in to the Green; that gives Basil presence and "
     "lets HA notify the phone."),
    ("mcp", "MCP server for Basil", ("mcp_server",),
     "Add the Model Context Protocol Server integration, then set HA_MCP=true in .env yourself so Basil uses "
     "HA's own tools (unlocks and opens still wait for your yes)."),
]


def day_one_steps(entries: list[dict[str, Any]] | None, error: str = "",
                  states: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    """The day-one playbook, each step checked against Home Assistant's real integrations. With ``states`` the
    Zigbee clash check looks for Zigbee2MQTT's own bridge, not just any MQTT entry."""
    if entries is None:
        why = f"can't read Home Assistant's integrations ({error})" if error else "after Home Assistant is reachable"
        return [_step(f"day1_{k}", t, "todo", why, how) for k, t, _, how in DAY_ONE]
    loaded: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        loaded.setdefault(str(e.get("domain", "")), []).append(e)
    steps = []
    for key, title, domains, how in DAY_ONE:
        found = [e for d in domains for e in loaded.get(d, [])]
        bad = [e for e in found if e.get("state") not in (None, "loaded")]
        if not found:
            steps.append(_step(f"day1_{key}", title, "todo", "not added yet", how))
        elif bad:
            steps.append(_step(f"day1_{key}", title, "warn", f"added but {bad[0].get('state')}",
                               "Open it in Settings, Devices & services and check the error there."))
        else:
            names = ", ".join(str(e.get("title") or e.get("domain")) for e in found[:3])
            steps.append(_step(f"day1_{key}", title, "done", names))
    if states is not None:
        from .zigbee import zigbee_stack

        stack = zigbee_stack(entries, states)
        if stack["owner"] == "both":
            steps[0] = _step("day1_zigbee", "Zigbee stick (ZHA)", "warn", stack["detail"], stack["error"])
    elif loaded.get("zha") and loaded.get("mqtt"):
        steps[0] = _step("day1_zigbee", "Zigbee stick (ZHA)", "warn", "ZHA and MQTT are both set up",
                         "If Zigbee2MQTT is also using the dongle, remove one: one stick can't serve both stacks.")
    return steps


def next_step(result: dict[str, Any]) -> dict[str, Any]:
    """The first step that isn't done, from ``checklist``'s result, for "what's next on the Green?"."""
    steps = result.get("steps") or []
    done = sum(1 for s in steps if s["status"] == "done")
    for s in steps:
        if s["status"] != "done":
            return {"next": s, "done": done, "total": len(steps),
                    "text": f"Next ({done} of {len(steps)} done): {s['title']}: {s['detail']}. {s['how']}".strip()}
    return {"next": None, "done": done, "total": len(steps), "text": "Every going-live step is done."}


def register_setup_tools(registry: Any, app: Any) -> None:
    from .skills.registry import Tool, obj_schema

    async def green_next(a: dict[str, Any], c: Any) -> Any:
        return next_step(await checklist(app))

    registry.register(Tool(
        "green_setup_next",
        "Home Assistant Green day-one playbook: checks Home Assistant live and returns the next step that isn't "
        "done yet (with how to do it) and how many are done. Use for 'what's next on the Green' or 'did that work'.",
        obj_schema({}, []), green_next, category="house"))

    async def house_census(a: dict[str, Any], c: Any) -> Any:
        try:
            found = await census.live(app.settings)
        except Exception as exc:  # noqa: BLE001
            return {"text": f"Home Assistant isn't answering ({type(exc).__name__}), so there's no list right now."}
        if found is None:
            return {"text": "Home Assistant isn't connected yet, so there's nothing to list."}
        return {"text": census.summary(found), **found}

    registry.register(Tool(
        "house_census",
        "What Home Assistant has, read live and read-only: devices by room, ones with no clear name, unavailable or "
        "low on battery, and not yet in Basil's device map. Use for 'what did Home Assistant find', 'which devices "
        "are offline' or 'any low batteries in the house'.",
        obj_schema({}, []), house_census, category="house"))


def _label(state: dict[str, Any]) -> str:
    name = str((state.get("attributes") or {}).get("friendly_name") or "")
    return f"{name} {state.get('entity_id', '')}".lower().replace("_", " ")


def _room_for(state: dict[str, Any]) -> str | None:
    text = _label(state)
    for room, words in ROOM_WORDS.items():
        if any(re.search(rf"\b{re.escape(w.replace('_', ' '))}", text) for w in words):
            return room
    return None


def draft_entity_map(states: list[dict[str, Any]]) -> dict[str, Any]:
    """Best-guess entity map from Home Assistant's states. Unmatched entities are listed for review."""
    from .hal.homeassistant import is_plug

    rooms: dict[str, dict[str, Any]] = {}
    locks: dict[str, str] = {}
    draft: dict[str, Any] = {"rooms": rooms, "locks": locks}
    unmatched: list[str] = []
    cameras: dict[str, str] = {}
    switches: dict[str, str] = {}
    for s in states:
        eid = str(s.get("entity_id", ""))
        domain = eid.split(".", 1)[0]
        attrs = s.get("attributes") or {}
        text = _label(s)
        if domain == "light":
            room = _room_for(s)
            if room:
                rooms.setdefault(room, {}).setdefault("light", []).append(eid)
            else:
                unmatched.append(eid)
        elif domain == "binary_sensor" and eid.endswith("_person"):  # a camera that spots people (Reolink)
            cameras[eid.split(".", 1)[1].removesuffix("_person")] = eid
        elif domain == "binary_sensor" and attrs.get("device_class") in ("motion", "occupancy", "presence"):
            room = _room_for(s)
            if room and "motion" not in rooms.get(room, {}):
                rooms.setdefault(room, {})["motion"] = eid
            else:
                unmatched.append(eid)
        elif domain == "switch" and (attrs.get("device_class") == "outlet" or re.search(r"plug|outlet", text)):
            name = re.sub(r"_(plug|outlet|switch)$", "", eid.split(".", 1)[1])
            if is_plug(text, eid) and name not in switches:
                switches[name] = eid
            else:
                unmatched.append(eid)
        elif domain == "lock":
            door = "front" if "front" in text else "back" if "back" in text else None
            if door and door not in locks:
                locks[door] = eid
            else:
                unmatched.append(eid)
        elif domain == "cover" and (attrs.get("device_class") == "garage" or "garage" in text):
            if "garage" not in draft:
                draft["garage"] = eid
            else:
                unmatched.append(eid)
        elif domain == "climate":
            draft.setdefault("thermostat", eid)
        elif domain == "input_select" and "mode" in text:
            draft.setdefault("house_mode", eid)
    for entry in rooms.values():
        if len(entry.get("light", [])) == 1:
            entry["light"] = entry["light"][0]
    if cameras:
        draft["cameras"] = cameras
    if switches:
        draft["switches"] = switches
    draft["_unmatched"] = sorted(unmatched)
    draft["_about"] = ("Draft made by Basil from Home Assistant's devices. Check each mapping, fix any that are "
                       "wrong, delete this _about and _unmatched, then save as config/ha_entities.json.")
    return draft


async def checklist(app: Any) -> dict[str, Any]:
    s = app.settings
    steps: list[dict[str, str]] = []
    states: list[dict[str, Any]] | None = None
    ha_error = ""

    if s.ha_url and s.ha_token:
        try:
            states = await ha_states(s.ha_url, s.ha_token)
        except Exception as exc:  # noqa: BLE001
            ha_error = f"{type(exc).__name__}: {exc}"
    steps.append(_step("ha_url", "Home Assistant is set up", "done" if states is not None else "todo",
                       s.ha_url + ("" if states is not None else " (not confirmed yet)") if s.ha_url else "not set",
                       "Plug the Home Assistant Green into the router, open http://homeassistant.local:8123 and "
                       "finish its onboarding. If it lives at a different address, set HA_URL in .env."))
    steps.append(_step("ha_token", "Home Assistant access token", "done" if s.ha_token else "todo",
                       "set" if s.ha_token else "not set",
                       "In Home Assistant: your profile, Security, Long-lived access tokens, Create token. "
                       "Paste it after HA_TOKEN= in .env yourself (a dedicated local-only user is best)."))
    reach = ("done", f"connected, {len(states)} entities") if states is not None else (
        ("warn", f"can't reach it ({ha_error})") if ha_error else ("todo", "waiting on the address and token"))
    steps.append(_step("ha_reach", "Basil can talk to Home Assistant", reach[0], reach[1],
                       "Check the Green is on the same network and the token is right."))

    if states is not None:
        domains: dict[str, int] = {}
        for st in states:
            d = str(st.get("entity_id", "")).split(".", 1)[0]
            domains[d] = domains.get(d, 0) + 1
        have = {k: domains.get(k, 0) for k in ("light", "lock", "climate", "cover", "binary_sensor", "camera")}
        missing = [k for k in ("light", "lock", "climate", "cover") if not have[k]]
        steps.append(_step("devices", "Devices added to Home Assistant", "warn" if missing else "done",
                           ", ".join(f"{v} {k}" for k, v in have.items()),
                           "Add the Zigbee dongle (ZHA), the Z-Wave dongle (Z-Wave JS) and the WiZ, meross "
                           "(HomeKit Device) and Reolink integrations in Settings, Devices & services. "
                           + (f"Still missing: {', '.join(missing)}." if missing else "")))
        try:
            entries: list[dict[str, Any]] | None = await ha_entries(s.ha_url, s.ha_token)
            entries_error = ""
        except Exception as exc:  # noqa: BLE001
            entries, entries_error = None, f"{type(exc).__name__}: {exc}"
        steps.extend(day_one_steps(entries, entries_error, states))
        stick = await zwavestick.firmware(s.ha_url, s.ha_token, entries or [])
        if stick:  # right after the Z-Wave step, so it's read before the lock is paired
            at = next(i for i, st in enumerate(steps) if st["id"] == "day1_zwave") + 1
            steps.insert(at, _step("zwave_firmware", "Z-Wave stick firmware", *stick,
                                   "Update the stick with SONOFF's firmware before pairing the lock."
                                   if stick[0] == "warn" else ""))
    else:
        steps.append(_step("devices", "Devices added to Home Assistant", "todo", "after Home Assistant is reachable",
                           "Zigbee dongle (ZHA) for sensors, Z-Wave dongle (Z-Wave JS) for the locks and "
                           "thermostat, then the WiZ, meross (HomeKit Device) and Reolink integrations."))
        steps.extend(day_one_steps(None))  # the playbook is visible before the Green arrives

    map_path = Path(s.ha_entity_map)
    ha_cams = 0
    if map_path.is_file():
        try:
            entity_map = json.loads(map_path.read_text(encoding="utf-8"))
            mapped = len(entity_map.get("rooms", {})) + len(entity_map.get("locks", {}))
            ha_cams = len(entity_map.get("camera_images", {}))
            steps.append(_step("entity_map", "Basil's device map", "done", f"{map_path} ({mapped} rooms and locks)"))
        except ValueError as exc:
            steps.append(_step("entity_map", "Basil's device map", "warn", f"{map_path} is not valid JSON: {exc}"))
    else:
        steps.append(_step("entity_map", "Basil's device map", "todo", f"{map_path} doesn't exist yet",
                           "Press 'Draft the device map' below once Home Assistant is reachable, review it, "
                           "and save it as config/ha_entities.json."))

    steps.append(_step("pin", "Unlock PIN", "done" if s.pin_hash else "warn",
                       "set" if s.pin_hash else "not set: unlocking needs only a second confirm",
                       "In a terminal in the basil folder: .venv\\Scripts\\python -m basil set-pin --write .env"))
    steps.append(_step("autonomy", "What Basil does on its own with real devices",
                       "done" if s.effective_autonomy != "act" or s.hardware_mode != "live" else "warn",
                       f"The AUTONOMY line in .env is {s.autonomy} (with real hardware: {'suggest' if s.autonomy == 'auto' else s.autonomy})",
                       "'auto' suggests instead of acting once HARDWARE_MODE=live, which is the safe default."))
    cams = len(s.rtsp_cameras) + (1 if s.frigate_url else 0) + ha_cams
    steps.append(_step("cameras", "Cameras", "done" if cams else "todo",
                       f"{len(s.rtsp_cameras)} RTSP streams" + (", Frigate" if s.frigate_url else "")
                       + (f", {ha_cams} from Home Assistant" if ha_cams else ""),
                       "Reolink: add Home Assistant's Reolink integration and list each camera under camera_images "
                       "in config/ha_entities.json. Or set RTSP_CAMERAS=porch=rtsp://user:pass@camera-ip:554/Preview_01_sub in .env "
                       "(Preview_01_main is the full-resolution stream) and pip install opencv-python, or run "
                       "Frigate."))
    live = s.hardware_mode == "live"
    steps.append(_step("live", "Switch Basil to the real house", "done" if live else "todo",
                       f"HARDWARE_MODE={s.hardware_mode}",
                       "When the steps above are done: HARDWARE_MODE=live in .env, then restart Basil."))
    found: list[dict[str, str]] = []
    if states is not None:
        try:
            areas: list[list[Any]] | None = await ha_areas(s.ha_url, s.ha_token)
        except Exception:  # noqa: BLE001  (not an admin token: the census still lists devices)
            areas = None
        found = census.rows(census.census(states, areas, census.read_map(s.ha_entity_map)))
    done = sum(1 for st in steps if st["status"] == "done")
    if getattr(app, "generic", False):
        from .generic import setup_steps

        steps = setup_steps(steps)
        done = sum(1 for st in steps if st["status"] == "done")
    return {"steps": steps, "done": done, "total": len(steps), "ha_reachable": states is not None,
            "census": found}


async def write_draft(app: Any) -> dict[str, Any]:
    s = app.settings
    if not (s.ha_url and s.ha_token):
        raise ValueError("set HA_URL and HA_TOKEN first")
    draft = draft_entity_map(await ha_states(s.ha_url, s.ha_token))
    target = Path(s.ha_entity_map).with_suffix(".draft.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(draft, indent=2), encoding="utf-8")
    return {"path": str(target), "draft": draft}
