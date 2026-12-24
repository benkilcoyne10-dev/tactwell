"""Ambient Light Telemetry ("Room Pulse"): the room itself shows a quiet status on designated bulbs.

Off until the user turns it on. Three cues, lights only:

* Meeting-approach: a few minutes before a calendar event, the desk bulb brightens and cools once,
  then returns to the exact snapshot taken before the cue.
* Focus / on-air: while a focus block or a calendar meeting is underway, the door bulb holds a calm
  amber. When the session ends, that bulb is restored to the snapshot taken when the cue began.
* Pending-approval whisper: a new confirmation, a drafted reply waiting on the user, or a reminder
  firing gives the accent bulb one brief pulse, then restores the snapshot.

Quiet hours skip automatic cues. A cooldown keeps whispers from repeating. Preview from the HUD is
an explicit tap, so it still runs when the user asks. Snapshots live in the settings table, so a
cancel, a disable, or a shutdown puts every bulb back. Locks, the garage, alarms and covers are
never addressed: only ``set_light`` on a room that actually has a bulb.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from ..hal.base import normalize_key
from .checkins import in_quiet_hours

log = logging.getLogger(__name__)

KEY = "roompulse"
HOLD_KEY = "roompulse.hold"
SEEN_KEY = "roompulse.seen"
SOURCE = "roompulse"
ROLES = ("desk", "accent", "door")
DEFAULT_ROLES = {"desk": "living_room", "accent": "kitchen", "door": "porch"}
LEAD_MIN = 5
COOLDOWN_S = 90
PULSE_S = 1.2
ON_AIR_HOLD_S = 3.0  # HUD preview of on-air: long enough to see, then restore
MEETING_COLOR = "daylight"
ON_AIR_COLOR = "orange"
WHISPER_COLOR = "white"
NEVER_IDS = frozenset({
    "front", "back", "front_door", "back_door", "garage", "lock", "alarm", "cover",
    "door", "gate",
})
SleepFn = Callable[[float], Awaitable[Any]]


def _dump(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def _load(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        data = json.loads(raw)
    except ValueError:
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _parse_when(value: Any, tz: Any) -> datetime | None:
    text = str(value or "")
    if len(text) <= 10:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=tz) if tz is not None else moment
    return moment.astimezone(tz) if tz is not None else moment


class RoomPulse:
    """Glanceable bulb cues. ``on`` is false until the user turns it on."""

    def __init__(self, db: Any, clock: Any, home: Any, bus: Any = None, *,
                 google: Any = None, focus: Any = None, confirmations: Any = None,
                 handled: Any = None, quiet_start: str = "22:00", quiet_end: str = "08:00",
                 sleep: SleepFn | None = None) -> None:
        self.db = db
        self.clock = clock
        self.home = home
        self.bus = bus
        self.google = google
        self.focus = focus
        self.confirmations = confirmations
        self.handled = handled
        self.quiet_start = quiet_start
        self.quiet_end = quiet_end
        self.sleep = sleep or asyncio.sleep
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[Any] | None = None
        self._unsub: Callable[[], None] | None = None
        self.last: dict[str, Any] = {}
        self._whisper_at: datetime | None = None

    # ------------------------------------------------------------------ config
    def config(self) -> dict[str, Any]:
        stored = _load(self.db.get_setting(KEY, ""), {})
        roles = {role: normalize_key(str(stored.get(role) or DEFAULT_ROLES[role])) for role in ROLES}
        lead = stored.get("lead_min", LEAD_MIN)
        cool = stored.get("cooldown_s", COOLDOWN_S)
        try:
            lead_min = max(1, min(30, int(lead)))
        except (TypeError, ValueError):
            lead_min = LEAD_MIN
        try:
            cooldown_s = max(0, min(3600, int(cool)))
        except (TypeError, ValueError):
            cooldown_s = COOLDOWN_S
        return {"on": stored.get("on") is True, **roles, "lead_min": lead_min, "cooldown_s": cooldown_s}

    @property
    def on(self) -> bool:
        return self.config()["on"]

    def _save(self, cfg: dict[str, Any]) -> None:
        self.db.set_setting(KEY, _dump(cfg))

    def _holds(self) -> dict[str, Any]:
        return _load(self.db.get_setting(HOLD_KEY, ""), {})

    def _save_holds(self, holds: dict[str, Any]) -> None:
        self.db.set_setting(HOLD_KEY, _dump(holds))

    def _seen(self) -> dict[str, Any]:
        data = _load(self.db.get_setting(SEEN_KEY, ""), {})
        data.setdefault("meetings", [])
        data.setdefault("approvals", [])
        data.setdefault("reminders", [])
        return data

    def _save_seen(self, seen: dict[str, Any]) -> None:
        for key in ("meetings", "approvals", "reminders"):
            items = [str(x) for x in seen.get(key) or []]
            seen[key] = items[-80:]
        self.db.set_setting(SEEN_KEY, _dump(seen))

    async def choices(self) -> list[dict[str, str]]:
        try:
            state = await self.home.get_state()
        except Exception:  # noqa: BLE001 - a house that can't be read still shows the saved roles
            return []
        out = []
        for room, info in (state.get("rooms") or {}).items():
            if not isinstance(info, dict) or "light" not in info or info.get("no_light"):
                continue
            if not self._room_ok(str(room), state):
                continue
            out.append({"id": str(room), "name": str(info.get("name") or room)})
        return sorted(out, key=lambda c: c["name"].lower())

    def _never(self, state: dict[str, Any] | None = None) -> set[str]:
        never = set(NEVER_IDS)
        mapping = getattr(self.home, "map", None) or {}
        for door in dict(mapping.get("locks") or {}):
            never.add(normalize_key(str(door)))
        if mapping.get("garage"):
            never.add("garage")
        if mapping.get("alarm"):
            never.add("alarm")
        if state:
            for door in (state.get("locks") or {}):
                never.add(normalize_key(str(door)))
        return never

    def _room_ok(self, room: str, state: dict[str, Any] | None = None) -> bool:
        key = normalize_key(room)
        if not key or key in self._never(state):
            return False
        if state is None:
            return True
        info = (state.get("rooms") or {}).get(key)
        return isinstance(info, dict) and "light" in info and not info.get("no_light")

    async def save(self, data: dict[str, Any]) -> dict[str, Any]:
        cfg = self.config()
        if "on" in data:
            if not isinstance(data["on"], bool):
                raise ValueError("on must be true or false")
            cfg["on"] = data["on"]
        for role in ROLES:
            if role in data and data[role] is not None:
                cfg[role] = normalize_key(str(data[role]))
        if "lead_min" in data:
            cfg["lead_min"] = int(data["lead_min"])
        if "cooldown_s" in data:
            cfg["cooldown_s"] = int(data["cooldown_s"])
        rooms = [cfg[role] for role in ROLES]
        if len(set(rooms)) != len(rooms):
            raise ValueError("desk, accent and door need three different bulbs")
        state = await self._state()
        for role in ROLES:
            if not self._room_ok(cfg[role], state):
                raise ValueError(f"{cfg[role]!r} isn't a light Room Pulse may use")
        self._save({k: cfg[k] for k in ("on", *ROLES, "lead_min", "cooldown_s")})
        if not cfg["on"]:
            await self.restore_all(reason="disabled")
        return await self.status()

    # ------------------------------------------------------------------ lights (never locks)
    async def _state(self) -> dict[str, Any]:
        return await self.home.get_state()

    async def snapshot(self, room: str) -> dict[str, Any]:
        state = await self._state()
        key = normalize_key(room)
        if not self._room_ok(key, state):
            raise PermissionError(f"{room!r} isn't a light Room Pulse may use")
        light = dict(((state.get("rooms") or {}).get(key) or {}).get("light") or {})
        return {
            "room": key,
            "on": bool(light.get("on")),
            "brightness": int(light.get("brightness") if light.get("brightness") is not None else 80),
            "color": str(light.get("color") or "warm"),
        }

    async def _apply(self, room: str, *, on: bool, brightness: int, color: str) -> None:
        state = await self._state()
        key = normalize_key(room)
        if not self._room_ok(key, state):
            raise PermissionError(f"{room!r} isn't a light Room Pulse may use")
        await self.home.set_light(key, on=on, brightness=int(brightness), color=color, source=SOURCE)

    async def restore(self, snap: dict[str, Any]) -> dict[str, Any]:
        room = str(snap.get("room") or "")
        await self._apply(room, on=bool(snap.get("on")),
                          brightness=int(snap.get("brightness") if snap.get("brightness") is not None else 80),
                          color=str(snap.get("color") or "warm"))
        holds = self._holds()
        holds.pop(normalize_key(room), None)
        self._save_holds(holds)
        return snap

    async def restore_all(self, reason: str = "restore") -> list[dict[str, Any]]:
        restored = []
        for snap in list(self._holds().values()):
            if not isinstance(snap, dict) or not snap.get("room"):
                continue
            try:
                restored.append(await self.restore(snap))
            except Exception:
                log.warning("room pulse restore failed for %s (%s)", snap.get("room"), reason, exc_info=True)
        if restored:
            self.last = {"cue": "restore", "reason": reason, "rooms": [s["room"] for s in restored],
                         "at": self.clock.now().isoformat(timespec="seconds")}
            await self._announce()
        return restored

    def _hold(self, snap: dict[str, Any], cue: str) -> None:
        holds = self._holds()
        holds[snap["room"]] = {**snap, "cue": cue}
        self._save_holds(holds)

    async def pulse(self, role: str, *, on: bool, brightness: int, color: str,
                    hold_s: float, cue: str) -> dict[str, Any]:
        cfg = self.config()
        room = cfg[role]
        async with self._lock:
            snap = await self.snapshot(room)
            self._hold(snap, cue)
            try:
                await self._apply(room, on=on, brightness=brightness, color=color)
                await self.sleep(hold_s)
            finally:
                await self.restore(snap)
        self.last = {"cue": cue, "role": role, "room": room, "snapshot": snap,
                     "at": self.clock.now().isoformat(timespec="seconds")}
        await self._announce()
        return {"ok": True, "cue": cue, "role": role, "room": room, "restored": snap}

    async def _announce(self) -> None:
        if self.bus is not None:
            await self.bus.publish("roompulse.changed", dict(self.last))

    # ------------------------------------------------------------------ cues
    def quiet(self) -> bool:
        return in_quiet_hours(self.clock.now(), self.quiet_start, self.quiet_end)

    def _cooling(self) -> bool:
        if self._whisper_at is None:
            return False
        gap = (self.clock.now() - self._whisper_at).total_seconds()
        return gap < self.config()["cooldown_s"]

    async def cue_meeting(self) -> dict[str, Any]:
        snap = await self.snapshot(self.config()["desk"])
        level = min(100, max(snap["brightness"] + 20, 70 if snap["on"] else 55))
        return await self.pulse("desk", on=True, brightness=level, color=MEETING_COLOR,
                                hold_s=PULSE_S, cue="meeting")

    async def cue_whisper(self) -> dict[str, Any]:
        snap = await self.snapshot(self.config()["accent"])
        level = min(100, (snap["brightness"] + 15) if snap["on"] else 35)
        result = await self.pulse("accent", on=True, brightness=level, color=WHISPER_COLOR,
                                  hold_s=PULSE_S, cue="whisper")
        self._whisper_at = self.clock.now()
        return result

    async def cue_on_air(self, *, preview: bool = False) -> dict[str, Any]:
        cfg = self.config()
        room = cfg["door"]
        async with self._lock:
            holds = self._holds()
            held = holds.get(room)
            if not (isinstance(held, dict) and held.get("cue") == "on_air"):
                snap = await self.snapshot(room)
                self._hold(snap, "on_air")
            else:
                snap = {k: held[k] for k in ("room", "on", "brightness", "color")}
            await self._apply(room, on=True, brightness=40, color=ON_AIR_COLOR)
            if preview:
                try:
                    await self.sleep(ON_AIR_HOLD_S)
                finally:
                    await self.restore(snap)
        self.last = {"cue": "on_air", "role": "door", "room": room, "snapshot": snap, "preview": preview,
                     "at": self.clock.now().isoformat(timespec="seconds")}
        await self._announce()
        return {"ok": True, "cue": "on_air", "role": "door", "room": room, "restored": snap if preview else None}

    async def end_on_air(self) -> dict[str, Any] | None:
        room = self.config()["door"]
        held = self._holds().get(room)
        if not (isinstance(held, dict) and held.get("cue") == "on_air"):
            return None
        async with self._lock:
            snap = await self.restore(held)
        self.last = {"cue": "on_air_end", "role": "door", "room": room, "snapshot": snap,
                     "at": self.clock.now().isoformat(timespec="seconds")}
        await self._announce()
        return snap

    async def preview(self, cue: str) -> dict[str, Any]:
        if not self.on:
            raise ValueError("Turn Room Pulse on first.")
        kind = str(cue or "").strip().lower().replace("-", "_")
        if kind in ("meeting", "meeting_approach"):
            return await self.cue_meeting()
        if kind in ("whisper", "approval", "pending"):
            return await self.cue_whisper()
        if kind in ("on_air", "focus", "door"):
            return await self.cue_on_air(preview=True)
        if kind in ("restore", "cancel"):
            restored = await self.restore_all(reason="preview")
            return {"ok": True, "cue": "restore", "restored": restored}
        raise ValueError("cue must be meeting, on_air, whisper or restore")

    # ------------------------------------------------------------------ watch
    async def _events(self) -> list[dict[str, Any]]:
        if self.google is None:
            return []
        now = self.clock.now()
        try:
            return list(await self.google.events(now - timedelta(hours=12), now + timedelta(hours=2)))
        except Exception:
            log.debug("room pulse calendar read failed", exc_info=True)
            return []

    def _event_bounds(self, event: dict[str, Any]) -> tuple[datetime, datetime] | None:
        if event.get("all_day"):
            return None
        tz = self.clock.now().tzinfo
        start = _parse_when(event.get("start"), tz)
        end = _parse_when(event.get("end"), tz)
        if start is None or end is None:
            return None
        return start, end

    def _focusing(self) -> bool:
        try:
            return bool(self.focus is not None and self.focus.active())
        except Exception:  # noqa: BLE001
            return False

    def _pending_ids(self) -> list[str]:
        ids: list[str] = []
        if self.confirmations is not None:
            try:
                ids.extend(f"gate:{a.id}" for a in self.confirmations.list_pending())
            except Exception:
                log.debug("room pulse confirmations read failed", exc_info=True)
        if self.handled is not None:
            try:
                ids.extend(f"handled:{row['id']}" for row in self.handled.open() if row.get("kind") == "reply")
            except Exception:
                log.debug("room pulse handled read failed", exc_info=True)
        return ids

    async def _in_session(self, events: list[dict[str, Any]]) -> bool:
        if self._focusing():
            return True
        now = self.clock.now()
        for event in events:
            bounds = self._event_bounds(event)
            if bounds and bounds[0] <= now < bounds[1]:
                return True
        return False

    async def tick(self) -> list[dict[str, Any]]:
        """One look. Does nothing while the feature is off, except putting leftover holds back."""
        done: list[dict[str, Any]] = []
        if not self.on:
            if self._holds():
                done.append({"cue": "restore", "restored": await self.restore_all(reason="off")})
            return done
        if self.quiet():
            if self._holds():
                done.append({"cue": "restore", "restored": await self.restore_all(reason="quiet")})
            return done

        events = await self._events()
        now = self.clock.now()
        lead = timedelta(minutes=self.config()["lead_min"])
        seen = self._seen()
        meetings = set(seen.get("meetings") or [])

        in_session = await self._in_session(events)
        door = self.config()["door"]
        holding_air = isinstance(self._holds().get(door), dict) and self._holds()[door].get("cue") == "on_air"
        if in_session and not holding_air:
            done.append(await self.cue_on_air())
        elif not in_session and holding_air:
            snap = await self.end_on_air()
            if snap:
                done.append({"cue": "on_air_end", "restored": snap})

        for event in events:
            bounds = self._event_bounds(event)
            if not bounds:
                continue
            start, _end = bounds
            eid = str(event.get("id") or f"{event.get('title')}:{start.isoformat()}")
            if eid in meetings:
                continue
            if now < start <= now + lead:
                meetings.add(eid)
                seen["meetings"] = sorted(meetings)
                self._save_seen(seen)
                done.append(await self.cue_meeting())

        pending = self._pending_ids()
        known = set(seen.get("approvals") or [])
        fresh = [i for i in pending if i not in known]
        seen["approvals"] = pending
        self._save_seen(seen)
        if fresh and not self._cooling():
            done.append(await self.cue_whisper())
        return done

    async def on_reminder(self, event: Any) -> None:
        if not self.on or self.quiet():
            return
        data = getattr(event, "data", event) or {}
        if str(data.get("kind") or "") not in ("reminder", "alarm"):
            return
        rid = f"reminder:{data.get('id')}"
        seen = self._seen()
        if rid in (seen.get("reminders") or []):
            return
        if self._cooling():
            return
        seen.setdefault("reminders", []).append(rid)
        self._save_seen(seen)
        try:
            await self.cue_whisper()
        except Exception:
            log.warning("room pulse reminder whisper failed", exc_info=True)

    async def status(self) -> dict[str, Any]:
        cfg = self.config()
        holds = self._holds()
        return {
            **cfg,
            "quiet": self.quiet(),
            "holds": holds,
            "last": self.last,
            "choices": await self.choices(),
            "roles": {role: cfg[role] for role in ROLES},
            "why_off": "" if cfg["on"] else "Off until you turn it on. Lights stay as they are.",
        }

    # ------------------------------------------------------------------ lifecycle
    def attach(self) -> None:
        if self.bus is not None and self._unsub is None:
            self._unsub = self.bus.subscribe("reminder.fired", self.on_reminder)

    def start(self, interval: float = 15.0) -> None:
        async def loop() -> None:
            try:
                await self.restore_all(reason="start")
            except Exception:
                log.debug("room pulse start restore failed", exc_info=True)
            while True:
                try:
                    await self.tick()
                except Exception:
                    log.exception("room pulse look failed")
                await asyncio.sleep(interval)

        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="room-pulse")

    async def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        try:
            await self.restore_all(reason="shutdown")
        except Exception:
            log.warning("room pulse shutdown restore failed", exc_info=True)
