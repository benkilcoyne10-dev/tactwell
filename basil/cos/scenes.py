"""Describe a scene: "Basil, make the living room cozy", "bright for cleaning", "movie night".

The words map to light settings per room (on/off, brightness, colour) with plain rules, no model call. Only lights
are ever touched: ``apply`` calls ``set_light`` and nothing else, so a scene can never unlock a door, disarm an
alarm or open the garage. "Save that as reading nook" keeps the last scene under the user's name; "reading nook" then
replays it. On the simulator the reply says so. Every scene goes through the undo journal ("undo that").
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..hal.offline import NotResponding, not_responding

SAVED_KEY = "scenes.saved"
# mood -> (brightness 0-100, colour); brightness 0 means off
MOODS: dict[str, tuple[int, str]] = {
    "cozy": (35, "warm"), "cosy": (35, "warm"), "relaxing": (40, "warm"), "relaxed": (40, "warm"),
    "chill": (40, "warm"), "dinner": (50, "warm"), "romantic": (20, "warm"), "movie night": (10, "warm"),
    "movie": (10, "warm"), "reading": (75, "white"), "focus": (85, "daylight"), "work": (85, "daylight"),
    "bright": (100, "daylight"), "cleaning": (100, "daylight"), "bright for cleaning": (100, "daylight"),
    "night light": (5, "warm"), "nightlight": (5, "warm"), "dim": (20, "warm"), "party": (80, "purple"),
    "game day": (90, "white"), "off": (0, "warm"), "dark": (0, "warm"),
}
_MOOD_WORDS = sorted(MOODS, key=len, reverse=True)
_ASK = re.compile(r"^(?:make|set|turn|put|get)\s+(?:the\s+|my\s+)?(?P<where>.*?)\s*(?:to|for|into|in)?\s*"
                  r"(?:a\s+)?(?P<mood>" + "|".join(re.escape(m) for m in _MOOD_WORDS) + r")(?:\s+(?:mode|vibe|scene|lighting|lights))?$"
                  r"|^(?P<mood2>" + "|".join(re.escape(m) for m in _MOOD_WORDS) + r")(?:\s+(?:mode|vibe|scene|lighting|lights))?"
                  r"(?:\s+in\s+(?:the\s+|my\s+)?(?P<where2>.+))?$")
_SAVE = re.compile(r"^(?:save|keep|remember) (?:that|this|it|the lights?|this scene) as (?:a scene called )?"
                   r"(?:\"|')?(?P<name>[\w' -]{2,30}?)(?:\"|')?$")
_EVERYWHERE = {"", "house", "whole house", "everywhere", "all", "all rooms", "the house", "lights", "home"}


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())
    t = re.sub(r"\b(please|for me|now)\b", "", t)
    return " ".join(re.sub(r"[^\w' -]+", " ", t).split())


def parse(text: str) -> tuple[str, str] | None:
    """(mood, where) for 'make the living room cozy', or None."""
    m = _ASK.match(_norm(text))
    if not m:
        return None
    mood = m.group("mood") or m.group("mood2")
    where = (m.group("where") if m.group("mood") else m.group("where2")) or ""
    where = re.sub(r"\b(the|my|lights?|room)\b", " ", where)
    where = " ".join(where.split())
    # one word with no room ("work", "off", "turn off") is too easily said or misheard to set every light
    if not where and " " not in mood and not re.search(r"\b(mode|vibe|scene|lighting|lights?)\b", m.string):
        return None
    return mood, where


def plan(mood: str, where: str, rooms: dict[str, Any]) -> list[dict[str, Any]]:
    """The light changes for a mood in the named room(s); every room when none is named."""
    brightness, color = MOODS[mood]
    lit = {k: v for k, v in rooms.items() if isinstance(v, dict) and "light" in v}
    if where and where not in _EVERYWHERE:
        lit = {k: v for k, v in lit.items()
               if where in (k.replace("_", " "), str(v.get("name", "")).lower()) or where in k.replace("_", " ")}
    return [{"room": k, "on": brightness > 0, "brightness": brightness or None, "color": color if brightness else None}
            for k in lit]


def safe(steps: list[Any]) -> list[dict[str, Any]]:
    """The safety filter: only light settings survive (room, on, brightness, colour). Anything else is dropped."""
    out = []
    for s in steps:
        if not isinstance(s, dict) or not isinstance(s.get("room"), str):
            continue
        b = s.get("brightness")
        out.append({"room": s["room"], "on": bool(s.get("on")),
                    "brightness": max(0, min(100, int(b))) if isinstance(b, (int, float)) else None,
                    "color": str(s["color"]) if s.get("color") else None})
    return out


class Scenes:
    def __init__(self, db: Any, home: Any, undo: Any = None, simulated: bool = False) -> None:
        self.db, self.home, self.undo, self.simulated = db, home, undo, simulated
        self.last: tuple[str, list[dict[str, Any]]] | None = None
        self.silent: list[str] = []  # rooms whose light didn't answer the last scene

    def saved(self) -> dict[str, list[dict[str, Any]]]:
        try:
            data = json.loads(self.db.get_setting(SAVED_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    async def apply(self, label: str, steps: list[dict[str, Any]]) -> int:
        before = await self.undo.snapshot() if self.undo is not None else None
        n, self.silent = 0, []
        for s in safe(steps):
            try:
                await self.home.set_light(s["room"], on=s["on"], brightness=s["brightness"] if s["on"] else None,
                                          color=s["color"] if s["on"] else None, source="voice")
            except NotResponding:  # one dead bulb never leaves the rest of the scene unset
                self.silent.append(s["room"])
                continue
            n += 1
        if self.undo is not None and n:
            await self.undo.record_house(f"{label} scene", before, source="voice")
        return n

    def _tail(self) -> str:
        return " (That's the simulator; Home Assistant isn't connected yet.)" if self.simulated else ""

    async def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON

        if source not in PERSON or self.home is None:
            return None
        t = _norm(text)
        m = _SAVE.match(t)
        if m and self.last is not None:
            name = " ".join(m.group("name").split())
            data = self.saved()
            data[name] = self.last[1]
            self.db.set_setting(SAVED_KEY, json.dumps(dict(list(data.items())[-30:])))
            return f"Saved as \"{name}\". Say \"{name}\" any time."
        name = re.sub(r"^(?:scene\s+|set\s+(?:the\s+)?scene\s+(?:to\s+)?)", "", t)
        named = self.saved().get(name)
        if named:
            n = await self.apply(name, named)
            return f"{name[:1].upper() + name[1:]}: {n} light{'s' if n != 1 else ''} set.{not_responding(self.silent)}{self._tail()}"
        asked = parse(text)
        if asked is None:
            return None
        mood, where = asked
        state = await self.home.get_state()
        rooms = state.get("rooms") or {}
        lit = await self.home.light_ids()
        steps = plan(mood, where, {k: v for k, v in rooms.items() if k in lit})
        if not steps:
            if where and where not in _EVERYWHERE and plan(mood, where, rooms):
                return f"There's no light set up for {where}."
            # only a sentence about lights is told the room is unknown: "set a reminder for work" goes on to Basil
            unknown = where and where not in _EVERYWHERE and re.search(r"\b(lights?|lighting|scene)\b", t)
            return f"I don't know a room called {where}." if unknown else None
        n = await self.apply(mood, steps)
        steps = [s for s in steps if s["room"] not in self.silent]
        if not n:
            return not_responding(self.silent).strip()
        self.last = (mood, steps)
        b, color = MOODS[mood]
        what = "off" if b == 0 else f"{b}% {color}"
        rooms = (", ".join(s["room"].replace("_", " ") for s in steps) if len(steps) <= 3
                 else f"{len(steps)} rooms" if self.silent else f"all {len(steps)} rooms")
        return f"{mood[:1].upper() + mood[1:]}: {rooms} at {what}.{not_responding(self.silent)} Say \"save that as\" and a name to keep it.{self._tail()}"
