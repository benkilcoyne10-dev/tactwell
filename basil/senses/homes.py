"""Simulated homes with known habits, to measure the finder. ``python -m basil.senses.homes`` prints the numbers.

Each home is 60 days of made-up events (Oct 12 to Dec 10, 2026: a clock change and Thanksgiving fall inside). Some
things people do are habits, written down as the truth. Around them is noise: light use at random times, pets, several
people, a trip away, sensors that go offline, stick or report late, hours when the app was off, and a habit that
ended weeks ago and must no longer be offered.

The judge is strict. A habit found counts only if it names the right lights, the right kind of trigger, the right time
of day and no day the true habit doesn't cover. Anything else is a false one, however sensible it looks.
"""
from __future__ import annotations

import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..automations.rule import EVERY_DAY, WEEKDAYS, WEEKEND
from ..automations.sun import sun_event
from . import finder

TZ = ZoneInfo("America/New_York")
LAT, LON = 40.0, -75.0
DAYS = 60
START = date(2026, 10, 12)
Do = tuple[str, bool]


@dataclass
class Routine:
    """What someone does. ``how``: at | sun | enter | arrive | leave | door | after | pc."""
    how: str
    at: int  # minutes from midnight (from sunset for "sun")
    do: tuple[Do, ...]
    days: list[int] = field(default_factory=lambda: list(EVERY_DAY))
    wobble: float = 12.0  # how much the moment moves from day to day, in minutes
    p: float = 0.9  # how often they really do it
    room: str = ""  # enter: the room; after: the light that goes on first; door: which door
    until: int = DAYS  # the day it stopped
    since: int = 0  # the day it started (a habit that moved: one ends as the other begins)
    hold: float = 50.0  # minutes the light then stays on
    dark: bool = False  # only when it's dark out
    also: tuple[str, ...] = ()  # other triggers that describe the same habit just as well
    quietly: bool = False  # happens, but too irregular to be a true habit: never in the truth


@dataclass
class Home:
    key: str
    about: str
    rooms: tuple[str, ...]
    routines: tuple[Routine, ...]
    people: int = 1
    pets: int = 0
    motion: bool = True
    doors: bool = True  # a front door sensor
    flaky: int = 0  # sensor dropouts over the 60 days
    stuck: int = 0
    restarts: int = 2  # stretches with nothing recorded
    trip: int = 4  # days away
    stray: float = 0.8  # random uses of each light, per day
    pc: bool = False
    phone: tuple[float, float] = (0.0, 2.0)  # minutes from the door to the phone being seen home (below 0: a geofence)
    wake: int = 390
    sleep: int = 1380


def _r(how: str, at: int, *do: str, **kw: Any) -> Routine:
    return Routine(how, at, tuple((d.lstrip("-"), not d.startswith("-")) for d in do), **kw)


