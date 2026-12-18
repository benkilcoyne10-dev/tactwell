"""Wake light on a simulated month (fixed seed), plus two people, a plug and the phrases.

Standard library only (unittest, sqlite), so it runs on a bare Python 3.11 too. Everything is made up: a pretend
Home Assistant, a pretend watch, a pretend calendar. The time zone is written out by hand (US Central), so it
needs no time zone database.
"""
from __future__ import annotations

import json
import random
import re
import tempfile
import unittest
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from basil.cos import wakelight as wl
from basil.cos.wakelight_run import ASK_KEY, HIST_KEY, KEY, WATCH_KEY, Device, WakeLight
from basil.db import Database

UTC = timezone.utc
HOUR = timedelta(hours=1)


def _first_sunday_on_or_after(dt: datetime) -> datetime:
    return dt + timedelta(days=(6 - dt.weekday()) % 7)


class Central(tzinfo):
    """US Central time, rules in force since 2007 (the Python docs' example, by hand)."""

    std = timedelta(hours=-6)

    def _range(self, year: int) -> tuple[datetime, datetime]:
        start = _first_sunday_on_or_after(datetime(year, 3, 8, 2))
        end = _first_sunday_on_or_after(datetime(year, 11, 1, 2))
        return start, end

    def dst(self, dt: datetime | None) -> timedelta:
        if dt is None:
            return timedelta(0)
        start, end = self._range(dt.year)
        naive = dt.replace(tzinfo=None)
        if start + HOUR <= naive < end - HOUR:
            return HOUR
        if end - HOUR <= naive < end:
            return timedelta(0) if dt.fold else HOUR
        if start <= naive < start + HOUR:
            return HOUR if dt.fold else timedelta(0)
        return timedelta(0)

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return self.std + self.dst(dt)

    def tzname(self, dt: datetime | None) -> str:
        return "CDT" if self.dst(dt) else "CST"

    def fromutc(self, dt: datetime) -> datetime:
        start, end = self._range(dt.year)
        start, end = start.replace(tzinfo=self), end.replace(tzinfo=self)
        std_time = dt + self.std
        dst_time = std_time + HOUR
        if end <= dst_time < end + HOUR:
            return std_time.replace(fold=1)
        if std_time < start or dst_time >= end:
            return std_time
        if start <= std_time < end - HOUR:
            return dst_time
        return std_time


TZ = Central()


def local(day: date, hh: int, mm: int = 0) -> datetime:
    return wl.local_at(day, time(hh, mm), TZ)


class FakeClock:
    def __init__(self, moment: datetime) -> None:
        self.t = moment.astimezone(TZ)

    def now(self) -> datetime:
        return self.t

    def set(self, moment: datetime) -> None:
        self.t = moment.astimezone(TZ)

    def step(self, seconds: float) -> None:  # through UTC, so a clock change is a real hour
        self.t = (self.t.astimezone(UTC) + timedelta(seconds=seconds)).astimezone(TZ)


