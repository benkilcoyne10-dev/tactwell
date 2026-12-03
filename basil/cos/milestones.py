"""Milestone moments: when something big completes, Basil marks it once.

A whole plan phase done, a milestone step (the LLC filed, the keys, the license), move-in day, every candidacy
form filed, or a lift PR (the latest day's top set heavier than any before it). Each is marked exactly once: a
brief "Milestone logged" moment across the HUD (no confetti), a line in Moments on Us, and one spoken sentence
if the user's home and it isn't quiet hours. On first run everything already true is recorded silently, so a new
install never floods him with old news.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from typing import Any, Awaitable, Callable

from .lifts import set_text, top_set

log = logging.getLogger(__name__)
KEY = "milestones.seen"
PER_CHECK = 2  # never a burst: anything more waits for the next check


def lift_prs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Exercises whose latest day's top set beats (heavier, or as heavy for more reps) every earlier day's."""
    by_ex: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for r in rows:
        by_ex.setdefault(r["exercise"], {}).setdefault(r["day"], []).append(r)
    out = []
    for ex, days in by_ex.items():
        if len(days) < 2 or not any(float(s["weight"]) > 0 for d in days.values() for s in d):
            continue  # a first session isn't a record, and bodyweight reps aren't counted
        latest = max(days)
        best = top_set(days[latest])
        before = top_set([s for d, sets in days.items() if d < latest for s in sets])
        if best and before and (best["weight"], best["reps"]) > (before["weight"], before["reps"]) \
                and best["weight"] >= before["weight"]:
            out.append({"exercise": ex, "day": latest, "set": set_text(best)})
    return out


class Milestones:
    def __init__(self, db: Any, clock: Any, bus: Any = None, bond: Any = None, fresh: Any = None,
                 candidacy: Any = None, speak: Callable[[str], Awaitable[Any]] | None = None) -> None:
        self.db = db
        self.clock = clock
        self.bus = bus
        self.bond = bond
        self.fresh = fresh
        self.candidacy = candidacy
        self.speak = speak  # says one sentence when the user's home and it isn't quiet hours (set by the app)
        self._task: asyncio.Task[Any] | None = None
        self._lock = asyncio.Lock()

    def detect(self) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        today = self.clock.now().date()
        if self.bond is not None:  # whole phases and milestone steps, as Us already lists them
            try:
                for m in self.bond.moments():
                    if m.get("source") == "plan":
                        out.append({"key": "plan:" + m["text"], "text": m["text"], "moment": ""})
            except Exception:  # noqa: BLE001
                log.debug("milestones: moments failed", exc_info=True)
        if self.fresh is not None and getattr(self.fresh, "available", False):
            try:
                moved = str(self.fresh.snapshot().get("moved_in") or "")
                if moved and date.fromisoformat(moved[:10]) <= today:
                    text = "Move-in day: the house is yours."
                    out.append({"key": f"move_in:{moved[:10]}", "text": text, "moment": "You moved in"})
            except Exception:  # noqa: BLE001
                log.debug("milestones: move-in failed", exc_info=True)
        if self.candidacy is not None:
            try:
                forms = self.candidacy.kit()["forms"]
                if forms["total"] and forms["filed"] >= forms["total"]:
                    out.append({"key": "candidacy:filed", "text": "Every school board form is filed.",
                                "moment": "You filed every school board form"})
            except Exception:  # noqa: BLE001
                log.debug("milestones: candidacy failed", exc_info=True)
        try:
            rows = self.db.query("SELECT day, exercise, weight, reps FROM lift_sets")
        except Exception:  # noqa: BLE001
            rows = []
        for pr in lift_prs(rows):
            text = f"New personal record: {pr['exercise']} {pr['set']}."
            out.append({"key": f"pr:{pr['exercise']}:{pr['day']}", "text": text, "moment": text.rstrip(".")})
        return out

    def _seen(self) -> dict[str, str] | None:
        raw = self.db.get_setting(KEY, "")
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    async def check(self) -> list[dict[str, str]]:
        async with self._lock:
            found = self.detect()
            seen = self._seen()
            today = self.clock.now().date().isoformat()
            if seen is None:  # first run: what's already true is old news
                self.db.set_setting(KEY, json.dumps({m["key"]: today for m in found}))
                return []
            new = [m for m in found if m["key"] not in seen][:PER_CHECK]
            for m in new:
                seen[m["key"]] = today
            if new:
                self.db.set_setting(KEY, json.dumps(seen))
        for m in new:
            if m["moment"] and self.bond is not None:
                try:
                    self.bond.add_moment(m["moment"])
                except Exception:  # noqa: BLE001
                    log.debug("milestones: moment save failed", exc_info=True)
            if self.bus is not None:
                await self.bus.publish("milestone", {"key": m["key"], "text": m["text"]})
            if self.speak is not None:
                try:
                    await self.speak(f"Milestone logged. {m['text']}")
                except Exception:  # noqa: BLE001
                    log.debug("milestones: speaking failed", exc_info=True)
        return new

    def start(self, interval: float = 600.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("milestone check failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="milestones")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
