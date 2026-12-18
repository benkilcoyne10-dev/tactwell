"""Describe a scene: "Basil, make the living room cozy", "bright for cleaning", "movie night".

The words map to light settings per room (on/off, brightness, colour) with plain rules, no model call. Only lights
are ever touched: ``apply`` calls ``set_light`` and nothing else, so a scene can never unlock a door, disarm an
alarm or open the garage. "Save that as reading nook" keeps what those lights are doing now under the user's name (so
a level they changed after the scene is the one kept); "save the lights as movie time" or "save the living room
lights as ..." does the same with no scene first. "Reading nook" then replays it. On the simulator the reply says
so. Every scene goes through the undo journal ("undo that").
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
    "movie": (10, "warm"), "reading": (35, "warm"), "focus": (85, "daylight"), "work": (85, "daylight"),
    "bright": (100, "daylight"), "cleaning": (100, "daylight"), "bright for cleaning": (100, "daylight"),
    "night light": (5, "warm"), "nightlight": (5, "warm"), "dim": (20, "warm"), "party": (80, "purple"),
    "game day": (90, "white"), "off": (0, "warm"), "dark": (0, "warm"),
    "evening": (45, "warm"), "workout": (100, "daylight"),
}
# a mode that belongs to one room when none is named. Dec 11: "Turn on reading mode in the living room" wasn't
# understood, Basil guessed 80%, and the user asked for "a warm 35": reading is the living room, 2700 K ("warm"), 35%.
HOME_ROOM = {"reading": "living room"}
# everyday words ("evening", "get my workout"): a scene only for a named room, or when lights or a mode are mentioned
_EVERYDAY = {"evening", "workout"}
_MOOD_WORDS = sorted(MOODS, key=len, reverse=True)
_ASK = re.compile(r"^(?:make|set|turn|put|get)\s+(?:the\s+|my\s+)?(?P<where>.*?)\s*(?:to|for|into|in)?\s*"
                  r"(?:a\s+)?(?P<mood>" + "|".join(re.escape(m) for m in _MOOD_WORDS) + r")(?:\s+(?:mode|vibe|scene|lighting|lights))?$"
                  r"|^(?:(?:turn|switch|put) on\s+)?(?:the\s+)?"  # "turn on reading mode in the living room"
                  r"(?P<mood2>" + "|".join(re.escape(m) for m in _MOOD_WORDS) + r")(?:\s+(?:mode|vibe|scene|lighting|lights))?"
                  r"(?:\s+in\s+(?:the\s+|my\s+)?(?P<where2>.+))?$")
_SAVE = re.compile(r"^(?:save|keep|remember) (?P<what>that|this|it|this scene|this lighting|"
                   r"(?:the |these )?(?:(?P<room>[\w ]+?) )?lights?) as (?P<called>a scene called )?"
                   r"(?:\"|')?(?P<name>[\w' -]{2,30}?)(?:\"|')?$")
_NOT_A_NAME = re.compile(r"^(?:is|it is|they are|they're|that|this|before|usual|normal)\b")
_ABOUT_LIGHTS = re.compile(r"\b(mode|vibe|scene|lighting|lights?)\b")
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
    where = " ".join(re.sub(r"\b(the|my|lights?|room)\b", " ", where).split())
    if where == "on":  # "turn on party mode": "on" is not a room, so none was named
        where = ""
    if mood in _EVERYDAY and not where and not _ABOUT_LIGHTS.search(m.string):
        return None
    # one word with no room ("work", "off", "turn off") is too easily said or misheard to set every light
    if not where and " " not in mood and not _ABOUT_LIGHTS.search(m.string):
        return None
    return mood, where


def plan(mood: str, where: str, rooms: dict[str, Any]) -> list[dict[str, Any]]:
    """The light changes for a mood in the named room(s); every room when none is named. A room is named by whole
    words ("it" is not the kitchen), whatever Settings → "Check devices after a command" says."""
    brightness, color = MOODS[mood]
    lit = {k: v for k, v in rooms.items() if isinstance(v, dict) and "light" in v}
    if where and where not in _EVERYWHERE:
        lit = {k: v for k, v in lit.items() if _in_room(where, k, v)}
    return [{"room": k, "on": brightness > 0, "brightness": brightness or None, "color": color if brightness else None}
            for k in lit]


def _in_room(where: str, key: str, room: Any) -> bool:
    name = str(room.get("name", "")).lower() if isinstance(room, dict) else ""
    return any(re.search(rf"(?<!\w){re.escape(where)}(?!\w)", n) for n in (key.replace("_", " "), name) if n)


def as_now(rooms: dict[str, Any], keys: list[str], remembered: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What these rooms' lights are doing right now, as scene steps. A bulb's exact warmth is kept ("2400K"). A room
    the house has no reading for keeps the step Basil last set there, when there is one."""
    out: list[dict[str, Any]] = []
    for key in keys:
        light = (rooms.get(key) or {}).get("light") if isinstance(rooms.get(key), dict) else None
        if not isinstance(light, dict) or "on" not in light:
            if key in remembered:
                out.append(remembered[key])
            continue
        on = bool(light["on"])
        color = f"{light['kelvin']}K" if light.get("kelvin") else light.get("color")
        # a bulb with no level (plain on/off) reads 0: never kept as "brightness 0", which would switch it off
        out.append({"room": key, "on": on, "brightness": (light.get("brightness") or None) if on else None,
                    "color": (color or None) if on else None})
    return out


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

    async def _now(self, where: str, that: bool) -> list[dict[str, Any]] | str:
        """The steps to save: the named room, else ("save that") the rooms of the scene just set, else every light
        that's on. Read from the house as it is now. A sentence instead when there's nothing to keep."""
        rooms = (await self.home.get_state()).get("rooms") or {}
        lit = [k for k in await self.home.light_ids() if k in rooms]
        remembered = {s["room"]: s for s in self.last[1]} if self.last is not None else {}
        if where:
            keys = [k for k in lit if _in_room(where, k, rooms[k])]
            if not keys:
                return f"I don't know a room called {where}."
        elif that and remembered:
            keys = [k for k in lit if k in remembered]
        else:
            keys = [k for k in lit if isinstance(rooms[k], dict) and (rooms[k].get("light") or {}).get("on")]
        steps = as_now(rooms, keys, remembered)
        return steps or "No lights are on, so there's nothing to save."

    def _tail(self) -> str:
        return " (That's the simulator; Home Assistant isn't connected yet.)" if self.simulated else ""

    async def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON

        if source not in PERSON or self.home is None:
            return None
        t = _norm(text)
        m = _SAVE.match(t)
        # "save that as ..." right after a scene, or a sentence that says it's about the lights: "remember this as
        # my locker code" with no scene before it is not a scene, and goes on to Basil
        # ..."keep the lights as they are" names nothing
        if m and not _NOT_A_NAME.match(m.group("name")) and (
                self.last is not None or m.group("what") not in ("that", "this", "it") or m.group("called")
                or _ABOUT_LIGHTS.search(m.group("name"))):
            name = " ".join(m.group("name").split())
            steps = await self._now(" ".join(re.sub(r"\b(the|my|room)\b", " ", m.group("room") or "").split()),
                                    m.group("what") in ("that", "this", "it"))
            if isinstance(steps, str):
                return steps
            data = self.saved()
            data[name] = steps
            self.db.set_setting(SAVED_KEY, json.dumps(dict(list(data.items())[-30:])))
            return f"Saved as \"{name}\". Say \"{name}\" any time."
        name = re.sub(r"^(?:scene\s+|set\s+(?:the\s+)?scene\s+(?:to\s+)?|(?:turn|switch|put)\s+on\s+(?:the\s+)?)",
                      "", t)
        named = self.saved().get(name)
        if named:
            n = await self.apply(name, named)
            return f"{name[:1].upper() + name[1:]}: {n} light{'s' if n != 1 else ''} set.{not_responding(self.silent)}{self._tail()}"
        asked = parse(text)
        if asked is None:
            return None
        mood, where = asked
        where = where or HOME_ROOM.get(mood, "")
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