class FakeHA:
    """A pretend Home Assistant: a few lights and plugs, a lock and a garage, and a record of every call."""

    mode = "live"

    def __init__(self) -> None:
        self.map = {"locks": {"front": "lock.placeholder_front"}, "garage": "cover.placeholder_garage",
                    "rooms": {"bedroom": {"light": "light.placeholder_bedroom_lamp"}}}
        self.states: dict[str, dict[str, Any]] = {
            "light.placeholder_bedroom_lamp": {"state": "off", "attributes": {
                "supported_color_modes": ["brightness"], "friendly_name": "Bedroom lamp"}},
            "light.placeholder_hall": {"state": "off", "attributes": {"supported_color_modes": ["color_temp"]}},
            "light.placeholder_onoff_bulb": {"state": "off", "attributes": {"supported_color_modes": ["onoff"]}},
            "switch.placeholder_plug": {"state": "off", "attributes": {}},
            "switch.placeholder_garage_relay": {"state": "off", "attributes": {}},
            "lock.placeholder_front": {"state": "locked", "attributes": {}},
            "cover.placeholder_garage": {"state": "closed", "attributes": {}},
        }
        self.calls: list[tuple[str, str, dict[str, Any], datetime | None]] = []
        self.house_mode = "home"
        self.clock: FakeClock | None = None
        self.fail_next = 0

    async def call_service(self, domain: str, service: str, data: dict[str, Any]) -> Any:
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("Home Assistant didn't answer")
        self.calls.append((domain, service, dict(data), self.clock.now() if self.clock else None))
        entity = data["entity_id"]
        st = self.states[entity]
        if service == "turn_on":
            st["state"] = "on"
            if "brightness_pct" in data:
                st["attributes"]["brightness"] = round(data["brightness_pct"] * 2.55)
        elif service == "turn_off":
            st["state"] = "off"
        return []

    async def get_state(self) -> dict[str, Any]:
        return {"mode": self.house_mode, "rooms": {}}

    def person_turns(self, entity: str, on: bool) -> None:  # someone at the wall switch, not the app
        self.states[entity]["state"] = "on" if on else "off"


class FakeCalendar:
    name = "test"

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return [e for e in self.items if start <= datetime.fromisoformat(e["start"]) < end]


async def no_sunrise(home: Any, day: date) -> dict[str, Any]:
    return {"available": False}


LAMP = "light.placeholder_bedroom_lamp"
BANNED = re.compile(r"light sleep|deep sleep|\bREM\b|healthy|medical|diagnos|recover|you need \d", re.I)


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "wake.db")
        self.home = FakeHA()
        self.clock = FakeClock(local(date(2026, 10, 19), 20))
        self.home.clock = self.clock
        self.calendar = FakeCalendar()
        self.away = False
        self.wake = WakeLight(self.db, self.clock, self.home, google=self.calendar, away=lambda: self.away,
                              sunrise=no_sunrise)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    async def turn_on(self, *profiles: dict[str, Any]) -> None:
        await self.wake.save({"on": True, "profiles": list(profiles)}, "chat")

    async def run_morning(self, day: date, start: tuple[int, int] = (4, 30), end: tuple[int, int] = (11, 30),
                          step: int = 60, hooks: dict[datetime, Any] | None = None) -> list[dict[str, Any]]:
        """Look every ``step`` seconds through one morning; ``hooks`` run when the clock reaches their time."""
        self.clock.set(local(day, *start))
        stop = local(day, *end)
        pending = sorted((hooks or {}).items(), key=lambda kv: kv[0])
        done: list[dict[str, Any]] = []
        while self.clock.now().astimezone(UTC) <= stop:
            while pending and pending[0][0] <= self.clock.now().astimezone(UTC):
                pending.pop(0)[1]()
            done.extend(await self.wake.tick())
            self.clock.step(step)
        return done

    def calls_on(self, day: date) -> list[tuple[str, str, dict[str, Any], datetime | None]]:
        return [c for c in self.home.calls if c[3] is not None and c[3].astimezone(TZ).date() == day]


def me(**extra: Any) -> dict[str, Any]:
    """Ari: with no bedroom movement on file, 11 PM plus 7 hours puts the wake-up at the window's 6:30 start."""
    return {"name": "Ari", "entity": LAMP, "window_start": "06:30", "window_end": "08:30", "sleep_hours": 7,
            **extra}


class OffByDefault(Base):
    async def test_a_fresh_install_switches_nothing_and_ignores_the_phrases(self) -> None:
        self.assertFalse(self.wake.on)
        self.assertEqual(self.wake.status()["on"], False)
        self.wake.note_motion("bedroom", local(date(2026, 10, 19), 22))
        self.assertEqual(await self.run_morning(date(2026, 10, 20)), [])
        self.assertEqual(self.home.calls, [])
        self.clock.set(local(date(2026, 10, 20), 21))
        for phrase in ("not tomorrow", "let me sleep until 8", "why did you wake me then?", "that was too early"):
            self.assertIsNone(await self.wake.answer(phrase, "voice"), phrase)
        self.assertIsNone(self.db.get_setting(ASK_KEY))


