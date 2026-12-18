"""Arrival at the new home: the first time presence sees the user home at the new house, one spoken house status.

Fires once, ever: on the first "home" on or after move-in day (the Fresh Start plan's moved_in date;
without one it stays quiet). It says what the user can't see from the driveway: any door that isn't locked, the garage, the inside
temperature against the setpoint, and what's left for move-in (open plan steps in the move-in phase, plus
utilities still silent or waiting on him). Doors and temperature come only from the live house: the
simulator's pretend house is never described as his. Through the notifier, so quiet hours still hold.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from ..localpack import L, own

DEFAULT_MOVE_IN: date | None = own("first_arrival.move_in", None)  # no move-in date until the Fresh Start plan has one (tests set a date)

log = logging.getLogger(__name__)

DONE = L("arrival.maple.done")


class FirstArrival:
    def __init__(self, db: Any, clock: Any, home: Any, notifier: Any, fresh: Any = None, utilities: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.home = home
        self.notifier = notifier
        self.fresh = fresh
        self.utilities = utilities

    def move_in(self) -> date | None:  # None until the Fresh Start plan has a moved_in date
        if self.fresh is not None and getattr(self.fresh, "available", False):
            moved = (self.fresh.snapshot() or {}).get("moved_in")
            if moved:
                try:
                    return date.fromisoformat(str(moved)[:10])
                except ValueError:
                    pass
        return DEFAULT_MOVE_IN

    def done(self) -> bool:
        return bool(self.db.get_setting(DONE))

    async def _house(self) -> list[str]:
        try:
            state = await self.home.get_state()
        except Exception:  # noqa: BLE001
            log.debug("first arrival: house state unavailable", exc_info=True)
            return []
        if state.get("hardware") == "simulator":
            return []  # never the pretend house
        bits = []
        unlocked = [str(v.get("name") or k) for k, v in (state.get("locks") or {}).items()
                    if isinstance(v, dict) and v.get("locked") is False]
        if unlocked:
            bits.append(f"{', '.join(unlocked)} {'is' if len(unlocked) == 1 else 'are'} unlocked")
        elif state.get("locks"):
            bits.append("every door is locked")
        if (state.get("garage") or {}).get("open"):
            bits.append("the garage is open")
        t = state.get("thermostat") or {}
        cur, target = t.get("current_f"), t.get("target_f")
        if cur is not None:
            temp = f"it's {round(float(cur))}° inside"
            if target is not None and abs(float(cur) - float(target)) >= 2:
                temp += f", set to {round(float(target))}"
            bits.append(temp)
        return bits

    def _left(self) -> str:
        parts = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            todo = self.fresh.open_items()
            move = [i for i in todo if "move" in str(i.get("phase", "")).lower()] or \
                [i for i in todo if i.get("days_left") is not None and i["days_left"] <= 2]
            if move:
                first = move[0]["title"]
                parts.append(f"{len(move)} move-in step{'s' if len(move) != 1 else ''} left, first: "
                             f"{first[:1].lower() + first[1:]}")
        if self.utilities is not None:
            try:
                run = self.utilities.runway()
            except Exception:  # noqa: BLE001
                run = {}
            waiting = [s["label"] for s in run.get("services", []) if s.get("status") == "needs_you"]
            silent = [s["label"] for s in run.get("services", []) if s.get("status") == "unknown"]
            if waiting:
                parts.append(f"{', '.join(waiting)} need{'s' if len(waiting) == 1 else ''} something from you")
            if silent and run.get("connected"):
                parts.append(f"no confirmation yet for {', '.join(silent).lower()}")
        return "; ".join(parts)

    async def text(self) -> str:
        house = await self._house()
        left = self._left()
        lead = own("first_arrival.lead", "Welcome home. First time home.")
        body = (" " + house[0][:1].upper() + house[0][1:] + "".join(f", {b}" for b in house[1:]) + ".") if house else ""
        tail = f" Still to do: {left}." if left else ""
        return f"{lead}{body}{tail}"

    async def on_presence(self, event: Any) -> str:
        """Bus handler for presence.changed."""
        data = getattr(event, "data", event) or {}
        if data.get("state") != "home" or self.done() or self.notifier is None:
            return ""
        moved = self.move_in()
        if moved is None or self.clock.now().date() < moved:
            return ""  # no move-in date yet, or still at the old place
        self.db.set_setting(DONE, self.clock.now().isoformat(timespec="minutes"))
        line = await self.text()
        await self.notifier.notify("presence", line)
        return line
