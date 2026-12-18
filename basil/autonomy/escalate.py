"""Escalate house alerts nobody has dealt with.

An anomaly (garage open at night, door unlocked, motion while away…) notifies right away as
before. If it's still a problem later, Basil follows up, louder each time:

* +5 min: says it out loud in the house and pushes again
* +15 min: one last urgent push (gets through quiet hours), then stops

It stops as soon as the problem is gone (garage closed, door locked, house no longer Away) or
you acknowledge the alert (dismiss it in the HUD, tap its fix, or say "got it"), or snooze it ("snooze that for
an hour": the rule says it again after that if it's still true).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

log = logging.getLogger(__name__)

LADDER = ((5 * 60, "speak"), (15 * 60, "urgent"))


class Escalator:
    def __init__(self, bus: Any, home: Any, notifier: Any, ladder: tuple[tuple[float, str], ...] = LADDER,
                 tick_s: float = 30.0, time_fn: Any = time.time) -> None:
        self.bus = bus
        self.home = home
        self.notifier = notifier
        self.ladder = ladder
        self.tick_s = tick_s
        self._time = time_fn
        self.open: dict[str, dict[str, Any]] = {}
        self._unsubs: list[Any] = []
        self._task: asyncio.Task[Any] | None = None
        self.simulated = False  # set by the app: a simulated house never gets a "last call" through quiet hours
        self.on_done: Any = None  # set by the app: told the key of an alert that was answered or ran out
        self.snoozes: Any = None  # areas the user quieted for a while (snooze.py, set by the app)

    async def _on_anomaly(self, event: Any) -> None:
        if self.simulated:
            return
        a = dict(event.data or {})
        key = str(a.get("key", ""))
        if not key or key in self.open:
            return
        self.open[key] = {"anomaly": a, "since": self._time(), "step": 0}

    def acknowledge(self, key: str | None = None) -> int:
        """Stop following up on one alert (or all of them when key is None)."""
        keys = list(self.open) if key is None else [key]
        return sum(self._done(k) for k in keys)

    def drop(self, key: str) -> bool:
        """Stop following up on ``key`` without muting it: a snooze, after which the rule may speak again."""
        return self.open.pop(key, None) is not None

    def _done(self, key: str) -> int:
        if self.open.pop(key, None) is None:
            return 0
        if self.on_done is not None:
            self.on_done(key)
        return 1

    async def _resolved(self, a: dict[str, Any]) -> bool:
        state = await self.home.get_state()
        if state.get("connected") is False:  # a house that can't be read settles nothing
            return False
        kind = a.get("kind")
        if kind == "garage_open":
            return state.get("garage", {}).get("open") is False  # unreadable or offline never settles it
        if kind == "door_unlocked":
            door = (a.get("action") or {}).get("args", {}).get("door")
            info = state.get("locks", {}).get(door or "", {})
            return info.get("locked") is True
        if kind in ("motion_while_away", "door_while_away"):
            return state.get("mode") != "away"
        return False  # camera sightings etc.: only an acknowledgement ends them

    async def tick(self) -> list[str]:
        """Follow up on anything still open; returns the keys followed up this time."""
        acted: list[str] = []
        now = self._time()
        for key, item in list(self.open.items()):
            a = item["anomaly"]
            try:
                if await self._resolved(a):
                    self.open.pop(key, None)
                    continue
            except Exception:  # noqa: BLE001
                log.exception("checking an alert failed")
                continue
            if self.snoozes is not None and self.snoozes.covers(a):
                continue  # no follow-ups while snoozed; still a problem afterwards, they resume
            if item["step"] >= len(self.ladder):
                self._done(key)  # done escalating; it stays in the activity log
                continue
            after, how = self.ladder[item["step"]]
            if now - item["since"] < after:
                continue
            item["step"] += 1
            mins = int((now - item["since"]) / 60)
            text = f"Still not sorted, {mins} minutes on: {a.get('text', 'a house alert')}"
            if how == "speak":
                await self.notifier.notify("anomaly", text, urgent=False)  # spoken unless it's quiet hours
            else:
                await self.notifier.notify("anomaly", f"Last call. {text}", urgent=True)
            await self.bus.publish("alert.escalated", {"key": key, "step": item["step"], "how": how, "text": text,
                                                       "action": a.get("action"), "severity": a.get("severity")})
            acted.append(key)
        return acted

    def start(self) -> None:
        self._unsubs.append(self.bus.subscribe("anomaly.detected", self._on_anomaly))

        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("alert escalation failed")
                await asyncio.sleep(self.tick_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="alert-escalation")

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
