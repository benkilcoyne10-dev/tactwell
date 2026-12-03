"""Energy map (BACKLOG §23): the hours the user actually does each kind of work best, read from his own history.

Deep work: when plan steps and focus blocks get finished (the focus window's weights). Training: when his real
workouts start (Garmin; demo and simulator rows never count). Each needs five readings before it names a stretch.
Nothing Basil keeps shows which hours suit time with people, so that one says so instead of guessing.

Plain code, no model call, answered only when asked.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from .bedtime import REAL
from .opmanual import best_hours

ENOUGH = 5
DAYS = 90
_ASK = re.compile(r"^(?:basil[, ]+)?(?:(?:show me )?(?:my )?energy map|when am i (?:at my )?(?:best|sharpest)|"
                  r"what are my best hours)$")


def _first_hour(weights: dict[int, float]) -> int:
    """Where best_hours' three-hour stretch begins (the same pick it makes)."""
    return max(range(5, 22), key=lambda h: (sum(weights.get(h + i, 0) for i in range(3)), -h))


def _in_window(weights: dict[int, float]) -> float:
    """How much of the weight falls inside that stretch."""
    start = _first_hour(weights)
    return sum(weights.get(start + i, 0) for i in range(3))


class EnergyMap:
    def __init__(self, db: Any, clock: Any, focuswindow: Any) -> None:
        self.db, self.clock, self.focuswindow = db, clock, focuswindow

    def _deep(self) -> dict[str, Any]:
        weights = self.focuswindow.weights(self.clock.now())
        hours = best_hours(weights)
        if hours is None:
            return {"hours": None, "why": "not enough finished steps or focus blocks yet"}
        share = _in_window(weights) / sum(weights.values())
        return {"hours": hours, "start": _first_hour(weights),
                "why": f"{round(share * 100)}% of your finished steps and focus time, last 60 days"}

    def _training(self) -> dict[str, Any]:
        since = (self.clock.now().date() - timedelta(days=DAYS)).isoformat()
        weights: dict[int, float] = {}
        for row in self.db.query(f"SELECT start FROM workouts WHERE date>=? AND start<>'' AND {REAL}", (since,)):
            m = re.search(r"(?:^|[T ])(\d{1,2}):\d{2}", str(row["start"]))
            if m:
                weights[int(m.group(1))] = weights.get(int(m.group(1)), 0) + 1
        total = int(sum(weights.values()))
        hours = best_hours(weights) if total >= ENOUGH else None
        if hours is None:
            return {"hours": None, "why": f"{total} timed workout{'' if total == 1 else 's'} in {DAYS} days; {ENOUGH} are needed"}
        return {"hours": hours, "start": _first_hour(weights),
                "why": f"{int(_in_window(weights))} of {total} workouts started then, last {DAYS} days"}

    def map(self) -> dict[str, Any]:
        deep, training = self._deep(), self._training()
        parts = [f"Deep work: {deep['hours']}, {deep['why']}." if deep["hours"] else f"Deep work: {deep['why']}.",
                 f"Training: you usually train {training['hours']}, {training['why']}." if training["hours"]
                 else f"Training: {training['why']}.",
                 "Nothing I keep shows your best hours with people yet."]
        return {"deep_work": deep, "training": training,
                "people": {"hours": None, "why": "nothing kept shows it yet"}, "say": " ".join(parts)}

    def stretch(self, kind: str) -> tuple[int, str] | None:
        """For planners: (first hour, "3 PM–6 PM") of the learned "deep" or "training" stretch; None while thin."""
        got = self._deep() if kind == "deep" else self._training()
        return (got["start"], got["hours"]) if got["hours"] else None

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return self.map()["say"] if _ASK.match(t) else None


def register_energy_map_tools(registry: Any, energy: EnergyMap) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return energy.map()

    registry.register(Tool(
        "energy_map", "the user's best hours for deep work and training, learned from his own finished work and Garmin "
                      "workouts. Read-only. Use it when planning when he should do something.",
        obj_schema({}), show, category="info"))
