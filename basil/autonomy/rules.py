"""Deterministic anomaly rules over sensor, device, clock and camera events.

Rules are cheap and run on every event; Claude only gets involved once a rule fires.
Each anomaly carries a suggested *safe* step (close, lock, light on). Nothing here ever
unlocks or opens anything.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..clock import Clock
from ..events import Event, EventBus

log = logging.getLogger(__name__)

SAFE_ACTIONS = {("set_garage", "open", False), ("set_lock", "locked", True), ("set_light", "on", True)}
NIGHT_LABELS = {"person", "car", "dog", "cat", "bear", "deer"}


def spoken_time(moment: Any) -> str:
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


GARAGE_ROOMS = ("garage", "gym")
# alerts about something that stays true until fixed; never the auto-close, which acts
MUTABLE = ("garage_open_", "unlocked_night:")
MUTE_MAX_S = 12 * 3600  # in case no event showed it clearing: the next night speaks up again


def garage_activity(state: dict[str, Any], now_ts: float) -> float | None:
    """When someone last moved in the garage (gym) as a timestamp: ``now_ts`` while motion is on, else its
    last_motion (epoch seconds or an ISO time). None without a garage motion sensor."""
    latest: float | None = None
    for key in GARAGE_ROOMS:
        room = (state.get("rooms") or {}).get(key) or {}
        if room.get("motion"):
            return now_ts
        seen = _ts(room.get("last_motion"))
        if seen is not None:
            latest = max(latest or 0, seen)
    return latest


def _ts(value: Any) -> float | None:
    from datetime import datetime

    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def is_safe_action(action: dict[str, Any] | None) -> bool:
    if not action:
        return False
    tool, args = action.get("tool"), action.get("args", {})
    return any(tool == t and args.get(k) is v for t, k, v in SAFE_ACTIONS)


class AnomalyRules:
    def __init__(self, bus: EventBus, clock: Clock, home: Any, cooldown_s: float = 900,
                 garage_open_minutes: float = 10, garage_night_minutes: float = 10,
                 garage_auto_close_minutes: float = 60, time_fn: Any = time.time) -> None:
        self.bus = bus
        self.clock = clock
        self.home = home
        self.cooldown_s = cooldown_s
        self.garage_open_minutes = garage_open_minutes
        self.garage_night_minutes = garage_night_minutes
        self.garage_auto_close_minutes = garage_auto_close_minutes  # 0 turns auto-close off
        self._time = time_fn
        self._last: dict[str, float] = {}
        self._muted: dict[str, float] = {}  # answered or fully escalated, and still the same problem
        self._unsubs: list[Any] = []

    def _night(self, state: dict[str, Any]) -> bool:
        return state.get("mode") == "night" or self.clock.is_night()

    def reset(self) -> None:
        self._last.clear()
        self._muted.clear()

    def mute(self, key: str) -> None:
        """The user answered this alert, or its follow-ups ran out: don't raise it again until it has cleared."""
        if key.startswith(MUTABLE):
            self._muted[key] = self._time()

    def _unmute_cleared(self, state: dict[str, Any], night: bool) -> None:
        if state.get("connected") is False:  # a house that can't be read clears nothing
            return
        for key in list(self._muted):
            if key.startswith("unlocked_night:"):
                door = (state.get("locks") or {}).get(key.split(":", 1)[1]) or {}
                cleared = not night or door.get("locked") is True
            else:
                cleared = (state.get("garage") or {}).get("open") is False
            if cleared:
                del self._muted[key]

    async def _fire(self, key: str, kind: str, severity: str, text: str,
                    action: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        now = self._time()
        if now - self._muted.get(key, -1e18) < MUTE_MAX_S:
            return None
        if now - self._last.get(key, -1e18) < self.cooldown_s:
            return None
        self._last[key] = now
        anomaly = {"key": key, "kind": kind, "severity": severity, "text": text, "action": action,
                   "time": self.clock.now().strftime("%H:%M"), **(extra or {})}
        await self.bus.publish("anomaly.detected", anomaly)
        return anomaly

    async def check_state(self) -> list[dict[str, Any]]:
        state = await self.home.get_state()
        fired = []
        garage = state.get("garage", {})
        night = self._night(state)
        self._unmute_cleared(state, night)
        if garage.get("open"):
            opened = _ts(garage.get("changed_at")) or self.clock.now().timestamp()
            idle_from = max(opened, garage_activity(state, self.clock.now().timestamp()) or 0)  # someone training in there resets the clock
            minutes = (self.clock.now().timestamp() - idle_from) / 60
            if self.garage_auto_close_minutes and minutes >= self.garage_auto_close_minutes:
                span = "an hour" if round(minutes) == 60 else f"{int(minutes)} minutes"
                fired.append(await self._fire("garage_auto_close", "garage_open", "warning",
                                              f"The garage has been open {span} with no one moving in it.",
                                              {"tool": "set_garage", "args": {"open": False}}, {"auto": True}))
            elif night and minutes >= self.garage_night_minutes:
                fired.append(await self._fire("garage_open_night", "garage_open", "alert",
                                              f"The garage has been open {int(minutes)} minutes and it's "
                                              f"{spoken_time(self.clock.now())}.",
                                              {"tool": "set_garage", "args": {"open": False}}))
            elif not night and minutes >= self.garage_open_minutes:
                fired.append(await self._fire("garage_open_long", "garage_open", "warning",
                                              f"The garage has been open for {int(minutes)} minutes.",
                                              {"tool": "set_garage", "args": {"open": False}}))
        if night:
            for door, info in state.get("locks", {}).items():
                if info.get("locked") is False:  # a lock that can't be read is not "unlocked"
                    fired.append(await self._fire(f"unlocked_night:{door}", "door_unlocked", "alert",
                                                  f"The {door} door is unlocked at night.",
                                                  {"tool": "set_lock", "args": {"door": door, "locked": True}}))
        return [f for f in fired if f]

    async def on_motion(self, event: Event) -> dict[str, Any] | None:
        if not event.data.get("active"):
            return None
        state = await self.home.get_state()
        room = event.data.get("room", "")
        if state.get("mode") == "away":
            return await self._fire(f"motion_away:{room}", "motion_while_away", "alert",
                                    f"Motion in the {room.replace('_', ' ')} while the house is set to away.",
                                    {"tool": "set_light", "args": {"room": room, "on": True}}, {"room": room})
        return None

    async def on_vision(self, event: Event) -> dict[str, Any] | None:
        analysis = event.data.get("analysis") or {}
        camera = event.data.get("camera", "camera")
        if not analysis.get("should_alert"):
            return None
        events = analysis.get("events") or ["other"]
        return await self._fire(f"vision:{camera}:{','.join(sorted(events))}", "vision", analysis.get("severity", "info"),
                                f"{camera.replace('_', ' ').capitalize()} camera: {analysis.get('summary', 'something changed')}",
                                None, {"camera": camera, "events": events})

    async def on_detection(self, event: Event) -> dict[str, Any] | None:
        data = event.data
        if data.get("phase") not in (None, "new") or data.get("stationary"):
            return None
        state = await self.home.get_state()
        if data.get("label") in NIGHT_LABELS and (self._night(state) or state.get("mode") == "away"):
            return await self._fire(f"frigate:{data.get('camera')}:{data.get('label')}", "detection", "alert",
                                    f"{data.get('label', 'Something').capitalize()} seen on the "
                                    f"{str(data.get('camera', 'camera')).replace('_', ' ')} camera.",
                                    None, {"camera": data.get("camera")})
        return None

    async def _on_state_event(self, event: Event) -> None:
        if event.topic == "device.changed" and event.data.get("kind") == "reset":
            self.reset()
            return
        await self.check_state()

    def start(self, every_s: float | None = None) -> None:
        """``every_s`` also re-checks on a timer: a quiet house sends no events, and these rules are about time."""
        if every_s:
            async def loop() -> None:
                failing = False
                while True:
                    await asyncio.sleep(every_s)
                    try:
                        await self.check_state()
                        failing = False
                    except Exception:  # noqa: BLE001 - the next minute tries again
                        if not failing:
                            log.warning("re-checking the house rules failed", exc_info=True)
                        failing = True

            task = asyncio.get_running_loop().create_task(loop(), name="house-rules")
            self._unsubs.append(task.cancel)
        self._unsubs += [
            self.bus.subscribe("clock.tick", self._on_state_event),
            self.bus.subscribe("device.changed", self._on_state_event),
            self.bus.subscribe("sensor.motion", self.on_motion),
            self.bus.subscribe("vision.analysis", self.on_vision),
            self.bus.subscribe("vision.detection", self.on_detection),
        ]

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
