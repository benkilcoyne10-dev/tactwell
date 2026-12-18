"""'Basil, put the floorplan on the wall': the wall display stations show that page full screen for a few minutes,
then drift home to Ambient. Only the user's own requests (chat, voice, the HUD) move the wall; a background turn, the
scheduler or a skill never does. No model call: the fast path answers instantly.

The throw travels as a ``wall.show`` bus event ({tab, until, minutes}); every station HUD (``?station=``) switches to
that page and goes home when ``until`` passes, or on ``wall.clear``. A station that loads mid-throw picks it up from
GET /api/wall.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from .security import PERSON_SOURCES

DEFAULT_MIN = 5
MAX_MIN = 30

# what the wall can show beyond the "show me" pages: Mission Control and the gym clock
EXTRA: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\b(mission control|missions?)\b"), "Missions", "Mission Control"),
    (re.compile(r"\b(gym clock|clock|timer|workout)\b"), "Gym", "the gym clock"),
    (re.compile(r"\b(floor ?plan|the house|house)\b"), "Home", "the floorplan"),
    (re.compile(r"\b(flights?|trip|travel)\b"), "Today", "the trip"),
    (re.compile(r"\b(driveway|porch|cameras?|outside)\b"), "Vision", "the cameras"),
]
TAB_LABELS = {"Fresh start": "the plan", "Today": "today", "Home": "the house", "Tasks": "your tasks",
              "Health": "your health", "Mind map": "the map", "Missions": "Mission Control", "Gym": "the gym clock",
              "Vision": "the cameras", "Inbox": "the inbox", "Roadmap": "the roadmap", "Systems": "my systems"}

_WALL = r"(?:the |my )?(?:wall|walls|wall display|wall screen|tablet|station|big screen)"
_THROW = re.compile(
    r"^(?:can you |could you |please )?(?:put|throw|show|send|cast|get|pull up|bring up)\s+(?:up\s+)?"
    rf"(?:the |my |your )?(?P<what>.+?)\s+(?:up\s+)?(?:on|onto|to)\s+{_WALL}"
    r"(?:\s+for\s+(?P<n>\d{1,2})\s*(?:min|mins|minutes?))?(?:\s+please)?$")
_CLEAR = re.compile(
    rf"^(?:please )?(?:(?:take|get) (?:it|that|this|everything) off {_WALL}|clear {_WALL}|"
    rf"(?:send|put) {_WALL} (?:back )?home|{_WALL} back to (?:normal|ambient))(?:\s+please)?$")


# the wall's screen itself: sleep (black, wake lock released so the tablet's own timeout can switch it off), wake,
# and brightness (a dimming filter: a web page can't drive the backlight, so 100% is the tablet's own setting)
_SCREEN_SLEEP = re.compile(
    rf"^(?:please )?(?:put {_WALL} to sleep|(?:turn|switch) (?:off )?{_WALL}(?: off)?|{_WALL} (?:to )?sleep|"
    rf"sleep {_WALL}|blank {_WALL}|black out {_WALL})(?:\s+please)?$")
_SCREEN_WAKE = re.compile(
    rf"^(?:please )?(?:wake (?:up )?{_WALL}(?: up)?|(?:turn|switch) (?:on )?{_WALL}(?: on)?|{_WALL} (?:wake up|on))"
    r"(?:\s+please)?$")
_SCREEN_LEVEL = re.compile(
    rf"^(?:please )?(?:set |make |turn )?{_WALL}(?:'s)? (?:brightness )?(?:to |at )?(?P<pct>\d{{1,3}})\s*(?:%|percent)"
    rf"(?:\s+brightness)?$|^(?:please )?(?:set |turn )?(?:the )?brightness (?:of |on )?{_WALL} (?:to )?"
    r"(?P<pct2>\d{1,3})\s*(?:%|percent)?$")
_SCREEN_STEP = re.compile(rf"^(?:please )?(?P<dir>dim|brighten|darken)(?: up)? {_WALL}(?: a bit| a little| more)?$"
                          rf"|^(?:make )?{_WALL} (?P<dir2>dimmer|brighter|darker)$")
MIN_LEVEL = 10  # never fully black from brightness alone: that's what sleep is for
STEP = 25


def screen_request(text: str) -> tuple[str, int | None] | None:
    """('sleep'|'wake', None), ('level', pct) or ('step', ±STEP); None when it's not about the wall's screen."""
    t = _clean(text)
    if _SCREEN_SLEEP.match(t):
        return ("sleep", None)
    if _SCREEN_WAKE.match(t):
        return ("wake", None)
    m = _SCREEN_LEVEL.match(t)
    if m:
        return ("level", max(MIN_LEVEL, min(100, int(m.group("pct") or m.group("pct2")))))
    m = _SCREEN_STEP.match(t)
    if m:
        d = m.group("dir") or m.group("dir2")
        return ("step", STEP if d.startswith("bright") else -STEP)
    return None


def _clean(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())
    return re.sub(r"\s+", " ", t).rstrip("?.! ")


def page_for(what: str) -> tuple[str, str] | None:
    """(HUD tab or section, how Basil names it) for the words after 'put ... on the wall'."""
    from .showme import PAGES

    w = what.strip().lower()
    for pattern, page, label in EXTRA:
        if pattern.search(w):
            return page, label
    for pattern, page, _reply in PAGES:
        if pattern.search(w):
            return page, TAB_LABELS.get(page, page.lower())
    return None


def wall_request(text: str) -> tuple[str, str, str, int] | tuple[str] | None:
    """('show', page, label, minutes), ('clear',), or None when the words aren't about the wall."""
    t = _clean(text)
    if _CLEAR.match(t):
        return ("clear",)
    m = _THROW.match(t)
    if not m or len(m.group("what").split()) > 5:
        return None
    found = page_for(m.group("what"))
    if found is None:
        return None
    minutes = max(1, min(MAX_MIN, int(m.group("n") or DEFAULT_MIN)))
    return ("show", found[0], found[1], minutes)