class OnlyItsOwnLight(Base):
    async def test_locks_garage_and_relays_are_never_choices_or_accepted(self) -> None:
        choices = {c["entity"] for c in await self.wake.choices()}
        self.assertIn(LAMP, choices)
        self.assertIn("switch.placeholder_plug", choices)
        for bad in ("lock.placeholder_front", "cover.placeholder_garage", "switch.placeholder_garage_relay"):
            self.assertNotIn(bad, choices)
            with self.assertRaises(ValueError):
                await self.wake.save({"on": True, "profiles": [me(entity=bad)]}, "chat")
        self.home.map["locks"]["side"] = "switch.placeholder_plug"  # a lock wired as a plain switch
        with self.assertRaises(PermissionError):
            await Device(self.home, "switch.placeholder_plug").on(100, False)
        with self.assertRaises(ValueError):
            await self.wake.save({"on": True, "profiles": [me(entity="light.not_in_this_house")]}, "chat")

    async def test_only_a_person_may_change_it(self) -> None:
        with self.assertRaises(PermissionError):
            await self.wake.save({"on": True, "profiles": [me()]}, "scheduler")
        await self.turn_on(me())
        self.clock.set(local(date(2026, 10, 19), 21))
        for source in ("scheduler", "autonomous", "skill", "unknown"):
            self.assertEqual(await self.wake.answer("not tomorrow", source), "Only you can change the wake light.")
        self.assertEqual(json.loads(self.db.get_setting(ASK_KEY, "{}")), {})


