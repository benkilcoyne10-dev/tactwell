"""House status like JARVIS: "Basil, house" in one breath, anything unusual first.

Read-only and plain code: doors, the garage, inside temperature against the setpoint, lights, motion and the
cameras, from the house provider's own state. Unusual means something the user can't see from where he is: a door
unlocked, the garage open, motion while the house is in away mode, inside more than 4 °F off the setpoint, or a
camera offline. With no house connected it says exactly that and nothing else (never a made-up "all locked").
Nothing here changes the house; unlocking and opening stay behind the confirmation gate in tools/house.py.
"""
from __future__ import annotations

import re
from typing import Any

DRIFT_F = 4.0
# "Basil, house" / "house status" / "how's the house?" / "is the house okay?" (the wake word is already stripped)
ASK = re.compile(r"(?:the )?house(?: status| report| check)?|(?:give me )?(?:a |the )?(?:house status|status of the "
                 r"house)|how(?:'s| is) the house(?: doing| looking)?|is the house (?:ok|okay|all right|alright|"
                 r"secure|locked up)|what's (?:going on|happening) (?:at|in) the house", re.I)


def house_line(state: dict[str, Any], cameras: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if state.get("connected") is False:
        # the provider's note can carry a second sentence meant for the model ("…never guess at them"): The user gets
        # only the first, which says what's true
        note = str(state.get("note") or "").strip()
        first = re.split(r"(?<=[.!?])\s+", note, maxsplit=1)[0] if note else ""
        return {"connected": False, "unusual": [], "line": first or "The house isn't connected yet."}
    unusual: list[str] = []
    locks = state.get("locks") or {}
    open_doors = [d.get("name") or k for k, d in locks.items() if d.get("locked") is False]
    if open_doors:
        unusual.append(f"{' and '.join(open_doors)} unlocked")
    doors = state.get("doors") or {}  # contact sensors: open or closed, no lock
    ajar = [d.get("name") or k for k, d in doors.items() if d.get("open")]
    if ajar:
        unusual.append(f"{' and '.join(ajar)} open")
    garage = state.get("garage") or {}
    if garage.get("open"):
        unusual.append("garage open")
    unread = [d.get("name") or k for k, d in locks.items() if d.get("locked") is None]
    if garage.get("available", True) and "open" in garage and garage["open"] is None:
        unread.append("garage")
    if unread:
        unusual.append(f"can't read {', '.join(unread)}")
    rooms = state.get("rooms") or {}
    moving = [r.get("name") or k for k, r in rooms.items() if r.get("motion")]
    if moving and str(state.get("mode")) == "away":
        unusual.append(f"motion in the {', '.join(moving)} while you're away")
    t = state.get("thermostat") or {}
    cur, target = t.get("current_f"), t.get("target_f")
    if isinstance(cur, (int, float)) and isinstance(target, (int, float)) and abs(cur - target) > DRIFT_F \
            and t.get("mode") not in (None, "off"):
        unusual.append(f"{cur:.0f}° inside against {target:.0f}° set")
    cams = cameras or []
    down = [c.get("name") or c.get("id") for c in cams if c.get("online") is False]
    if down:
        unusual.append(f"{', '.join(map(str, down))} camera offline")

    parts = []
    if locks and all(d.get("locked") is True for d in locks.values()):
        parts.append("doors locked")
    if doors and all(d.get("open") is False for d in doors.values()):
        parts.append("doors closed")
    if garage.get("available", True) and garage.get("open") is False:
        parts.append("garage closed")
    if isinstance(cur, (int, float)):
        parts.append(f"{cur:.0f}° inside")
    lit = [r.get("name") or k for k, r in rooms.items() if (r.get("light") or {}).get("on")]
    if rooms:
        parts.append(f"lights on in {', '.join(lit)}" if lit else "lights off")
    watts = (state.get("power") or {}).get("watts")  # only when the house reports a whole-home reading
    if isinstance(watts, (int, float)) and watts >= 0:
        parts.append(f"drawing {watts / 1000:.1f} kW" if watts >= 1000 else f"drawing {watts:.0f} W")
    if cams and not down:
        parts.append(f"{len(cams)} camera{'s' if len(cams) != 1 else ''} up")
    line = ("Heads up: " + "; ".join(unusual) + ". " if unusual else "All normal. ")
    body = ", ".join(parts)
    line += (body[:1].upper() + body[1:] + ".") if parts else ""  # not .capitalize(): it lowercases kW and names
    return {"connected": True, "unusual": unusual, "line": line.strip(), "mode": state.get("mode")}


async def read_house(hardware: Any) -> dict[str, Any]:
    """The house's own state and cameras, read only (get_state and list_cameras, nothing else)."""
    state = await hardware.home.get_state()
    try:
        cams = await hardware.cameras.list_cameras()
    except Exception:  # noqa: BLE001
        cams = []
    return house_line(state, cams)


def house_instant(hardware: Any) -> Any:
    """An Instant extra: "Basil, house" answered in plain code with no model call. Read-only, so anyone at a
    station may ask; it never changes the house."""
    async def instant(t: str, person: bool) -> tuple[str, str] | None:
        if not ASK.fullmatch(" ".join(str(t or "").split()).strip(" ,.!?")):
            return None
        return (await read_house(hardware))["line"], "house_status"
    return instant


def register_house_status_tools(registry: Any, hardware: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def house_status(a: dict[str, Any], c: Any) -> Any:
        return await read_house(hardware)

    registry.register(Tool(
        "house_status", "\"Basil, house\": doors, garage, inside temperature, lights and cameras in one sentence, "
                        "anything unusual first (unlocked, open, motion while away, temperature drift, camera "
                        "offline). Read-only; says plainly when the house isn't connected.",
        obj_schema({}), house_status, category="info", timeout_s=10))