HOMES: tuple[Home, ...] = (
    Home("flat", "one person, a small flat", ("kitchen", "living_room", "bedroom", "hallway", "bathroom"), (
        _r("enter", 400, "kitchen", days=WEEKDAYS, room="kitchen", dark=True, p=0.92),
        _r("enter", 560, "kitchen", days=WEEKEND, room="kitchen", p=0.9, wobble=20, hold=40),
        _r("arrive", 1080, "hallway", days=WEEKDAYS, dark=True, wobble=25),
        _r("sun", 10, "living_room", hold=240, wobble=7),
        _r("after", 1365, "-living_room", room="bedroom", wobble=15, p=0.9),
        _r("at", 1290, "bathroom", until=34, wobble=6, hold=20)), stray=0.5),
    Home("family", "two adults, two children, seven rooms",
         ("kitchen", "living_room", "bedroom", "kids_room", "hallway", "bathroom", "office"), (
        _r("enter", 375, "kitchen", days=WEEKDAYS, room="kitchen", p=0.94, dark=True, wobble=10),
        _r("at", 1215, "-kids_room", wobble=8, p=0.9),
        _r("sun", -5, "living_room", hold=280, wobble=8),
        _r("leave", 490, "-kitchen", "-hallway", days=WEEKDAYS, wobble=10, p=0.9),
        _r("enter", 1140, "office", days=WEEKDAYS, room="office", p=0.85, wobble=20, hold=70),
        _r("after", 1370, "-living_room", "-kitchen", room="bedroom", wobble=20, p=0.88)), people=4, stray=1.6),
    Home("pets", "a couple and two cats", ("kitchen", "living_room", "bedroom", "hallway", "bathroom"), (
        _r("enter", 385, "kitchen", days=WEEKDAYS, room="kitchen", p=0.9, dark=True),
        _r("sun", 15, "living_room", hold=260, wobble=9),
        _r("door", 1095, "hallway", room="front_door", days=WEEKDAYS, dark=True, wobble=20, also=("presence", "motion")),
        _r("at", 1350, "-living_room", wobble=9, p=0.9, also=("light", "motion"))), people=2, pets=2, stray=0.9, wake=375),
    Home("shifts", "one person on changing shifts", ("kitchen", "living_room", "bedroom", "hallway"), (
        _r("arrive", 1170, "hallway", days=WEEKDAYS, dark=True, wobble=110, p=0.9),
        _r("sun", 0, "living_room", days=WEEKEND, hold=200, wobble=10, p=0.9),
        _r("enter", 600, "kitchen", room="kitchen", wobble=170, p=0.5, quietly=True)), stray=1.0, wake=480, sleep=1430),
    Home("bulbs", "smart bulbs and a phone, no sensors", ("kitchen", "living_room", "bedroom", "porch"), (
        _r("sun", 0, "porch", hold=330, wobble=6, p=0.95),
        _r("at", 405, "bedroom", days=WEEKDAYS, wobble=7, p=0.92, hold=30),
        _r("arrive", 1065, "living_room", days=WEEKDAYS, wobble=30, dark=True, p=0.9),
        _r("at", 1380, "-living_room", "-kitchen", wobble=8, p=0.9, also=("light",))), motion=False, doors=False, stray=0.6),
    Home("flaky", "a house whose sensors drop out, stick and report late",
         ("kitchen", "living_room", "bedroom", "hallway", "bathroom"), (
        _r("enter", 395, "kitchen", room="kitchen", p=0.92, dark=True, wobble=12),
        _r("door", 1110, "hallway", room="front_door", dark=True, wobble=25, p=0.92, also=("presence", "motion")),
        _r("at", 1320, "-living_room", wobble=8, p=0.92, also=("light",)),
        _r("sun", 20, "living_room", hold=400, wobble=8)), people=2, flaky=26, stuck=6, restarts=7, stray=0.7),
    Home("no_sensors", "a PC and a phone, nothing else", (), (
        _r("pc", 520, days=WEEKDAYS, wobble=12, p=0.94),
        _r("pc", 640, days=WEEKEND, wobble=18, p=0.92)), motion=False, pc=True),
    Home("late", "two night owls and a dog", ("kitchen", "living_room", "bedroom", "office", "hallway"), (
        _r("at", 1475, "-living_room", wobble=9, p=0.9, also=("light",)),
        _r("enter", 1290, "office", room="office", p=0.86, wobble=18, hold=150),
        _r("enter", 570, "kitchen", days=WEEKEND, room="kitchen", p=0.9, wobble=15),
        _r("sun", 30, "kitchen", hold=120, wobble=9, p=0.88)), people=2, pets=1, wake=540, sleep=1500, stray=1.0),
    Home("moved", "one person whose mornings moved an hour later for good", ("kitchen", "living_room", "bedroom", "hallway"), (
        _r("enter", 390, "kitchen", days=WEEKDAYS, room="kitchen", p=0.92, until=30),
        _r("enter", 450, "kitchen", days=WEEKDAYS, room="kitchen", p=0.92, since=30),
        _r("sun", 10, "living_room", hold=240, wobble=8)), stray=0.6, wake=370),
    Home("commute", "bulbs and a phone that is seen up to ten minutes after the door", ("kitchen", "living_room", "bedroom", "hallway"), (
        _r("arrive", 1110, "hallway", days=WEEKDAYS, wobble=20, p=0.92),
        _r("at", 1380, "-living_room", wobble=10, p=0.9, also=("light",))), motion=False, doors=False, phone=(-2.0, 10.0), stray=0.6),
    Home("quiet", "two people and a dog with no habits at all", ("kitchen", "living_room", "bedroom", "hallway", "bathroom"),
         (), people=2, pets=1, stray=1.2),
)