class Month(Base):
    """32 mornings, Oct 20 to Nov 20 2026, seed 2026: the clock goes back on Nov 1."""

    SEED = 2026

    async def asyncSetUp(self) -> None:
        await self.turn_on(me(sleep_hours=8))

    def night(self, rng: random.Random, day: date, bed: datetime, watch: bool, quiet_after: int = 95) -> datetime:
        """Evening movement up to ``bed``, then single movements spaced well apart. Returns when sleep began."""
        t = local(day - timedelta(days=1), 18, 30)
        while t < bed:  # around the house until 9 PM, then the bedroom until lights out
            room = rng.choice(["living_room", "kitchen"]) if t < local(day - timedelta(days=1), 21) else "bedroom"
            self.wake.note_motion(room, t)
            t += timedelta(minutes=rng.randint(4, 14))
        self.wake.note_motion("bedroom", bed)
        asleep = bed + timedelta(minutes=rng.randint(8, 20)) if watch else bed
        t = bed + timedelta(minutes=quiet_after + rng.randint(10, 40))
        while t < local(day, 4, 30):
            self.wake.note_motion("bedroom", t)  # one turn-over now and then: never two close together
            t += timedelta(minutes=rng.randint(70, 140))
        if watch:
            kept = json.loads(self.db.get_setting(WATCH_KEY, "{}") or "{}")
            kept[day.isoformat()] = asleep.astimezone(UTC).isoformat()
            self.db.set_setting(WATCH_KEY, json.dumps(kept))
        return asleep

    def expected(self, asleep: datetime, day: date, later: int, nights: list[float],
                 event: datetime | None = None) -> datetime:
        target = asleep + timedelta(hours=8)
        recent = [h for h in nights[:4]]
        short = sum(1 for h in recent if h < 7.25) if len(recent) >= 2 else 0
        target += timedelta(minutes={2: 15, 3: 30, 4: 30}.get(short, 0) + later)
        target = min(max(target, local(day, 6, 30) + timedelta(minutes=later)), local(day, 8, 30))
        if event is not None and event - HOUR < target:
            target = max(event - HOUR, local(day, 5, 30))
        return target

    async def test_simulated_month(self) -> None:
        rng = random.Random(self.SEED)
        first = date(2026, 10, 20)
        days = [first + timedelta(days=i) for i in range(32)]
        special = {
            date(2026, 10, 21): "short", date(2026, 10, 22): "short", date(2026, 10, 23): "short",
            date(2026, 10, 24): "after_short", date(2026, 10, 25): "away", date(2026, 10, 26): "up_kitchen",
            date(2026, 10, 27): "light_on", date(2026, 11, 1): "clock_change", date(2026, 11, 3): "restless",
            date(2026, 11, 5): "skip", date(2026, 11, 6): "until", date(2026, 11, 9): "event",
            date(2026, 11, 11): "no_watch", date(2026, 11, 12): "no_watch", date(2026, 11, 13): "switched_off",
            date(2026, 11, 16): "too_early", date(2026, 11, 17): "after_too_early",
        }
        later = 0
        slept: list[float] = []  # what the watch reported, newest first
        starts: dict[date, datetime] = {}
        for day in days:
            kind = special.get(day, "normal")
            watch = kind not in ("no_watch",)
            hooks: dict[datetime, Any] = {}
            if kind == "short":
                bed = local(day, 1, 30) + timedelta(minutes=rng.randint(0, 20))
            elif kind == "clock_change":
                bed = local(day - timedelta(days=1), 23, 50)
            elif kind == "restless":  # late enough that the wake time sits inside the window
                bed = local(day - timedelta(days=1), 23, 15)
            else:
                bed = local(day - timedelta(days=1), 22, 0) + timedelta(minutes=rng.randint(0, 150))
            asleep = self.night(rng, day, bed, watch)
            if kind == "clock_change":  # exactly midnight CDT, so 8 real hours ends at 7:00 CST
                asleep = local(day, 0, 0)
                kept = json.loads(self.db.get_setting(WATCH_KEY, "{}"))
                kept[day.isoformat()] = asleep.astimezone(UTC).isoformat()
                self.db.set_setting(WATCH_KEY, json.dumps(kept))
            event = None
            if kind == "event":
                event = local(day, 6, 45)
                self.calendar.items.append({"title": "Placeholder early meeting", "start": event.isoformat(),
                                             "end": (event + HOUR).isoformat()})
            want = self.expected(asleep, day, later, slept, event)
            if kind == "away":
                self.away = True
            if kind == "up_kitchen":
                hooks[local(day, 6, 5)] = lambda: self.wake.note_motion("kitchen", self.clock.now())
            if kind == "light_on":
                hooks[local(day, 6, 0)] = lambda: self.home.person_turns(LAMP, True)
            if kind == "restless":
                pair = (want - timedelta(minutes=21), want - timedelta(minutes=14))
                for t in pair:
                    hooks[t] = (lambda t=t: self.wake.note_motion("bedroom", t))
                want = pair[1]
            if kind == "skip":
                self.clock.set(local(day - timedelta(days=1), 21, 30))
                said = await self.wake.answer("not tomorrow", "voice")
                self.assertIn("no wake light", said)
                self.assertIn(day.strftime("%A"), said)
            if kind == "until":
                self.clock.set(local(day - timedelta(days=1), 21, 30))
                said = await self.wake.answer("let me sleep until 8", "voice")
                self.assertIn("8:00 AM", said)
                want = local(day, 8, 0)
            if kind == "switched_off":
                hooks[want + timedelta(minutes=4)] = lambda: self.home.person_turns(LAMP, False)

            done = await self.run_morning(day, hooks=hooks)
            calls = self.calls_on(day)
            self.away = False
            if kind == "light_on":
                self.home.person_turns(LAMP, False)

            if kind in ("away", "up_kitchen", "light_on", "skip"):
                self.assertEqual(calls, [], f"{day} {kind}: nothing may be switched")
                self.assertEqual([d["action"] for d in done], ["end"], kind)
                why = await self.wake.answer("why did you wake me then?", "voice")
                self.assertIn("didn't turn the light on", why)
                slept.insert(0, round((local(day, 7, 30) - asleep).total_seconds() / 3600, 2))
                self._health(day, slept[0])
                continue

            self.assertTrue(calls, f"{day} {kind}: the light should have come on")
            self.assertTrue(all(c[2]["entity_id"] == LAMP for c in calls), "only the chosen light")
            first_call, last_call = calls[0], calls[-1]
            started = first_call[3]
            starts[day] = started
            self.assertEqual(first_call[:2], ("light", "turn_on"))
            self.assertEqual(first_call[2]["brightness_pct"], 1)
            self.assertLess(abs((started - want).total_seconds()), 61, f"{day} {kind}: {started} vs {want}")
            levels = [c[2]["brightness_pct"] for c in calls if c[1] == "turn_on"]
            self.assertEqual(levels, sorted(levels), "brightness only goes up")
            self.assertLessEqual(len(set(c[3].astimezone(TZ).strftime("%H:%M") for c in calls if c[1] == "turn_on")),
                                 12, "a few minutes of brightening, not more")
            self.assertEqual([c[1] for c in calls].count("turn_off"), 0 if kind == "switched_off" else 1)
            if kind == "switched_off":
                self.assertLess(max(levels), 100)  # it stopped where the person stopped it
                self.assertEqual(done[-1]["reason"], "you switched the light off yourself, so I left it off")
            else:
                self.assertEqual(levels[-1], 100)
                self.assertEqual(last_call[1], "turn_off")
                on_for = (last_call[3] - started).total_seconds() / 60
                self.assertTrue(10 <= on_for <= 11, f"{day}: on {on_for} minutes")
            self.assertGreaterEqual(started.astimezone(TZ).time(), time(5, 30))
            self.assertLessEqual(started.astimezone(TZ).time(), time(8, 31) if kind != "until" else time(8, 1))

            self.clock.set(started + timedelta(minutes=40))
            why = await self.wake.answer("why did you wake me then?", "voice")
            self.assertIn(wl.clock(started, TZ), why)
            self.assertIn("doesn't track sleep stages or cycles", why)
            self.assertIsNone(BANNED.search(why), why)
            if kind == "clock_change":
                self.assertEqual(started.astimezone(TZ).strftime("%H:%M %Z"), "07:00 CST")
                self.assertEqual(started - asleep, timedelta(hours=8))  # real hours, not wall-clock ones
                self.assertIn("12:00 AM", why)
            if kind == "after_short":
                self.assertIn("short nights out of the last", why)
                self.assertIn("so I added 30 minutes", why)
            if kind == "restless":
                self.assertIn("you moved twice within 10 minutes", why)
            if kind == "until":
                self.assertIn("let you sleep until 8:00 AM", why)
            if kind == "event":
                self.assertIn("Placeholder early meeting is at 6:45 AM", why)
                self.assertEqual(started.astimezone(TZ).strftime("%H:%M"), "05:45")
            if kind == "no_watch":
                self.assertIn("motion sensor", why)
            elif kind not in ("until",):
                self.assertIn("Your watch reported you fell asleep", why)
            if kind == "too_early":
                said = await self.wake.answer("that was too early", "voice")
                self.assertIn("10 minutes later", said)
                self.assertIn("8:30 AM at the latest", said)
                later = 10
            if kind == "after_too_early":
                self.assertIn("too early, so it's 10 minutes later", why)
            slept.insert(0, round((started + timedelta(minutes=5) - asleep).total_seconds() / 3600, 2))
            self._health(day, slept[0])
        self.assertEqual(len(days), 32)
        self.assertGreaterEqual(len(starts), 25)
        self.assertTrue(all(c[2]["entity_id"] == LAMP for c in self.home.calls))
        hist = json.loads(self.db.get_setting(HIST_KEY))
        self.assertEqual(len({h["day"] for h in hist}), 32)

    def _health(self, day: date, hours: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO health_daily(date, sleep_hours, source) VALUES(?, ?, 'garmin')",
                        (day.isoformat(), hours))


