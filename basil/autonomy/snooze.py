"""Quiet one area's alerts for a while: "snooze garage alerts for an hour".

A snoozed alert is still recorded on the HUD, and safe steps (the garage closing itself) still run. It is only
not spoken or pushed. Anything that happens while the house is set to away is never snoozed.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from ..skills.registry import Tool, obj_schema

_KEY = "alerts.snoozed"
MAX_MINUTES = 12 * 60
NEVER = ("motion_while_away", "door_while_away")
_FILLER = {"the", "alert", "alerts", "all", "every", "everything", "house", "camera", "sensor"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("_", " ")))


def _area(text: str) -> str:
    return " ".join(w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER)


class AlertSnoozes:
    def __init__(self, db: Any, time_fn: Any = time.time) -> None:
        self.db = db
        self._time = time_fn

    def active(self) -> dict[str, float]:
        """Area -> when it ends. Expired ones drop out."""
        try:
            saved = json.loads(self.db.get_setting(_KEY, "{}") or "{}")
            return {a: float(t) for a, t in saved.items() if float(t) > self._time()}
        except (ValueError, TypeError, AttributeError):
            return {}  # unreadable means nothing is snoozed: alerts keep coming

    def clear(self) -> list[str]:
        """Turn every area back on. Returns the ones that were quiet."""
        was = sorted(self.active())
        self.db.set_setting(_KEY, "{}")
        return was

    def minutes_left(self) -> dict[str, int]:
        return {a: max(1, round((t - self._time()) / 60)) for a, t in self.active().items()}

    def set(self, area: str, minutes: int) -> str:
        """Snooze ``area`` for ``minutes`` (0 ends it). Returns the area as saved."""
        name = _area(area)
        if not name:
            raise ValueError("say which area, like garage or porch")
        live = self.active()
        if minutes <= 0:
            live.pop(name, None)
        else:
            live[name] = self._time() + min(minutes, MAX_MINUTES) * 60
        self.db.set_setting(_KEY, json.dumps(live))
        return name

    def covers(self, anomaly: dict[str, Any]) -> bool:
        if anomaly.get("away") or anomaly.get("kind") in NEVER:
            return False
        # ids only, never the alert's text: a camera summary is written by a model looking at strangers
        args = (anomaly.get("action") or {}).get("args") or {}
        where = _words(" ".join(str(v) for v in (anomaly.get("key"), anomaly.get("kind"), anomaly.get("room"),
                                                 anomaly.get("camera"), *args.values()) if v))
        return any(_words(area) <= where for area in self.active())


def register_snooze_tools(registry: Any, snoozes: AlertSnoozes) -> None:
    async def snooze_alerts(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "chat") in ("autonomous", "scheduler", "skill"):
            return {"error": "only the user can snooze alerts"}
        asked = str(a.get("area") or "")
        if not asked and "minutes" not in a:
            return {"snoozed_now": snoozes.minutes_left()}  # area -> minutes left; empty means none
        minutes = int(a.get("minutes", 60))
        if minutes <= 0 and not _area(asked):
            return {"alerts_back_on": snoozes.clear()}
        try:
            area = snoozes.set(asked, minutes)
        except ValueError as exc:
            return {"error": str(exc)}
        if minutes <= 0:
            return {"alerts_back_on": area}
        return {"snoozed": area, "minutes": min(minutes, MAX_MINUTES),
                "note": "Confirm in a few words. They still show on the screen, and away-from-home alerts still come."}

    registry.register(Tool("snooze_alerts", "Stop speaking and pushing house alerts for one area for a while "
                                            "(\"snooze garage alerts for an hour\", \"quiet the porch camera\"). "
                                            "minutes=0 turns them back on (no area: every area). "
                                            "Call with nothing to see what is snoozed now.",
                           obj_schema({"area": {"type": "string", "description": "garage, porch, front door…"},
                                       "minutes": {"type": "integer", "description": "default 60, at most 720"}}),
                           snooze_alerts, category="info", timeout_s=10))