class Wall:
    """What the wall displays are showing on the user's request, and for how long."""

    def __init__(self, bus: Any, stations: Any = None, time_fn: Callable[[], float] = time.time) -> None:
        self.bus = bus
        self.stations = stations
        self._time = time_fn
        self._showing: dict[str, Any] | None = None
        self._screen: dict[str, Any] = {"asleep": False, "brightness": 100}
        self._commanded = False

    def screen(self) -> dict[str, Any]:
        return dict(self._screen)

    def commanded_screen(self) -> dict[str, Any] | None:
        """The screen state a station should catch up to, or None if nobody has set it since Basil started: the
        defaults would wake a wall that was put to sleep before a restart."""
        return self.screen() if self._commanded else None

    async def set_screen(self, action: str, value: int | None, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            raise PermissionError("Only the user changes the wall.")
        s = self._screen
        if action == "sleep":
            s["asleep"] = True
            text = "The wall's asleep. Say \"wake the wall\" or tap it to bring it back."
        elif action == "wake":
            s["asleep"] = False
            text = "The wall's awake."
        elif action in ("level", "step"):
            level = int(value or 0) if action == "level" else s["brightness"] + int(value or 0)
            s["brightness"] = max(MIN_LEVEL, min(100, level))
            s["asleep"] = False
            text = (f"Wall brightness {s['brightness']}%." if s["brightness"] < 100
                    else "The wall's at full brightness (the tablet's own setting).")
        else:
            raise ValueError("sleep, wake, level or step")
        self._commanded = True
        await self.bus.publish("wall.screen", dict(s))
        online = self._online()
        if online == 0:
            text += " No wall display is online right now; it'll apply when one comes on."
        return {**s, "stations_online": online, "text": text}

    def current(self) -> dict[str, Any] | None:
        if self._showing and self._showing["until"] <= self._time():
            self._showing = None
        return dict(self._showing) if self._showing else None

    def _online(self) -> int:
        try:
            return sum(1 for s in self.stations.status()["stations"] if s.get("online")) if self.stations else 0
        except Exception:  # noqa: BLE001
            return 0

    async def show(self, page: str, label: str, minutes: int, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            raise PermissionError("Only the user puts things on the wall.")
        minutes = max(1, min(MAX_MIN, int(minutes)))
        until = self._time() + minutes * 60
        self._showing = {"tab": page, "label": label, "minutes": minutes, "until": until}
        await self.bus.publish("wall.show", dict(self._showing))
        online = self._online()
        if online == 0:
            text = (f"No wall display is online right now; {label} will show on any that comes on in the next "
                    f"{minutes} minute{'s' if minutes != 1 else ''}.")
        else:
            text = f"{label[0].upper()}{label[1:]} is on the wall for {minutes} minute{'s' if minutes != 1 else ''}."
        return {**self._showing, "stations_online": online, "text": text}

    async def clear(self, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            raise PermissionError("Only the user changes the wall.")
        had = self.current()
        self._showing = None
        await self.bus.publish("wall.clear", {})
        return {"cleared": bool(had), "text": "The wall's back home." if had else "Nothing's on the wall."}

    async def answer(self, text: str, source: str) -> str | None:
        """The fast path: a reply for a wall request from the user, else None (a background turn falls through)."""
        if source not in PERSON_SOURCES:
            return None
        screen = screen_request(text)
        if screen is not None:
            return (await self.set_screen(screen[0], screen[1], source))["text"]
        asked = wall_request(text)
        if asked is None:
            return None
        if asked[0] == "clear":
            return (await self.clear(source))["text"]
        _, page, label, minutes = asked  # type: ignore[misc]
        return (await self.show(page, label, minutes, source))["text"]


def register_wall_tools(registry: Any, wall: Wall) -> None:
    from .skills.registry import Tool, obj_schema

    async def put_on_wall(a: dict[str, Any], c: Any) -> Any:
        source = getattr(c, "source", "")
        try:
            if a.get("screen") in ("sleep", "wake"):
                return await wall.set_screen(str(a["screen"]), None, source)
            if a.get("brightness") is not None:
                return await wall.set_screen("level", int(a["brightness"]), source)
            if a.get("clear"):
                return await wall.clear(source)
            found = page_for(str(a.get("view") or ""))
            if found is None:
                return {"error": "I can put the plan, the house, today or the trip, Mission Control, the gym clock, "
                                 "tasks, health, the map or the cameras on the wall."}
            return await wall.show(found[0], found[1], int(a.get("minutes") or DEFAULT_MIN), source)
        except PermissionError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "put_on_wall",
        "Show a page full screen on the wall display stations (the tablets) for a few minutes, then they go back "
        "to Ambient: 'put the floorplan on the wall', 'throw Mission Control up on the wall for 10 minutes', "
        "'take it off the wall' (clear=true), 'put the wall to sleep' / 'wake the wall' (screen), 'wall to 40%' "
        "(brightness). Only when the user asks.",
        obj_schema({"view": {"type": "string", "description": "plan, house/floorplan, today, trip, missions, gym "
                                                              "clock, tasks, health, map, cameras"},
                    "minutes": {"type": "integer", "minimum": 1, "maximum": MAX_MIN},
                    "clear": {"type": "boolean"},
                    "screen": {"type": "string", "enum": ["sleep", "wake"]},
                    "brightness": {"type": "integer", "minimum": MIN_LEVEL, "maximum": 100}}, []),
        put_on_wall, category="system", skill_callable=False))