class ClockChanges(Base):
    async def test_spring_forward_counts_real_hours(self) -> None:
        await self.turn_on(me(window_start="06:00", window_end="09:00", sleep_hours=8))
        day = date(2026, 3, 8)  # clocks go forward at 2 AM
        asleep = local(day - timedelta(days=1), 23, 0)
        self.db.set_setting(WATCH_KEY, json.dumps({day.isoformat(): asleep.astimezone(UTC).isoformat()}))
        await self.run_morning(day)
        started = self.home.calls[0][3]
        self.assertEqual(started.astimezone(TZ).strftime("%H:%M %Z"), "08:00 CDT")
        self.assertEqual(started - asleep, timedelta(hours=8))


class Plug(Base):
    async def test_a_plug_is_just_switched_on_then_off(self) -> None:
        await self.turn_on(me(entity="switch.placeholder_plug"))
        day = date(2026, 10, 21)
        self.wake.note_motion("bedroom", local(day - timedelta(days=1), 22, 30))
        await self.run_morning(day)
        self.assertEqual([(c[0], c[1], c[2]) for c in self.home.calls],
                         [("switch", "turn_on", {"entity_id": "switch.placeholder_plug"}),
                          ("switch", "turn_off", {"entity_id": "switch.placeholder_plug"})])
        self.assertEqual(self.home.calls[0][3].astimezone(TZ).strftime("%H:%M"), "06:30")

    async def test_a_bulb_that_cannot_dim_gets_a_plain_on(self) -> None:
        await self.turn_on(me(entity="light.placeholder_onoff_bulb"))
        await self.run_morning(date(2026, 10, 21))
        self.assertEqual([c[2] for c in self.home.calls if c[1] == "turn_on"],
                         [{"entity_id": "light.placeholder_onoff_bulb"}])


