"""Instant commands: the everyday things the user says most, answered in code in well under 300 ms, no model call.

Pattern from the 2026 local voice assistants (Home Assistant's "prefer handling commands locally"): a strict
sentence matcher runs before the LLM; only what it doesn't recognise goes to the model. The matchers here are
deliberately tight (whole-sentence patterns), so a real question that happens to contain "timer" or "lights"
still reaches the brain.

Covered: the time, the date, timers (set, how long left, cancel), "remind me in/at … to …", "add … to my
tasks", lights on/off/dim by room or everywhere, and the thermostat. Anything that changes something only runs
for a person (chat, voice, HUD), lands in the undo journal, and never touches a lock, an alarm or the garage.
While no house is connected the light and thermostat commands say so plainly instead of pretending.
Hits are counted per command (``instant.hits``) so Basil → Systems can show what the fast path saves.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import timedelta
from typing import Any

from ..hal.offline import HouseOffline, NotResponding, not_responding
from ..memory.store import light_action
from ..tools.reminders import parse_duration, parse_when

log = logging.getLogger(__name__)

HITS_KEY = "instant.hits"
_LEAD = r"^(?:hey |ok |okay )?(?:basil[, ]+)?(?:please |can you |could you |would you )?"
_TAIL = r"(?: please| basil| thanks| thank you)*[.!?]*$"


def _norm(text: str) -> str:
    """Whitespace and the "Basil, please …" wrapper gone; the user's capitals kept ("email Dana" stays "Dana")."""
    from ..timewords import normalize_times

    t = normalize_times(" ".join(str(text or "").replace("’", "'").split()))  # "330 pm" is 3:30 PM (Dec 7)
    t = re.sub(_LEAD, "", t, flags=re.I)
    return re.sub(_TAIL, "", t, flags=re.I).strip(" ,.!?")


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


