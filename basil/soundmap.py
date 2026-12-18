"""The sound map on Systems: every speaker and mic, its room, link, delay and job, built from what surround reports and
which stations are checking in (research/sound-map.md). Nothing here plays, opens or changes a device."""
from __future__ import annotations

from typing import Any

from .surround import ENGINE_KEY, KINDS
from .surround_tablet import KEY as TABLET_KEY

# this PC's own devices: (name, room, link, kind, what, job). A speaker surround reports that isn't here is added.
DESK = {
    "emeet": ("Desk EMEET", "office", "USB to this PC", "usb", "speaker and mic", "Desk talk and calls"),
    "laptop": ("Laptop", "office", "built in", "internal", "speaker and mic", "Surround; backup mic"),
    "monitor": ("LG monitor", "office", "display cable", "display", "speaker", "Surround while the screen is on"),
}
# the Edifier moves around: the room follows the mic the user set it next to (Settings, music_near)
EDIFIER_ROOM = {"pc": "office", "tablet": "downstairs", "both": "between the desk and the tablet",
                "none": "a room with no mic"}


def sound_map(surround: Any, stations: dict[str, Any], music_near: str) -> list[dict[str, Any]]:
    """One row per device. ``connected`` is None when nothing has looked (surround off)."""
    def row(key: str, name: str, room: str, link: str, what: str, job: str, delay_ms: float | None, delay: str,
            connected: bool | None, note: str = "") -> dict[str, Any]:
        return {"key": key, "name": name, "room": room, "link": link, "what": what, "job": job,
                "delay_ms": None if delay_ms is None else round(delay_ms), "delay": delay,
                "connected": connected, "note": note}

    running = bool(surround.running)
    lag = surround.lag()
    live = {o.get("key"): o for o in (surround.state.get("outputs") or [] if running else [])}
    gone = (surround.state.get("gone") or {}) if running else {}
    engine = surround._json(ENGINE_KEY)
    rows = [row("edifier", "Edifier", EDIFIER_ROOM.get(music_near, "not set"), "Bluetooth from this PC", "speaker",
                "Music; surround copies it", lag["ms"], "measured" if lag["measured_at"] else "assumed",
                True if running else None)]
    for key in list(DESK) + sorted((set(live) | set(gone)) - set(DESK) - {"edifier", TABLET_KEY}):
        o = live.get(key) or {}
        name, room, link, kind, what, job = DESK.get(key) or (o.get("name") or key, "office", "this PC", "other",
                                                              "speaker", "Surround")
        hw = float(o.get("hw_ms", KINDS[kind]["hw_ms"]))
        ms = float(o.get("engine_ms", engine.get(key, KINDS[kind]["engine_ms"]))) + hw
        # only Windows' own share is ever calibrated: the speaker's own delay stays a default
        measured = bool(o.get("calibrated")) if o else key in engine
        connected = True if key in live else False if running and (key in gone or key != "emeet") else None
        rows.append(row(key, name, room, link, what, job, ms, "part measured" if measured else "assumed", connected,
                        str(gone.get(key) or "")))
    tablet = surround.tablets.status().get(TABLET_KEY) or {}
    out_ms = (tablet.get("report") or {}).get("out_ms")
    seen = stations.get("stations") or []
    online = any(s.get("online") for s in seen) or bool(tablet.get("connected"))
    rows.append(row(TABLET_KEY, "Tablet's EMEET", "living room", "Bluetooth to the tablet", "speaker and mic",
                    "Station talk; surround copy", None if out_ms is None else float(out_ms),
                    "not measured" if out_ms is None else "reported by the tablet", online))
    return rows