def _ts(day: date, minute: float) -> float:
    d = day + timedelta(days=int(minute // 1440))
    m = minute % 1440
    return datetime(d.year, d.month, d.day, int(m // 60), int(m % 60), tzinfo=TZ).timestamp() + (m % 1) * 60


def build(home: Home, seed: int = 1, start: date = START, days: int = DAYS) -> list[dict[str, Any]]:
    """The home's events, as the history would have kept them."""
    rng = random.Random(f"{home.key}-{seed}")
    raw: list[tuple[float, str, str, str, str]] = []
    visits: dict[str, list[tuple[float, float]]] = {}
    trip = rng.randrange(18, days - 18)
    away_days = set(range(trip, trip + home.trip)) if home.trip else set()
    away: list[tuple[float, float]] = []

    def light(at: float, room: str, on: bool, by: str = "person") -> None:
        raw.append((at, "light", room, "on" if on else "off", by))

    def visit(room: str, at: float, minutes: float) -> None:
        if home.motion:
            visits.setdefault(room, []).append((at, at + max(1.0, minutes) * 60))

    def glow(at: float, do: Do, hold: float) -> None:
        light(at, *do)
        if do[1]:
            light(at + max(4.0, rng.gauss(hold, hold / 3)) * 60, do[0], False)

    for n in range(days):
        day = start + timedelta(days=n)
        if n in away_days:
            continue
        kind = 6 if finder.holiday(day) else day.weekday()  # a holiday goes like a Sunday
        sunset = sun_event(day, "sunset", LAT, LON, TZ)
        dusk = sunset.hour * 60 + sunset.minute
        sunrise = sun_event(day, "sunrise", LAT, LON, TZ)
        dawn = sunrise.hour * 60 + sunrise.minute
        wake, sleep = home.wake + rng.gauss(0 if kind < 5 else 80, 20), home.sleep + rng.gauss(0, 25)
        # out of the house: work on weekdays, errands at random
        out_from = out_to = 0.0
        leave = next((r for r in home.routines if r.how == "leave" and kind in r.days), None)
        arrive = next((r for r in home.routines if r.how == "arrive" and kind in r.days), None)
        if leave or arrive or (kind < 5 and rng.random() < 0.8) or rng.random() < 0.5:
            out_from = (rng.gauss(leave.at, leave.wobble) if leave else max(wake + 70, rng.gauss(530, 25)))
            out_to = rng.gauss(arrive.at, arrive.wobble) if arrive else out_from + rng.uniform(90, 480)
            out_to = max(out_to, out_from + 60)
        gone = out_from > 0
        if gone:
            raw.append((_ts(day, out_from + rng.uniform(10, 16)), "presence", "house", "away", ""))
            raw.append((_ts(day, out_to + rng.uniform(*home.phone)), "presence", "house", "home", ""))
            away.append((_ts(day, out_from), _ts(day, out_to)))

        def home_at(minute: float) -> bool:
            return wake - 5 <= minute <= sleep and not (gone and out_from <= minute <= out_to)

        for r in home.routines:
            if n >= r.until or n < r.since or kind not in r.days:
                continue
            minute = out_to if r.how == "arrive" else out_from if r.how == "leave" else \
                rng.gauss(r.at + (dusk if r.how == "sun" else 0), r.wobble)
            if r.how == "pc":
                if rng.random() < r.p:
                    raw.append((_ts(day, minute), "pc", "pc", "active", ""))
                    raw.append((_ts(day, minute + rng.uniform(60, 200)), "pc", "pc", "idle", ""))
                continue
            if r.dark and dawn + 5 < minute < dusk - 5:
                continue
            does = rng.random() < r.p
            at = _ts(day, minute)
            lag = rng.uniform(3, 70)  # seconds from walking in to the switch
            if r.how in ("arrive", "leave"):
                visit("hallway" if "hallway" in home.rooms else "living_room", at, 2)
                if home.doors:
                    raw.append((at - 8, "door", "front_door", "open", ""))
                    raw.append((at + 6, "door", "front_door", "closed", ""))
                if r.how == "leave":  # the lights they left on this morning go off on the way out
                    for room, _ in r.do:
                        light(at - rng.uniform(1900, 6000), room, True)
                    if does:
                        for room, on in r.do:
                            light(at - rng.uniform(10, 120), room, on)
                elif does:
                    for do in r.do:
                        glow(at + lag, do, r.hold)
                continue
            if gone and out_from <= minute <= out_to + 1:
                continue
            if r.how == "enter":
                visit(r.room, at, rng.uniform(4, 30))
            elif r.how == "door":
                raw.append((at, "door", r.room, "open", ""))
                raw.append((at + 9, "door", r.room, "closed", ""))
                visit("hallway", at + 4, 2)
            elif r.how == "after":
                for room, _ in r.do:
                    light(at - rng.uniform(1800, 14000), room, True)
                glow(at, (r.room, True), 25)
                visit(r.room, at - 5, 6)
                lag = rng.uniform(15, 200)
            elif not r.do[0][1]:  # something to turn off has to be on
                for room, _ in r.do:
                    light(at - rng.uniform(1800, 14000), room, True)
            if does:
                for do in r.do:
                    glow(at + (lag if r.how in ("enter", "door", "after") else rng.uniform(0, 50)), do, r.hold)

        for _ in range(home.people):  # moving about
            minute = wake
            while minute < sleep and home.rooms:
                if home_at(minute):
                    visit(rng.choice(home.rooms), _ts(day, minute), rng.expovariate(1 / 9) + 1)
                minute += rng.expovariate(1 / 22) + 3
        for room in home.rooms:  # a light at no particular time
            for _ in range(int(rng.expovariate(1 / home.stray) + 0.5) if home.stray else 0):
                minute = rng.uniform(wake, sleep)
                if home_at(minute):
                    visit(room, _ts(day, minute), 4)
                    glow(_ts(day, minute) + rng.uniform(5, 60), (room, True), 35)
        for _ in range(home.pets * 14):  # at any hour, in any room
            visit(rng.choice(home.rooms), _ts(day, rng.uniform(240, 1680)), rng.uniform(1, 4))
        if rng.random() < 0.5:  # the door, for a parcel or the bin
            minute = rng.uniform(wake, sleep)
            if home_at(minute) and home.rooms:
                raw += [(_ts(day, minute), "door", "front_door", "open", ""),
                        (_ts(day, minute) + 40, "door", "front_door", "closed", "")]
        if home.pc:  # back at the PC now and then
            for _ in range(rng.randrange(1, 5)):
                minute = rng.uniform(780, sleep)
                raw += [(_ts(day, minute), "pc", "pc", "active", ""),
                        (_ts(day, minute + rng.uniform(15, 90)), "pc", "pc", "idle", "")]
    if away_days:
        a, b = start + timedelta(days=min(away_days)), start + timedelta(days=max(away_days) + 1)
        raw += [(_ts(a, 30), "presence", "house", "away", ""), (_ts(b, 250), "presence", "house", "home", "")]

    for room, spans in visits.items():  # a sensor sees one stretch of motion, however many people make it
        merged: list[list[float]] = []
        for lo, hi in sorted(spans):
            if merged and lo <= merged[-1][1] + 20:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        late = rng.uniform(5, 18) if home.stuck else 0.0  # a worn sensor answers late
        for lo, hi in merged:
            raw += [(lo + late, "motion", room, "on", ""), (hi + late, "motion", room, "off", "")]

    end = _ts(start + timedelta(days=days), 0)
    raw = [e for e in raw if _ts(start, 0) <= e[0] < end]
    raw = _broken(home, rng, raw, _ts(start, 0), end)
    out, last = [], dict[tuple[str, str], str]()
    for at, kind, key, state, by in sorted(raw):
        if kind != "gap" and last.get((kind, key)) == state:
            continue  # only changes are kept
        last[(kind, key)] = state
        out.append({"at": at, "kind": kind, "key": key, "state": state, "by": by})
    return out


def _broken(home: Home, rng: random.Random, raw: list[Any], lo: float, hi: float) -> list[Any]:
    """Sensors that drop out or stick, and hours when nothing was recorded."""
    keys = sorted({(e[1], e[2]) for e in raw if e[1] in ("motion", "light", "door")})
    add: list[Any] = []
    for _ in range(home.flaky if keys else 0):
        kind, key = rng.choice(keys)
        a = rng.uniform(lo, hi)
        b = a + rng.uniform(0.3, 14) * 3600
        raw = [e for e in raw if not ((e[1], e[2]) == (kind, key) and a <= e[0] <= b)]
        before = [e for e in raw if (e[1], e[2]) == (kind, key) and e[0] < a]
        add += [(a, kind, key, "lost", ""), (b, kind, key, max(before)[3] if before else "off", "")]
    for _ in range(home.stuck if keys else 0):
        kind, key = rng.choice([k for k in keys if k[0] == "motion"])
        a = rng.uniform(lo, hi)
        b = a + rng.uniform(2, 20) * 3600
        raw = [e for e in raw if not ((e[1], e[2]) == (kind, key) and a <= e[0] <= b)]
        add += [(a, kind, key, "on", ""), (b, kind, key, "off", "")]
    raw = raw + add
    for _ in range(home.restarts):
        a = rng.uniform(lo, hi)
        b = a + rng.uniform(0.5, 9) * 3600
        raw = [e for e in raw if not a <= e[0] <= b] + [(a, "gap", "house", "start", ""), (b, "gap", "house", "end", "")]
    return raw


# ------------------------------------------------------------------ the judge
KINDS = {"at": {"time"}, "sun": {"sun", "time"}, "enter": {"motion"}, "arrive": {"presence", "contact", "motion"},
         "leave": {"presence"}, "door": {"contact"}, "after": {"light"}, "pc": {"pc"}}


def right(habit: finder.Habit, r: Routine, day: int) -> bool:
    if r.quietly or day > r.until + 3:
        return False
    t = habit.rule["trigger"]
    kind = t["kind"] if t["type"] == "device" else t["type"]
    if r.how == "after" and habit.parts == [(r.room, True)]:  # the bedside light itself goes on every night
        return kind in ("motion", "time") and finder._around(habit.center, r.at) <= 45
    if kind not in KINDS[r.how] | set(r.also) or not set(habit.parts) <= set(r.do):
        return False
    if r.how == "after" and t["id"] != r.room:
        return False
    if r.how == "pc" and habit.parts or r.how != "pc" and not habit.parts:
        return False
    days = finder.days_of(habit.rule)
    if t["type"] == "time" and habit.center < finder.DAY_START:
        days = [(d - 1) % 7 for d in days]
    if not set(days) <= set(r.days):
        return False
    at = r.at
    if r.how == "sun":
        s = sun_event(START + timedelta(days=max(0, day - 14)), "sunset", LAT, LON, TZ)
        at += s.hour * 60 + s.minute
    return finder._around(habit.center, at) <= max(45.0, 2 * r.wobble)


def score(home: Home, seed: int) -> dict[str, Any]:
    """One run: what was found at day 60, and what the weekly offer would have put to the person on the way."""
    events = build(home, seed)
    rooms = {r: r.replace("_", " ").capitalize() for r in home.rooms}

    def look(day: int) -> list[finder.Habit]:
        now = datetime.fromtimestamp(_ts(START + timedelta(days=day), 600), TZ)
        return finder.find([e for e in events if e["at"] <= now.timestamp()], now, lat=LAT, lon=LON, rooms=rooms,
                           calendar=True)

    true = [r for r in home.routines if not r.quietly and r.until >= DAYS]
    final = look(DAYS)
    found = [any(right(h, r, DAYS) for h in final) for r in true]
    wrong = [h.says for h in final if not any(right(h, r, DAYS) for r in home.routines)]
    offered: list[dict[str, Any]] = []
    took: list[tuple[finder.Habit, int]] = []
    false_offers: list[str] = []
    for day in range(14, DAYS + 1, 7):  # one a week, the surest one not offered before
        now = datetime.fromtimestamp(_ts(START + timedelta(days=day), 600), TZ)
        upto = [e for e in events if e["at"] <= now.timestamp()]
        h = next((x for x in look(day) if not any(finder.same(x.out(), o) and not finder.moved(x.out(), o, upto, now, lat=LAT, lon=LON)
                                                   for o in finder.standing(offered, x.out()))), None)
        if h is None:
            continue
        offered.append(h.out())
        took.append((h, day))
        if not any(right(h, r, day) for r in home.routines):
            false_offers.append(h.says)
    return {"true": len(true), "found": sum(found), "missed": [f"{r.how} {r.do or 'pc'}" for r, ok in zip(true, found) if not ok],
            "wrong": wrong, "offers": len(offered),
            "asked": sum(any(right(h, r, d) for h, d in took) for r in true), "false_offers": false_offers, "events": len(events)}


WEEKS = len(range(14, DAYS + 1, 7))


def report(seeds: range) -> list[dict[str, Any]]:
    rows = []
    for home in HOMES:
        runs = [score(home, s) for s in seeds]
        n = len(runs)
        rows.append({"home": home.key, "about": home.about, "true": runs[0]["true"],
                     "recall": sum(r["found"] for r in runs) / max(1, sum(r["true"] for r in runs)),
                     "worst": min(r["found"] / max(1, r["true"]) for r in runs),  # a home with no habits: only false ones count
                     "false_week": sum(len(r["false_offers"]) for r in runs) / n / WEEKS,
                     "wrong_at_60": sum(len(r["wrong"]) for r in runs) / n, "offers": sum(r["offers"] for r in runs) / n,
                     "asked": sum(r["asked"] for r in runs) / max(1, sum(r["true"] for r in runs)),
                     "missed": sorted(m for r in runs for m in r["missed"]),
                     "said": sorted({w for r in runs for w in [*r["false_offers"], *r["wrong"]]})})
    return rows


def main(argv: list[str]) -> int:
    first, count = int(argv[0]) if argv else 100, int(argv[1]) if len(argv) > 1 else 10
    rows = report(range(first, first + count))
    print(f"{'home':<11}{'true':>5}{'found':>8}{'worst':>7}{'offered':>9}{'false/wk':>10}{'wrong@60':>10}{'offers':>8}")
    for r in rows:
        print(f"{r['home']:<11}{r['true']:>5}{r['recall']:>8.0%}{r['worst']:>7.0%}{r['asked']:>9.0%}{r['false_week']:>10.2f}"
              f"{r['wrong_at_60']:>10.2f}{r['offers']:>8.1f}")
    total = sum(r["recall"] * r["true"] for r in rows) / sum(r["true"] for r in rows)
    print(f"all homes: {total:.0%} found, {sum(r['false_week'] for r in rows) / len(rows):.2f} false offers a week, "
          f"{count} runs each, seeds {first} to {first + count - 1}")
    if "-v" in argv:
        for r in rows:
            counts = {m: r["missed"].count(m) for m in r["missed"]}
            print(r["home"], "missed:", counts, "\n  false:", *r["said"][:14], sep="\n    ")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