class Failures(Base):
    async def test_a_dropped_call_is_tried_again_and_a_restart_carries_on(self) -> None:
        await self.turn_on(me())
        day = date(2026, 10, 21)
        self.home.fail_next = 2
        await self.run_morning(day, end=(6, 40))
        first = self.home.calls[0][3].astimezone(TZ)
        self.assertEqual(first.strftime("%H:%M"), "06:32")  # two missed looks, then it went
        again = WakeLight(self.db, self.clock, self.home, google=self.calendar, sunrise=no_sunrise)
        self.wake = again  # a restart: a new runner, the same settings table
        self.clock.set(local(day, 6, 41))
        while self.clock.now() < local(day, 7, 30):
            await self.wake.tick()
            self.clock.step(60)
        offs = [c for c in self.home.calls if c[1] == "turn_off"]
        self.assertEqual(len(offs), 1)
        self.assertEqual(offs[0][3].astimezone(TZ).strftime("%H:%M"), "06:42")  # 06:32 plus 10 minutes
        self.assertEqual(len([c for c in self.home.calls if c[2].get("brightness_pct") == 1]), 1)


class TwoPeople(Base):
    def ari(self, **extra: Any) -> dict[str, Any]:
        return me(**extra)

    def sam(self, **extra: Any) -> dict[str, Any]:
        return {"name": "Sam", "entity": "light.placeholder_hall", "window_start": "07:30", "window_end": "08:30",
                "sleep_hours": 7.5, "watch": False, "calendar": False, "presence": False, **extra}

    async def test_each_on_their_own_light_and_time(self) -> None:
        await self.turn_on(self.ari(), self.sam())
        day = date(2026, 10, 21)
        self.wake.note_motion("bedroom", local(day - timedelta(days=1), 22, 0))
        hooks = {local(day, 6, 10): lambda: self.wake.note_motion("kitchen", self.clock.now())}  # someone up early
        await self.run_morning(day, hooks=hooks)
        firsts = {}
        for c in self.home.calls:
            firsts.setdefault(c[2]["entity_id"], c[3].astimezone(TZ).strftime("%H:%M"))
        self.assertEqual(firsts, {LAMP: "06:30", "light.placeholder_hall": "07:30"})
        self.assertEqual(sorted(c[2]["entity_id"] for c in self.home.calls if c[1] == "turn_off"),
                         sorted([LAMP, "light.placeholder_hall"]))
        self.clock.set(local(day, 9, 0))
        self.assertIn("Whose wake-up", await self.wake.answer("not tomorrow", "voice"))
        self.assertIn("for Sam", await self.wake.answer("not tomorrow for Sam", "voice"))
        why = await self.wake.answer("why did you wake me then for Sam?", "voice")
        self.assertTrue(why.startswith("Sam: I turned the light on at 7:30 AM"), why)
        await self.run_morning(day + timedelta(days=1))
        self.assertEqual({c[2]["entity_id"] for c in self.calls_on(day + timedelta(days=1))}, {LAMP})

    async def test_a_shared_light_comes_on_once_for_the_earlier_person(self) -> None:
        await self.turn_on(self.ari(), self.sam(entity=LAMP))
        day = date(2026, 10, 21)
        await self.run_morning(day)
        ons = [c for c in self.home.calls if c[2].get("brightness_pct") == 1]
        self.assertEqual(len(ons), 1)
        self.assertEqual(ons[0][3].astimezone(TZ).strftime("%H:%M"), "06:30")
        self.assertEqual(len([c for c in self.home.calls if c[1] == "turn_off"]), 1)
        self.clock.set(local(day, 9, 0))
        why = await self.wake.answer("why did you wake me then for Sam?", "voice")
        self.assertIn("shared", why)
        self.assertIn("Ari", why)