def _hm(moment: Any) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def _span(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if sec and not h:
        parts.append(f"{sec} second{'s' if sec != 1 else ''}")
    return " ".join(parts) or "0 seconds"


_TIME = _rx(r"^(?:what(?:'s| is) the time|what time is it(?: now| right now)?|time(?: check)?|got the time)$")
_DATE = _rx(r"^(?:what(?:'s| is) (?:the date|today's date|the day)(?: today)?|what day is (?:it|today)"
                   r"|what's today|today's date|what is today)$")
_DUR = r"(?P<dur>(?:\d+(?:\.\d+)?|an?|half an)\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)(?:\s+and a half)?" \
       r"(?:\s*(?:and\s*)?\d+\s*(?:seconds?|secs?|minutes?|mins?))?)"
_TIMER_SET = [
    _rx(r"^(?:set|start) (?:a |an |the )?timer (?:for )?" + _DUR + r"(?: (?:for|called|named) (?:the )?(?P<label>[\w' -]{1,40}))?$"),
    _rx(r"^(?:set |start )?(?:a |an )?" + _DUR + r" (?:(?P<label>[\w'-]{1,20}) )?timer$"),
    _rx(r"^timer (?:for )?" + _DUR + r"$"),
]
_TIMER_LEFT = _rx(r"^(?:how (?:much time|long) (?:is )?(?:left|remaining)(?: on (?:the|my) timers?)?"
                         r"|how's (?:the|my) timer(?: doing)?|timer status|time left(?: on (?:the|my) timer)?)$")
_TIMER_CANCEL = _rx(r"^(?:cancel|stop|kill|clear) (?:the |my |that )?(?P<all>all (?:the |my )?)?timers?$")
_REMIND_IN = r"in (?=(?:\d+(?:\.\d+)?|an?|half(?: an)?)\s*(?:s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)(?![a-z]))"
_REMIND_AT = r"at (?=\d|noon|midnight|midday)"  # "turn in my essay", "look at the budget" hold no time
_REMIND = [
    _rx(r"^remind me (?P<when>" + _REMIND_IN + r"[\w .]+?|" + _REMIND_AT + r"[\w:. ]+?"
               r"|tomorrow(?: at [\w:. ]+?)?|tonight(?: at [\w:. ]+?)?) (?:to |that |about )(?P<what>.{2,160})$"),
    _rx(r"^remind me (?:to |that |about )(?P<what>.{2,160}?) (?P<when>" + _REMIND_IN + r"[\w .]+|"
               + _REMIND_AT + r"[\w:. ]+|tomorrow(?: at [\w:. ]+)?|tonight(?: at [\w:. ]+)?)$"),
]
_TASK = [
    _rx(r"^add (?P<what>.{2,140}?) to (?:my |the )?(?:task list|tasks|to-?do(?: list)?|todo list|task board|list)$"),
    # "task manager is frozen" adds nothing: it takes "add/new/make a" or a colon
    _rx(r"^(?:(?:add (?:a )?|new |make a )(?:task|to-?do)[:,]? |(?:task|to-?do)\s*[:,] ?)(?P<what>.{2,140})$"),
]
_LIGHTS = [
    _rx(r"^(?:turn|switch|flip) (?P<on>on|off) (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{2,30}?) )?lights?"
               r"(?: in (?:the )?(?P<room2>[a-z ]{2,30}))?$"),
    _rx(r"^(?:turn|switch|flip) (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{2,30}?) )?lights? (?P<on>on|off)"
               r"(?: in (?:the )?(?P<room2>[a-z ]{2,30}))?$"),
    _rx(r"^(?:(?P<room1>[a-z ]{2,30}?) )?lights? (?P<on>on|off)(?: in (?:the )?(?P<room2>[a-z ]{2,30}))?$"),
    _rx(r"^(?:dim|set|turn) (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{2,30}?) )?lights?(?: in (?:the )?"
               r"(?P<room2>[a-z ]{2,30}?))? (?:to |down to |up to )?(?P<pct>\d{1,3}) ?(?:%|percent)$"),
]
# "are the lights on", "kitchen lights on?" and "lights off in ten minutes" are not commands to switch now
_ASKING = _rx(r"^(?:are|is|am|was|were|did|do|does|have|has|any|which|what|how|why|when|who)\b")
_COMMAND = _rx(r"^(?:turn|switch|flip|dim|set)\b")
_LATER = _rx(r"\b(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|a bit|a while|a moment)\b")
_THERMO = _rx(r"^(?:set|turn|put) (?:the )?(?:heat|heating|thermostat|temperature|temp|ac|air)(?: up| down)?"
                     r" (?:to )?(?P<deg>\d{2})(?: degrees)?$")
_EVERYWHERE = {"", "all", "all the", "every", "house", "whole house", "the house", "everywhere"}


class Instant:
    def __init__(self, clock: Any, db: Any = None, reminders: Any = None, board: Any = None, home: Any = None,
                 undo: Any = None, mode_fn: Any = None) -> None:
        """``mode_fn`` returns the house mode: "off" (no house yet), "simulator" or "live"."""
        self.clock, self.db, self.reminders, self.board, self.home, self.undo = clock, db, reminders, board, home, undo
        self.mode_fn = mode_fn
        self.memory: Any = None  # set by the app; the house action log
        self.last_ms = 0.0
        # more instant answers from other parts of Basil (Bluetooth, Spotify): async (text, person) -> (reply, name) | None
        self.extras: list[Any] = []

    # ------------------------------------------------------------------ bookkeeping
    def _hit(self, name: str) -> None:
        if self.db is None:
            return
        try:
            hits = json.loads(self.db.get_setting(HITS_KEY, "{}") or "{}")
            hits = hits if isinstance(hits, dict) else {}
            hits[name] = int(hits.get(name, 0)) + 1
            self.db.set_setting(HITS_KEY, json.dumps(hits))
        except Exception:  # noqa: BLE001 - counting never blocks the answer
            log.debug("instant hit not counted", exc_info=True)

    def stats(self) -> dict[str, Any]:
        try:
            hits = json.loads(self.db.get_setting(HITS_KEY, "{}") or "{}") if self.db is not None else {}
        except ValueError:
            hits = {}
        hits = hits if isinstance(hits, dict) else {}
        return {"hits": hits, "total": sum(int(v) for v in hits.values()), "last_ms": round(self.last_ms, 1)}

    def _mode(self) -> str:
        try:
            return str(self.mode_fn()) if self.mode_fn is not None else "live"
        except Exception:  # noqa: BLE001
            return "live"

    def _tail(self) -> str:
        return " (That's the simulator; Home Assistant isn't connected yet.)" if self._mode() == "simulator" else ""

    # ------------------------------------------------------------------ entry point
    async def answer(self, text: str, person: bool) -> str | None:
        t0 = time.perf_counter()
        t = _norm(text)
        if not t or len(t) > 200:
            return None
        try:
            said = await self._route(t, person, asked=str(text).rstrip().endswith("?"))
        except HouseOffline as exc:  # Home Assistant away: say so; a house note's first sentence is the plain part
            said = (str(exc).split(". There are no ")[0].rstrip(".") + ".", "error")
        except ValueError as exc:  # a time we couldn't read: say so instead of guessing
            said = (f"I couldn't pin down when that is ({exc}). Try \"in 20 minutes\" or \"at 6 PM\".", "error")
        if said is None:
            return None
        reply, name = said
        self.last_ms = (time.perf_counter() - t0) * 1000
        self._hit(name)
        return reply

    async def _route(self, t: str, person: bool, asked: bool = False) -> tuple[str, str] | None:
        now = self.clock.now()
        if _TIME.match(t):
            return f"It's {_hm(now)}.", "time"
        if _DATE.match(t):
            return f"{now.strftime('%A, %B')} {now.day}.", "date"
        if self.reminders is not None:
            if _TIMER_LEFT.match(t):
                return self._timers_left(), "timer_left"
            m = _TIMER_CANCEL.match(t)
            if m and person:
                return await self._cancel_timers(bool(m.group("all"))), "timer_cancel"
            for rx in _TIMER_SET:
                m = rx.match(t)
                if m and person:
                    return await self._set_timer(m.group("dur").lower(),
                                                 (m.groupdict().get("label") or "").strip()), "timer"
            for rx in _REMIND:
                m = rx.match(t)
                if m and person:
                    return await self._remind(m.group("what"), m.group("when")), "reminder"
        if self.board is not None and person:
            for rx in _TASK:
                m = rx.match(t)
                if m:
                    return await self._task(m.group("what")), "task"
        if self.home is not None and person:
            for rx in _LIGHTS:
                m = rx.match(t)
                if m:
                    room = (m.groupdict().get("room1") or m.groupdict().get("room2") or "").strip().lower()
                    pct = m.groupdict().get("pct")
                    on = (m.groupdict().get("on") or "on").lower() == "on"
                    if _ASKING.match(t) or (asked and not _COMMAND.match(t)) \
                            or _LATER.search(f"{m.group('room1') or ''} {m.group('room2') or ''}"):
                        return None  # the model answers the question or sets up the delay
                    return await self._lights(room, on if pct is None else int(pct) > 0,
                                              None if pct is None else min(100, int(pct))), "lights"
            m = _THERMO.match(t)
            if m:
                return await self._thermostat(int(m.group("deg"))), "thermostat"
        for extra in self.extras:
            try:
                said = await extra(t, person)
            except Exception:  # noqa: BLE001 - one module's trouble never blocks the brain
                log.debug("instant extra failed", exc_info=True)
                continue
            if said:
                return said
        return None

    # ------------------------------------------------------------------ timers and reminders
    async def _set_timer(self, dur: str, label: str) -> str:
        d = re.sub(r"\band a half\b", "", dur)
        seconds = parse_duration(d)
        if seconds is not None and "and a half" in dur:
            unit = 3600 if re.search(r"hours?|hrs?", dur) else 60
            seconds += unit / 2
        if not seconds or seconds <= 0 or seconds > 24 * 3600:
            raise ValueError(f"'{dur}' isn't a timer length")
        due = self.clock.now() + timedelta(seconds=seconds)
        name = label[:1].upper() + label[1:] + " timer" if label else "Timer"
        row = self.reminders.add(name, due, kind="timer")
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"timer: {row['text']}", {"id": row["id"], "what": "timer"},
                                   source="voice")
        return f"{name}: {_span(seconds)}, done at {_hm(due)}."

    def _timers(self) -> list[dict[str, Any]]:
        return [r for r in self.reminders.list() if r.get("kind") == "timer"]

    def _timers_left(self) -> str:
        timers = self._timers()
        if not timers:
            return "No timers running."
        now = self.clock.now().timestamp()
        parts = [f"{r['text']}: {_span(r['due_at'] - now)} left" for r in timers[:3]]
        return "; ".join(parts) + "."

    async def _cancel_timers(self, every: bool) -> str:
        timers = self._timers()
        if not timers:
            return "No timers running."
        chosen = timers if every else [max(timers, key=lambda r: r["created_at"])]
        for r in chosen:
            if self.reminders.cancel(r["id"]) and self.undo is not None:
                await self.undo.record("reminder_restore", f"cancel timer: {r['text']}", {"id": r["id"]},
                                       source="voice")
        left = len(timers) - len(chosen)
        what = f"{len(chosen)} timers" if len(chosen) > 1 else chosen[0]["text"]
        return f"Cancelled {what}." + (f" {left} still running." if left else "")

    async def _remind(self, what: str, when: str) -> str:
        what = re.sub(r"^(?:to|that|about) ", "", what.strip()).rstrip(" .")
        row = self.reminders.add(what[:1].upper() + what[1:], when.strip())
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"reminder: {row['text']}", {"id": row["id"], "what": "reminder"},
                                   source="voice")
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        day = "" if due.date() == self.clock.now().date() else (
            " tomorrow" if due.date() == (self.clock.now() + timedelta(days=1)).date() else f" {due.strftime('%A')}")
        return f"I'll remind you{day} at {_hm(due)}: {row['text']}."

    async def alarm(self, when: str) -> str:
        """A bare time said out of the blue ("330 pm"): an alarm, set at once, that "undo" takes back (Dec 7)."""
        try:
            row = self.reminders.add("Alarm", when.strip())
        except ValueError as exc:
            return f"I couldn't set an alarm for {when} ({exc})."
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"alarm: {when}", {"id": row["id"], "what": "reminder"},
                                   source="voice")
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        day = "" if due.date() == self.clock.now().date() else (
            " tomorrow" if due.date() == (self.clock.now() + timedelta(days=1)).date() else f" {due.strftime('%A')}")
        self._hit("alarm")
        return f"Alarm set for {_hm(due)}{day}. Say undo to take it back."

    # ------------------------------------------------------------------ tasks
    async def _task(self, what: str) -> str:
        title = what.strip().rstrip(" .")
        title = title[:1].upper() + title[1:]
        await self.board.add(title)
        return f"Added to your tasks: {title}."

    # ------------------------------------------------------------------ the house
    async def _lights(self, room: str, on: bool, pct: int | None) -> str:
        if self._mode() == "off":
            return "The house isn't connected yet, so there are no lights to switch."
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        rooms: dict[str, Any] = state.get("rooms") or {}
        key = room.replace(" ", "_")
        if room in _EVERYWHERE or key in ("all", "all_the"):
            targets = list(rooms)
        else:
            targets = [r for r in rooms if r == key or str(rooms[r].get("name", "")).lower() == room
                       or r.replace("_", " ") == room]
            if not targets:
                return f"I don't know a room called {room}."
        lit = await self.home.light_ids()
        targets = [r for r in targets if r in lit]
        if not targets:
            every = room in _EVERYWHERE or key in ("all", "all_the")
            return "No lights are set up yet." if every else f"There's no light set up for {room}."
        before = await self.undo.snapshot() if self.undo is not None else None
        silent: list[str] = []
        for r in list(targets):
            try:
                await self.home.set_light(r, on=on, brightness=pct if on else None, source="voice")
            except NotResponding:  # one dead bulb never leaves the rest of the house as it was
                silent.append(r)
                targets.remove(r)
                continue
            if self.memory is not None:  # by hand: routines and the skill writer read this
                self.memory.log_action(f"light.{r}", light_action(on, pct), source="voice")
        if self.undo is not None and targets:
            await self.undo.record_house(f"lights {'on' if on else 'off'}", before, source="voice")
        if not targets:
            return not_responding(silent).strip()
        where = (", ".join(t.replace("_", " ") for t in targets) if len(targets) <= 3 else
                 f"{len(targets)} rooms" if silent else f"all {len(targets)} rooms")
        how = f"at {pct}%" if pct and on else ("on" if on else "off")
        return f"Lights {how}: {where}.{not_responding(silent)}{self._tail()}"

    async def _thermostat(self, deg: int) -> str:
        if self._mode() == "off":
            return "The house isn't connected yet, so there's no thermostat to set."
        if not 50 <= deg <= 85:
            return f"{deg} is outside what I'll set the thermostat to (50 to 85)."
        before = await self.undo.snapshot() if self.undo is not None else None
        await self.home.set_thermostat(target_f=float(deg), source="voice")
        if self.memory is not None:
            self.memory.log_action("thermostat", f"{deg}F", source="voice")
        if self.undo is not None:
            await self.undo.record_house(f"thermostat to {deg}", before, source="voice")
        return f"Thermostat set to {deg}.{self._tail()}"
