"""Senses at work: keeps the history while it's on, looks for a habit once an hour, offers at most one a week, and
watches for rules the person keeps undoing.

Nothing is watched, kept or worked out while it's off, and it starts off. Everything offered is a finished rule of the
automations engine with its evidence and a dry run; only the person's press on the card saves it and switches it on.
A no is remembered for good.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import sys
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping

from ..automations import dryrun, logic
from ..automations.engine import NotFound
from ..automations.rule import WEEKDAYS, WEEKEND, Refused, resolve_rooms, validate
from . import finder
from .history import KEEP_DAYS, PRETEND, History, maker, read
from .rooms import RoomSense

log = logging.getLogger(__name__)

WEEK = 7 * 86400
OFFER_HOURS = range(9, 20)  # never at night
DRY_DAYS = 7
ANSWERS = ("yes", "no", "mine")  # mine: the person likes doing it themselves
IDLE_MIN = 10  # no key or mouse this long: the PC is idle
LOST_S = 300  # a heartbeat older than this means the app was off in between
ECHO_S = 20  # Home Assistant reports a change the app asked for within this long, without saying who asked
UNDO_S = 600
UNDO_OF, UNDO_MIN = 5, 3  # 3 of the last 5 runs taken back
KEEPS = (f"Motion, doors, lights and plugs, this PC in use or idle, and the phone home or away: each change and its "
         f"time, for {KEEP_DAYS} days, on this PC only. Never locks, the garage, the alarm or cameras, and never who.")


def pc_idle_minutes() -> float | None:
    """Minutes since the last key press or mouse move on this PC, or None where Windows can't say."""
    if sys.platform != "win32":
        return None  # shortcut: PC in use or idle is Windows only, add the Mac's own call when the Mac app needs it

    class Info(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]

    info = Info(ctypes.sizeof(Info), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return float((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) / 60000


class Senses:
    def __init__(self, db: Any, bus: Any, clock: Any, home: Any, notifier: Any, auto: Any,
                 presence: Callable[[], str], *, guests: Callable[[], bool] = lambda: False,
                 calendar: Callable[[], bool] = lambda: False, station: Callable[[], tuple[str, float] | None] = lambda: None,
                 idle: Callable[[], float | None] = pc_idle_minutes) -> None:
        from ..cos.checkins import in_quiet_hours

        self.db, self.bus, self.clock, self.home, self.notifier, self.auto = db, bus, clock, home, notifier, auto
        self.presence, self.guests, self.calendar, self.station, self.idle = presence, guests, calendar, station, idle
        self.history = History(db)
        self.rooms = RoomSense(clock.now, lambda t: in_quiet_hours(
            t, str(notifier.quiet_start or "22:00"), str(notifier.quiet_end or "08:00")))
        self._unsubs: list[Callable[[], None]] = []
        self._task: asyncio.Task[Any] | None = None
        self._dark_since: float | None = None  # nothing recorded since then: house unreachable, or guests are over
        self._link = True
        self._looked = 0.0
        self._answering = asyncio.Lock()

    # ------------------------------------------------------------------ what it remembers besides the events
    def _get(self, key: str, default: Any) -> Any:
        try:
            return json.loads(self.db.get_setting(f"senses.{key}") or "null") or default
        except ValueError:
            return default

    def _set(self, key: str, value: Any) -> None:
        self.db.set_setting(f"senses.{key}", json.dumps(value))

    @property
    def on(self) -> bool:
        return bool(self._get("on", False))

    def _now(self) -> float:
        return float(self.clock.now().timestamp())

    async def turn(self, on: bool) -> None:
        self._set("on", on)
        if on:
            await self.start()
        else:
            await self.stop()
        await self.changed()

    async def changed(self) -> None:
        await self.bus.publish("senses.changed", {"on": self.on})

    def wipe(self) -> int:
        """The delete button: every kept event and the open offer. What the person said no to stays, as a no."""
        count = self.history.kept()["events"]
        with self.db.transaction():
            self.db.execute("DELETE FROM sense_events")
        self.history._last.clear()
        self._set("offer", None)
        self.rooms.clear()
        return int(count)

    # ------------------------------------------------------------------ watching
    async def start(self) -> None:
        if not self.on or self._task is not None:
            return
        now = self._now()
        beat = float(self._get("beat", 0))
        if beat and now - beat > LOST_S:
            self.history.gap(beat, now)
        self._set("beat", now)
        await self._seed()
        self._unsubs = [self.bus.subscribe("device.changed", self.on_device),
                        self.bus.subscribe("device.link", self.on_link),
                        self.bus.subscribe("presence.changed", self.on_presence)]
        self._task = asyncio.get_running_loop().create_task(self._loop(), name="senses")

    async def _seed(self) -> None:
        """How things are now, so the first change after a start or a gap is seen as one."""
        now = self._now()
        try:
            house = await self.home.get_state()
        except Exception:  # noqa: BLE001 - an unreachable house reports itself when it's back
            house = {}
        self._link = house.get("connected") is not False
        for room, item in (house.get("rooms") or {}).items() if self._link else ():
            for kind in ("light", "motion"):
                state = logic.device_state(kind, room, house)
                if state:
                    self.history.add(now, kind, room, state)
                if kind == "light" and state and not item.get("no_light"):
                    self.rooms.light_is(room, state == "on")
        self.rooms.mode = str(house.get("mode") or "")
        for kind, part in (("door", "doors"), ("switch", "switches")):
            for key, item in (house.get(part) or {}).items():
                seen = read({"kind": kind, "id": key, "state": item})
                if seen:
                    self.history.add(now, *seen)
        await self.on_presence({"state": self.presence()})

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.rooms.clear()

    def _paused(self) -> bool:
        """Guests aren't watched, and an unreachable house says nothing true. The stretch is written as a gap."""
        dark = not self._link or bool(self.guests())
        if dark and self._dark_since is None:
            self._dark_since = self._now()
        elif not dark and self._dark_since is not None:
            self.history.gap(self._dark_since, self._now())
            self._dark_since = None
            self.bus.spawn(self._seed(), name="senses-seed")
        return dark

    def _by(self, source: str, kind: str, key: str) -> str:
        """Who made a change. Home Assistant sends back the app's own commands as if the house had made them."""
        asked = getattr(self.home, "asked_by", {}).get((kind, key))
        if source == "home_assistant" and asked and time.monotonic() - asked[1] < ECHO_S:
            source = asked[0]
        return maker(source)

    async def on_device(self, event: Any) -> None:
        data = getattr(event, "data", event)
        source = str(data.get("source") or "")
        if data.get("kind") in ("mode", "house_mode", "house"):
            self.rooms.mode = str((data.get("state") or {}).get("mode") or self.rooms.mode)
        seen = read(data)
        if seen is None or source in PRETEND or self._paused():
            return
        kind, key, state = seen
        by = self._by(source, kind, key) if kind in ("light", "switch") else ""
        if self.history.add(self._now(), kind, key, state, by):
            self.rooms.event(kind, key, state, by)

    async def on_link(self, event: Any) -> None:
        self._link = bool(getattr(event, "data", event).get("connected", True))
        self._paused()

    async def on_presence(self, event: Any) -> None:
        state = str(getattr(event, "data", event).get("state") or "")
        if self._paused():
            return
        seen = state if state in ("home", "away") else "lost"
        if self.history.add(self._now(), "presence", "house", seen):
            self.rooms.event("presence", "house", seen, "")

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("senses tick failed")
            await asyncio.sleep(60)

    async def tick(self) -> None:
        now = self._now()
        self._set("beat", now)
        self._paused()
        self._listen()
        idle = self.idle()
        if idle is not None:
            active = idle < IDLE_MIN
            if active != self.rooms.pc_active or not self.history._last.get(("pc", "pc")):
                self.rooms.pc_active = active
                await self.bus.publish("device.changed", {"kind": "pc", "id": "pc", "state": {"active": active},
                                                          "source": "pc"})
        if now - self._looked >= 3600:
            self._looked = now
            self.history.prune(now)
            await self.look()

    # ------------------------------------------------------------------ the room, for other parts of the app
    def _listen(self) -> None:
        last = self.station()  # (room, seconds ago) of the last voice heard
        if last:
            self.rooms.heard(*last)

    def room_now(self) -> dict[str, Any]:
        """See ``rooms``. Nothing is known while senses is off."""
        self._listen()
        return self.rooms.room() if self.on else {"room": None, "sure": "unknown", "confidence": 0.0, "why": "",
                                                  "asleep": False, "since": None}

    def asleep(self) -> bool:
        self._listen()
        return self.on and self.rooms.asleep()

    def speak_room(self, speakers: Any) -> str | None:
        """The one room to speak in, when there's a good idea of it and it has a speaker; None: the usual places."""
        at = self.room_now()
        return at["room"] if at["confidence"] >= 0.55 and at["room"] in speakers else None

    # ------------------------------------------------------------------ the offer
    def _due(self) -> bool:
        now = self.clock.now()
        return (self.on and now.hour in OFFER_HOURS and not self._get("offer", None)
                and now.timestamp() - float(self._get("offered_at", 0)) >= WEEK and not self.guests()
                and not self.asleep() and not self.notifier.quiet() and self.presence() != "away")

    async def look(self) -> dict[str, Any] | None:
        """One look for a habit worth offering. At most one offer a week, in the daytime, and never one already answered."""
        offer = self._get("offer", None)
        if offer and self._now() - offer["at"] >= WEEK:  # left unanswered a week: it isn't asked again
            self._answered(offer, "unanswered")
        if not self._due():
            return None
        now, rooms = self.clock.now(), await self.auto.rooms()
        events = self.history.since(now.timestamp() - KEEP_DAYS * 86400)
        found = await asyncio.to_thread(finder.find, events, now, lat=self.auto.lat, lon=self.auto.lon, rooms=rooms,
                                        calendar=self.calendar())
        for habit in found:
            one = habit.out()
            if any(mine(one, p) or finder.same(one, p) and (p["answer"] == "no" or not finder.moved(
                    one, p, events, now, lat=self.auto.lat, lon=self.auto.lon)) for p in finder.standing(self._get("past", []), one)) \
                    or self._already(one, rooms):
                continue  # asked before, unless it moved for good and wasn't a no
            offer = {**one, "at": now.timestamp(),
                     "dry": await asyncio.to_thread(self._dry, one, events, now, rooms)}
            if not offer["dry"]["ran"]:
                continue  # the rule as written would have done nothing last week: it isn't the habit
            self._set("offer", offer)
            self._set("offered_at", now.timestamp())
            await self.changed()
            await self.notifier.notify("senses", f"{one['says']} {one['ask']}", speak=False)
            return offer
        return None

    def _already(self, one: Mapping[str, Any], rooms: Mapping[str, str]) -> bool:
        """The person has a rule that starts from the same thing and does it already."""
        rule = resolve_rooms(one["rule"], dict(rooms))
        return any(r["rule"].get("trigger", {}).get("type") == rule["trigger"]["type"]
                   and r["rule"]["trigger"].get("id") == rule["trigger"].get("id")
                   and any(a in r["rule"].get("actions", []) for a in rule["actions"]) for r in self.auto.all(dict(rooms)))

    def _dry(self, one: Mapping[str, Any], events: list[dict[str, Any]], now: datetime, rooms: Mapping[str, str]
             ) -> dict[str, Any]:
        """The offered rule over the past week, from this history. What starts from someone coming or going is shown
        as a count only: its days and times would tell one person another's movements."""
        quiet = (str(self.notifier.quiet_start or "22:00"), str(self.notifier.quiet_end or "08:00"))
        out = dryrun.run(validate(one["rule"]), as_rule_events(events), now, lat=self.auto.lat, lon=self.auto.lon,
                         rooms=dict(rooms), quiet=quiet, days=DRY_DAYS)
        rows = [] if one["private"] else [{"at": r["at"], "why": r["why"]} for r in out["rows"] if r["ran"]][-10:]
        return {"ran": out["ran"], "days": out["days"], "note": out["note"], "rows": rows}

    def _answered(self, offer: Mapping[str, Any], answer: str) -> None:
        kept = {k: offer[k] for k in ("rule", "center")}
        self._set("past", [*self._get("past", []), {**kept, "answer": answer}])
        self._set("offer", None)

    async def answer(self, choice: str) -> dict[str, Any] | None:
        """The person's press on the card: yes saves exactly the rule that was shown, with its dry run, and turns it on;
        no is never asked again; mine (the person likes doing it) is never asked again for that light at all."""
        if choice not in ANSWERS:
            raise ValueError("Answer yes, no or mine.")
        yes = choice == "yes"
        async with self._answering:  # a double tap makes one rule
            offer = self._get("offer", None)
            if not offer:
                raise NotFound("offer")
            item = await self.take(offer) if yes else None
            self._answered(offer, choice)
        await self.changed()
        return item

    async def take(self, offer: Mapping[str, Any]) -> dict[str, Any]:
        item = await self.auto.save(offer["rule"], offer["says"])
        self.auto.mark_checked(item["id"], item["rule"])
        item = self.auto.switch(item["id"], True)
        self._set("rules", [*self._get("rules", []), item["id"]])
        await self.bus.publish("automations.changed", {"id": item["id"]})
        return dict(item)

    # ------------------------------------------------------------------ rules that keep being undone
    def undone(self) -> list[dict[str, Any]]:
        """Rules whose light the person put back within ten minutes, 3 of the last 5 times, each with what could change."""
        out = []
        asked = self._get("asked", {})
        for rule_id, rule in self.auto.active():
            does = {a["room"]: "on" if a.get("on", True) else "off" for a in rule["actions"] if a["type"] == "light"}
            runs = [r for r in self.auto.history(rule_id, 40) if r["outcome"] == "ran"][:UNDO_OF]
            if not does or len(runs) < UNDO_MIN or float(asked.get(rule_id, 0)) > runs[0]["at"] - 1:
                continue
            marks = [(datetime.fromtimestamp(r["at"], self.clock.now().tzinfo), self._put_back(r["at"], does)) for r in runs]
            count = sum(back for _, back in marks)
            if count >= UNDO_MIN:
                better = adjusted(rule, marks)
                out.append({"id": rule_id, "text": self.auto.get(rule_id)["text"], "undone": count, "of": len(runs),
                            "adjust": better[1] if better else ""})
        return out

    def _put_back(self, at: float, does: Mapping[str, str]) -> bool:
        rows = self.db.query("SELECT key, state FROM sense_events WHERE kind='light' AND by IN ('person', 'undo') "
                             "AND at>? AND at<=?", (at, at + UNDO_S))
        return any(r["key"] in does and r["state"] != does[r["key"]] for r in rows)

    async def settle(self, rule_id: str, choice: str) -> dict[str, Any]:
        """The person's answer about a rule that keeps being undone: adjust it, stop it, or leave it."""
        if rule_id not in {u["id"] for u in self.undone()}:
            raise NotFound(rule_id)
        item = self.auto.get(rule_id)
        if choice == "stop":
            item = self.auto.switch(rule_id, False)
        elif choice == "adjust":
            does = {a["room"]: "on" if a.get("on", True) else "off" for a in item["rule"]["actions"] if a["type"] == "light"}
            runs = [r for r in self.auto.history(rule_id, 40) if r["outcome"] == "ran"][:UNDO_OF]
            better = adjusted(item["rule"], [(datetime.fromtimestamp(r["at"], self.clock.now().tzinfo),
                                              self._put_back(r["at"], does)) for r in runs])
            if better is None:
                raise Refused("There's no pattern in when it gets undone, so there's nothing to adjust.")
            item = await self.auto.save(better[0], "", rule_id)
            self.auto.mark_checked(rule_id, item["rule"])
            item = self.auto.switch(rule_id, True)
        self._set("asked", {**self._get("asked", {}), rule_id: self._now()})
        await self.bus.publish("automations.changed", {"id": rule_id})
        await self.changed()
        return dict(item)

    # ------------------------------------------------------------------ the card
    def page(self) -> dict[str, Any]:
        kept = self.history.kept()
        guests = bool(self.guests())
        offer = None if guests else self._get("offer", None)
        mine = []
        for rule_id in self._get("rules", []):
            try:
                item = self.auto.get(rule_id)
            except NotFound:
                continue  # removed on the House rules card
            mine.append({"id": rule_id, "text": item["text"], "on": item["on"]})
        left = max(0, finder.MIN_DAYS - kept["days"])
        return {"on": self.on, "keeps": KEEPS, "keep_days": KEEP_DAYS, "events": kept["events"], "days": kept["days"],
                "days_left": int(-(-left // 1)), "offer": offer, "undone": [] if guests else self.undone(),
                "rules": mine, "asleep": self.asleep()}


def mine(one: Mapping[str, Any], past: Mapping[str, Any]) -> bool:
    """An offer that would do a light the person said they like doing themselves, whatever starts it."""
    if past.get("answer") != "mine":
        return False
    lights = [(a["room"], a.get("on", True)) for a in past["rule"]["actions"] if a["type"] == "light"]
    return any((a["room"], a.get("on", True)) in lights for a in one["rule"]["actions"] if a["type"] == "light")


def as_rule_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """History rows the way the dry run reads them."""
    out: list[dict[str, Any]] = []
    before = ""
    for e in events:
        if e["kind"] == "gap" or e["state"] == "lost":
            continue
        if e["kind"] == "presence":
            out.append({"at": e["at"], "event": "presence", "state": e["state"], "previous": before})
            before = e["state"]
            continue
        out.append({"at": e["at"], "event": "device", "kind": finder.RULE_KIND[e["kind"]], "id": e["key"],
                    "state": e["state"], "source": ""})
    return out


def adjusted(rule: Mapping[str, Any], marks: list[tuple[datetime, bool]]) -> tuple[dict[str, Any], str] | None:
    """A narrower rule when the undone runs have something in common the kept ones don't: (rule, what changes)."""
    bad, good = [t for t, back in marks if back], [t for t, back in marks if not back]
    if not bad or not good:
        return None

    def narrowed(extra: dict[str, Any]) -> dict[str, Any]:
        conds = [c for c in rule["conditions"] if c["type"] != extra["type"]]
        return validate({**rule, "conditions": [*conds, extra]})

    for keep, drop, words in ((WEEKDAYS, WEEKEND, "weekdays"), (WEEKEND, WEEKDAYS, "weekends")):
        if all(t.weekday() in keep for t in good) and all(t.weekday() in drop for t in bad):
            return narrowed({"type": "days", "days": list(keep)}), f"Only on {words}"
    if rule["trigger"]["type"] in ("time", "sun"):
        return None

    def minute(t: datetime) -> int:
        return t.hour * 60 + t.minute

    lo, hi = min(map(minute, good)), max(map(minute, good))
    if all(minute(t) < lo - 10 or minute(t) > hi + 10 for t in bad):
        start, end = datetime(2026, 1, 1) + timedelta(minutes=lo - 10), datetime(2026, 1, 1) + timedelta(minutes=hi + 10)
        was = next((c for c in rule["conditions"] if c["type"] == "between"), None)
        if was is None or was["start"] < was["end"]:  # a window over midnight is left alone
            return narrowed({"type": "between", "start": f"{start:%H:%M}", "end": f"{end:%H:%M}"}), \
                f"Only between {start:%I:%M %p} and {end:%I:%M %p}".replace(" 0", " ")
    return None