class Phrases(Base):
    async def test_the_four_phrases(self) -> None:
        await self.turn_on(me())
        evening = local(date(2026, 10, 20), 21, 0)
        self.clock.set(evening)
        self.assertEqual(wl.parse("Not tomorrow."), ("skip", {"who": ""}))
        self.assertEqual(wl.parse("let me sleep until 8")[1]["at"], "08:00")
        self.assertEqual(wl.parse("Basil, let me sleep in till 7:45 am")[1]["at"], "07:45")
        self.assertEqual(wl.parse("why did you wake me then?")[0], "why")
        self.assertEqual(wl.parse("That was too early")[0], "too_early")
        self.assertIsNone(wl.parse("not tomorrow, I'm busy with the report"))
        self.assertIsNone(wl.parse("the meeting was too early"))
        said = await self.wake.answer("let me sleep until 12:30", "voice")
        self.assertIn("between 4 AM and noon", said)
        said = await self.wake.answer("why did you wake me then?", "voice")
        self.assertIn("haven't run the wake light", said)
        said = await self.wake.answer("that was too early", "voice")
        self.assertIn("nothing to move", said)
        said = await self.wake.answer("not tomorrow", "voice")
        self.assertEqual(said, "Okay, no wake light on Wednesday morning. "
                               "Say \"wake me tomorrow after all\" to put it back.")
        said = await self.wake.answer("wake me tomorrow after all", "voice")
        self.assertIn("back on for Wednesday", said)
        said = await self.wake.answer("when will you wake me?", "voice")
        self.assertIn("Wednesday", said)
        self.assertIsNone(BANNED.search(said), said)

    async def test_until_said_while_the_light_is_on_switches_it_off_and_comes_back(self) -> None:
        await self.turn_on(me())
        day = date(2026, 10, 21)
        await self.run_morning(day, end=(6, 33))
        self.assertEqual(self.home.states[LAMP]["state"], "on")
        said = await self.wake.answer("let me sleep until 8", "voice")
        self.assertIn("until 8:00 AM this morning", said)
        self.assertEqual(self.home.states[LAMP]["state"], "off")
        await self.run_morning(day, start=(6, 34))
        ons = [c[3].astimezone(TZ).strftime("%H:%M") for c in self.home.calls if c[2].get("brightness_pct") == 1]
        self.assertEqual(ons, ["06:30", "08:00"])

    async def test_too_early_moves_gently_and_stops_at_thirty(self) -> None:
        await self.turn_on(me(window_start="06:00", sleep_hours=6))
        replies = []
        for i in range(4):
            day = date(2026, 10, 21) + timedelta(days=i)
            await self.run_morning(day, end=(8, 0))
            self.clock.set(local(day, 8, 5))
            replies.append(await self.wake.answer("that was too early", "voice"))
        starts = [c[3].astimezone(TZ).strftime("%H:%M") for c in self.home.calls if c[2].get("brightness_pct") == 1]
        self.assertEqual(starts, ["06:00", "06:10", "06:20", "06:30"])
        self.assertIn("10 minutes later (10 minutes later than my plan in all)", replies[0])
        self.assertIn("already 30 minutes later", replies[3])
        self.assertIn("go back to my plan", await self.wake.answer("reset my wake-up timing", "voice"))


