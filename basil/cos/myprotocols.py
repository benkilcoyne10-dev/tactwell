"""Your own protocols: "Basil, when I say 'game time', set the gym lights bright, start a 90-minute focus block
and play my training mix".

Saved by name; saying the name (or "game time protocol") runs it. Steps can only be safe actions: lights, house
mode, a timer, a focus block, the briefing, music. Anything that would unlock, open or disarm is refused outright,
and the saved steps are validated again before every run. Each run goes through the undo journal, like the
built-in protocols, so "undo that" puts the house back.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from typing import Any

log = logging.getLogger(__name__)
KEY = "protocols.custom"
SAFE = {"light", "lights_off", "mode", "timer", "focus", "briefing", "music"}
MODES = {"home", "away", "night"}
UNSAFE = re.compile(r"\bunlock|\bopen\b|\bdisarm|\barm\b|\bgarage\b|\bdoor", re.I)
_DEFINE = [  # a quoted name ('game time', "I'm home") or an unquoted one followed by a comma
    re.compile(r"^when i say\s+[\"“‘'](?P<name>.{2,40}?)[\"”’']\s*[,:]?\s+(?:please\s+)?(?P<steps>.+)$", re.I),
    re.compile(r"^when i say\s+(?P<name>[\w' ]{2,40}?)\s*[,:]\s*(?:please\s+)?(?P<steps>.+)$", re.I),
]
_SPLIT = re.compile(r"\s*(?:,\s*(?:and\s+|then\s+)?|\s+and then\s+|\s+then\s+|\s+and\s+)\s*", re.I)
_LEVEL = {"bright": 100, "full": 100, "on": 80, "dim": 30, "low": 20, "soft": 30}


def _room_key(words: str, rooms: list[str]) -> str | None:
    want = re.sub(r"^(?:the|my)\s+", "", words.strip().lower()).replace(" ", "_")
    if want in rooms:
        return want
    loose = [r for r in rooms if want and (want in r or r in want)]
    return loose[0] if len(loose) == 1 else None


def parse_step(clause: str, rooms: list[str]) -> dict[str, Any] | None:
    c = clause.strip().lower().rstrip(".")
    m = re.match(r"^(?:turn |set |switch )?(?:all )?(?:the )?lights? off$|^(?:turn |switch )off (?:all )?(?:the )?lights$", c)
    if m:
        return {"do": "lights_off"}
    m = re.match(r"^(?:set |turn |switch )?(?:the |my )?(?P<room>[a-z ]+?) lights? (?:to )?(?P<how>bright|full|on|dim|low|soft|off|"
                 r"(?P<pct>\d{1,3})\s*%?(?: percent)?)$", c) or \
        re.match(r"^turn (?P<how>on|off) (?:the |my )?(?P<room>[a-z ]+?) lights?$", c)
    if m:
        room = _room_key(m.group("room"), rooms)
        if room is None:
            return None
        how = m.group("how")
        if how == "off":
            return {"do": "light", "room": room, "on": False}
        level = int(m.groupdict().get("pct") or 0) or _LEVEL.get(how, 80)
        return {"do": "light", "room": room, "on": True, "brightness": max(1, min(100, level))}
    m = re.match(r"^(?:start |begin |do )?(?:an? )?(?P<n>\d{1,3})[- ]?min(?:ute)?s? focus(?: block| session)?$|"
                 r"^focus (?:for )?(?P<n2>\d{1,3}) min(?:ute)?s?$", c)
    if m:
        return {"do": "focus", "minutes": max(5, min(240, int(m.group("n") or m.group("n2"))))}
    m = re.match(r"^(?:set |start )?(?:an? )?(?P<n>\d{1,3})[- ]?min(?:ute)?s? timer$", c)
    if m:
        return {"do": "timer", "minutes": max(1, min(240, int(m.group("n"))))}
    m = re.match(r"^(?:switch to |set |go to |put the house in )?(?:the )?(?P<mode>[a-z]+) mode$", c)
    if m and m.group("mode") in MODES:
        return {"do": "mode", "mode": m.group("mode")}
    if re.match(r"^(?:play |give me |start |read )?(?:my |the )?(?:morning )?briefing$|^brief me$", c):
        return {"do": "briefing"}
    m = re.match(r"^play (?:my |some |the )?(?P<what>.{2,40})$", c)
    if m:
        return {"do": "music", "query": m.group("what")}
    return None


def validate(steps: list[dict[str, Any]]) -> bool:
    """Only safe kinds, ever: a protocol can never unlock, open or disarm, however it was saved."""
    return bool(steps) and all(isinstance(s, dict) and s.get("do") in SAFE for s in steps) and \
        not any(s.get("do") == "mode" and s.get("mode") not in MODES for s in steps)


def describe(step: dict[str, Any]) -> str:
    kind = step["do"]
    if kind == "light":
        room = step["room"].replace("_", " ")
        return f"{room} lights {'off' if not step.get('on', True) else str(step.get('brightness', 80)) + '%'}"
    return {"lights_off": "lights off", "briefing": "your briefing"}.get(kind) or (
        f"{step['mode']} mode" if kind == "mode" else f"a {step['minutes']}-minute {kind}" if kind in ("focus", "timer")
        else f"play {step.get('query', 'music')}")


def _spoken_key(text: str) -> str:
    norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", str(text).lower())).strip()
    norm = re.sub(r"^(?:hey |ok |okay )?basil ", "", norm)
    norm = re.sub(r"^(?:run |start |engage |do )?(?:the )?", "", norm)
    return re.sub(r" protocol$", "", norm).strip()


class MyProtocols:
    def __init__(self, db: Any, clock: Any, home: Any = None, undo: Any = None, focus: Any = None,
                 reminders: Any = None, hooks: dict[str, Any] | None = None) -> None:
        self.db = db
        self.clock = clock
        self.home = home
        self.undo = undo
        self.focus = focus
        self.reminders = reminders
        self.hooks = hooks or {}

    def all(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict) and validate(v.get("steps") or [])} \
            if isinstance(data, dict) else {}

    def delete(self, name: str) -> bool:
        data = self.all()
        gone = data.pop(name.lower().strip(), None)
        self.db.set_setting(KEY, json.dumps(data))
        return gone is not None

    async def _rooms(self) -> list[str]:
        try:
            return list(((await self.home.get_state()) or {}).get("rooms", {}).keys()) if self.home else []
        except Exception:  # noqa: BLE001
            return []

    async def define(self, text: str) -> str | None:
        t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I).rstrip(".!")
        m = next((rx.match(t) for rx in _DEFINE if rx.match(t)), None)
        if not m:
            if re.match(r"^when i say\b", t, re.I) and UNSAFE.search(t):
                return ("I won't put unlocking, opening or disarming in a protocol: those always need you, every time. "
                        "Tell me the protocol without that part.")
            return None
        name, body = m.group("name").strip(), m.group("steps")
        if UNSAFE.search(body):
            return ("I won't put unlocking, opening or disarming in a protocol: those always need you, every time. "
                    "Tell me the protocol without that part.")
        rooms = await self._rooms()
        clauses = [c for c in _SPLIT.split(body) if c.strip()]
        steps, unknown = [], []
        for clause in clauses:
            step = parse_step(clause, rooms)
            (steps.append(step) if step else unknown.append(clause.strip()))
        if unknown:
            return (f"I didn't understand \"{unknown[0]}\", so I haven't saved \"{name}\". Steps can be lights, a house "
                    "mode, a timer, a focus block, your briefing or music.")
        data = self.all()
        data[name.lower()] = {"name": name, "steps": steps}
        self.db.set_setting(KEY, json.dumps(data))
        return f"Saved \"{name}\": {', '.join(describe(s) for s in steps)}. Say \"{name}\" to run it."

    def match(self, text: str) -> dict[str, Any] | None:
        # what's said and what was saved are trimmed the same way, or "start my day" never runs
        return {_spoken_key(name): proto for name, proto in self.all().items()}.get(_spoken_key(text))

    async def run(self, proto: dict[str, Any], source: str = "voice") -> str:
        steps = proto.get("steps") or []
        if not validate(steps):
            return f"\"{proto.get('name')}\" has a step I can't run safely, so I didn't run any of it."
        from ..protocols import Protocol, run as run_house

        house = [s for s in steps if s["do"] in ("light", "lights_off", "mode", "briefing")]
        before = await self.undo.snapshot() if self.undo is not None and house else None
        said: list[str] = []
        if house and self.home is not None:
            result = await run_house(Protocol(proto["name"].lower(), proto["name"], "spark", "", house),
                                     self.home, self.clock, source=source, hooks=self.hooks)
            said += result.get("done") or []
            if result.get("failed"):
                said.append("couldn't do: " + "; ".join(result["failed"]))
            if before is not None:
                await self.undo.record_house(f"{proto['name']} protocol", before, source=source)
        for s in steps:
            if s["do"] == "focus" and self.focus is not None:
                await self.focus.start(int(s["minutes"]), proto["name"])
                said.append(f"focus for {s['minutes']} minutes")
            elif s["do"] == "timer" and self.reminders is not None:
                self.reminders.add(f"{proto['name']} timer", self.clock.now() + timedelta(minutes=int(s["minutes"])),
                                   kind="timer")
                said.append(f"a {s['minutes']}-minute timer")
            elif s["do"] == "music":
                said.append(f"no music player connected yet for \"{s.get('query', 'music')}\"")
        return f"{proto['name']}: " + (", ".join(said) if said else "nothing to do") + "."
