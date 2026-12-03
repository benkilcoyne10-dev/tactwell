"""Skill writer: when the user has set the same house things together by hand on three different days, Basil writes a
skill that does it and leaves it pending.

It reads the house action log (only what the user did himself), groups actions made within a few minutes of each other,
and looks for a group that ends the same way on several days. The skill is ordinary code through the usual door:
safety-checked, nothing runs until the user reads and approves it, and approving changes nothing in the house. Locks,
the garage and plugs are never included. Each group is offered once, so a skill the user deletes stays deleted.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Callable

from ..skills.registry import obj_schema

log = logging.getLogger(__name__)

BY_HAND = ("chat", "hud", "voice", "user", "cli")
WINDOW_S = 180  # actions closer together than this are one go
MIN_DAYS = 3
LOOKBACK_DAYS = 30
MAX_STEPS = 12
EVERY_S = 1800
KEY = "skillwriter.offered"


def _step(device: str, action: str) -> tuple[str, dict[str, Any], str] | None:
    """(tool, arguments, words) for one logged action, or None for anything a written skill never does."""
    light = re.fullmatch(r"(on|off)(?: (\d{1,3})%)?", action) if device.startswith("light.") else None
    if light:
        room = device[len("light."):]
        args: dict[str, Any] = {"room": room, "on": light[1] == "on"}
        if light[2]:
            args["brightness"] = int(light[2])
        return "set_light", args, f"{room.replace('_', ' ')} light {action}"
    if device == "thermostat" and action.endswith("F") and action[:-1].isdigit():
        return "set_thermostat", {"target_f": int(action[:-1])}, f"thermostat to {action[:-1]}°F"
    if device == "house_mode" and action in ("home", "away", "night"):
        return "set_house_mode", {"mode": action}, f"{action} mode"
    return None


def find_patterns(rows: list[dict[str, Any]], min_days: int = MIN_DAYS) -> list[dict[str, Any]]:
    """Groups of two or more settings made together on ``min_days`` different days, most days first."""
    goes: list[list[dict[str, Any]]] = []
    for row in sorted(rows, key=lambda r: r["ts"]):
        if goes and row["ts"] - goes[-1][-1]["ts"] <= WINDOW_S:
            goes[-1].append(row)
        else:
            goes.append([row])
    seen: dict[tuple[tuple[str, str], ...], dict[str, Any]] = {}
    for go in goes:
        end = {r["device"]: r["action"] for r in go if _step(r["device"], r["action"])}  # the last setting wins
        if not 2 <= len(end) <= MAX_STEPS:
            continue
        entry = seen.setdefault(tuple(sorted(end.items())), {"days": set(), "minutes": []})
        at = datetime.fromtimestamp(go[0]["ts"])
        entry["days"].add(at.date())
        entry["minutes"].append(at.hour * 60 + at.minute)
    found = [{"settings": sig, "days": len(e["days"]), "minute": sorted(e["minutes"])[len(e["minutes"]) // 2]}
             for sig, e in seen.items() if len(e["days"]) >= min_days]
    return sorted(found, key=lambda p: (-p["days"], p["settings"]))


class SkillWriter:
    def __init__(self, db: Any, skills: Any, notifier: Any = None, enabled: Callable[[], bool] | None = None,
                 time_fn: Callable[[], float] = time.time) -> None:
        self.db = db
        self.skills = skills
        self.notifier = notifier
        self.enabled = enabled
        self._time = time_fn
        self._task: asyncio.Task[Any] | None = None

    def _offered(self) -> list[str]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return []
        return data if isinstance(data, list) else []

    async def check(self) -> str | None:
        """Write at most one new pending skill. Returns its name, or None when there's nothing new."""
        if self.enabled is not None and not self.enabled():
            return None
        marks = ",".join("?" * len(BY_HAND))
        rows = self.db.query(f"SELECT ts, device, action FROM actions WHERE ts>=? AND source IN ({marks})",
                             (self._time() - LOOKBACK_DAYS * 86400, *BY_HAND))
        offered = self._offered()
        for pattern in find_patterns(rows):
            mark = hashlib.sha256(json.dumps(pattern["settings"]).encode()).hexdigest()[:12]
            if mark in offered:
                continue
            steps = [s for s in (_step(d, a) for d, a in pattern["settings"]) if s]
            hour, minute = divmod(pattern["minute"], 60)
            clock = f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"
            words = [s[2] for s in steps]
            what = ", ".join(words[:-1]) + f" and {words[-1]}"
            name = f"usual_{hour:02d}{minute:02d}_{mark[:6]}"
            code = (
                "def run(args, tools):\n"
                f"    steps = {[(tool, kwargs) for tool, kwargs, _ in steps]!r}\n"
                "    for name, kwargs in steps:\n"
                "        tools.call(name, **kwargs)\n"
                f"    return {'Done: ' + what + '.'!r}\n"
            )
            await self.skills.create_skill(
                name=name,
                description=f"What you set by hand together around {clock}: {what}.",
                code=code,
                input_schema=obj_schema(),
                uses_tools=sorted({s[0] for s in steps}),
                overwrite=True,
            )
            self.db.set_setting(KEY, json.dumps([*offered, mark]))
            if self.notifier is not None:
                await self.notifier.notify(
                    "skill", f"On {pattern['days']} days you set {what} together, around {clock}. I wrote a skill "
                             "that does it in one go; it's in Skills for you to read, and runs only if you approve it.",
                    speak=False)
            return name
        return None

    def start_loop(self) -> None:
        async def loop() -> None:
            while True:
                await asyncio.sleep(EVERY_S)
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("skill writer check failed")

        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="skill-writer")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