class Sunrise(Base):
    async def test_a_sunrise_lamp_on_the_same_light_is_left_alone(self) -> None:
        day = date(2026, 10, 21)

        async def lamp(home: Any, _day: date) -> dict[str, Any]:
            return {"available": True, "on": True, "entity_id": LAMP, "next_sunrise": local(day, 6, 10).isoformat()}

        self.wake = WakeLight(self.db, self.clock, self.home, google=self.calendar, sunrise=lamp)
        await self.turn_on(me())
        done = await self.run_morning(day)
        self.assertEqual(self.home.calls, [])
        self.assertIn("sunrise lamp", done[0]["reason"])


if __name__ == "__main__":
    unittest.main()


class TenMinutesAtMost(Base):
    """The light goes off 10 minutes after it came on, also when the app was stopped in between."""

    async def _started_then_stopped(self, day: date) -> None:
        await self.turn_on(me())
        await self.run_morning(day, end=(6, 33))  # on at 6:30, then the app stops
        self.assertEqual([c[1] for c in self.home.calls], ["turn_on"] * len(self.home.calls))

    async def _restart_at(self, when: datetime) -> list[dict[str, Any]]:
        self.wake = WakeLight(self.db, self.clock, self.home, google=self.calendar, sunrise=no_sunrise)
        self.clock.set(when)
        return await self.wake.tick()

    async def test_back_in_the_afternoon_it_switches_the_light_off(self) -> None:
        day = date(2026, 10, 21)
        await self._started_then_stopped(day)
        done = await self._restart_at(local(day, 16, 0))  # after the morning hours
        self.assertEqual([d["action"] for d in done], ["off"])
        self.assertEqual(self.home.calls[-1][1], "turn_off")

    async def test_back_the_next_day_it_switches_the_light_off(self) -> None:
        day = date(2026, 10, 21)
        await self._started_then_stopped(day)
        done = await self._restart_at(local(day + timedelta(days=1), 1, 0))
        self.assertEqual([d["action"] for d in done], ["off"])
        self.assertEqual(self.home.calls[-1][1], "turn_off")
        self.assertEqual(await self.wake.tick(), [])  # once

    async def test_switching_the_wake_light_off_still_switches_the_lamp_off(self) -> None:
        day = date(2026, 10, 21)
        await self._started_then_stopped(day)
        await self.wake.save({"on": False, "profiles": [me()]}, "chat")
        self.clock.set(local(day, 6, 41))
        await self.wake.tick()
        self.assertEqual(self.home.calls[-1][1], "turn_off")

    async def test_a_wake_up_saved_with_25_minutes_stays_on_10(self) -> None:
        self.db.set_setting(KEY, json.dumps({"on": True, "profiles": [me(stay_on_minutes=25, ramp_minutes=10)]}))
        p = self.wake.profiles()[0]
        self.assertEqual((p.stay_on_minutes, p.ramp_minutes), (10, 5))
        with self.assertRaises(ValueError):
            wl.Profile("Ari", LAMP, stay_on_minutes=25).check()
        day = date(2026, 10, 21)
        await self.run_morning(day, end=(7, 30))
        on = [c[3] for c in self.home.calls if c[1] == "turn_on"][0]
        off = [c[3] for c in self.home.calls if c[1] == "turn_off"][0]
        self.assertEqual((off - on).total_seconds() / 60, 10)
