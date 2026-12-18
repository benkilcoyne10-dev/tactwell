"""Habits in the event history, found in plain code. No model, nothing online; pure functions over plain rows.

Two shapes: a light that changes at about the same time (or the same distance from sunset), and a light that changes
right after something else (someone walks in, a door opens, the phone comes home, another light). Each is counted
against its chances: the days or moments when it could have happened and the house could be read. A habit is
offered only as one finished rule the automations engine already runs, with that count as its evidence.

What keeps the noise out:
- pets and visitors: motion that nobody followed with the light counts as a miss
- several people: presence is the house's, never one person's, and the words never say who
- sensors that go quiet or stick: a stretch that can't be read is neither a hit nor a miss
- holidays and days away: left out of the count
- clock changes: everything is measured in local time, or from sunset
- a habit that has ended: the last week has to show it too
"""
from __future__ import annotations

import statistics
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Sequence

from ..automations.rule import EVERY_DAY, WEEKDAYS, WEEKEND, clock, validate
from ..automations.sun import is_dark, sun_event, sun_times
from ..cos.holidays import _DAYS as _MOVING
from .history import forbidden

LOOK_DAYS = 28  # how far back a habit is counted
WEEKEND_LOOK = 42  # weekends are rarer, so they get a longer look
MIN_DAYS = 10  # recorded days before anything is offered
RATE = 0.7  # of the days
VISITS = 0.55  # of the single moments: one walk-in without the light is not a broken habit
MIN_HITS, MIN_WEEKEND = 7, 5
MOVE_MIN = 45  # minutes from the old time: further than a habit wobbles, so the habit moved
GONE = 0.3  # the old time still held on fewer than this share of its last days: it has stopped
ALREADY_S = 60 * 60  # done within the hour before the usual time: a missed day; earlier, it simply wasn't due (still on)
DAY_START = 4 * 60  # a day runs 4 AM to 4 AM, so a late night belongs to its evening
TIME_SPREAD = 20  # minutes either side that still count as "about the same time"
GROUPS = {"weekdays": WEEKDAYS, "weekends": WEEKEND}

# trigger -> (seconds before, seconds after) the light may change and still belong to it. Presence needs the
# "before": the phone is seen a little after its owner walks in, and counted gone a good while after they leave.
REACH = {("motion", "on"): (30, 180), ("door", "open"): (30, 240), ("presence", "home"): (720, 600),
         ("presence", "away"): (1800, 300), ("light", "on"): (0, 300), ("light", "off"): (0, 300),
         ("switch", "on"): (0, 300), ("switch", "off"): (0, 300), ("pc", "active"): (120, 300), ("pc", "idle"): (900, 300)}
# which triggers may turn a light off: never motion (somebody walking in is no reason to darken another room)
TURNS_OFF = {("presence", "away"), ("light", "on"), ("light", "off"), ("pc", "idle"), ("switch", "on"), ("switch", "off")}
# when two explain the same change about equally well, the one nearer the reason wins
PLAIN = {"presence": 0.06, "time": -0.12, "light": -0.15, "switch": -0.15}
RULE_KIND = {"door": "contact", "switch": "plug", "pc": "pc", "light": "light", "motion": "motion"}


@dataclass
class Habit:
    rule: dict[str, Any]
    hits: int
    chances: int
    center: int  # the minute of the day it is about
    says: str = ""  # the evidence, as one sentence
    ask: str = ""
    private: bool = False  # it starts from someone coming or going: shown as counts, never with days or times
    score: float = 0.0
    seconds: float = 0.0
    parts: list[tuple[str, bool]] = field(default_factory=list)
    marks: list[tuple[date, bool]] = field(default_factory=list)  # each day that counted, and whether it happened

    def out(self) -> dict[str, Any]:
        return {"rule": self.rule, "hits": self.hits, "chances": self.chances, "center": self.center,
                "says": self.says, "ask": self.ask, "private": self.private,
                "marks": [] if self.private else [[d.isoformat(), hit] for d, hit in sorted(self.marks)[-14:]]}


def holiday(day: date) -> bool:
    if (day.month, day.day) in ((1, 1), (7, 4), (12, 24), (12, 25), (12, 31)):
        return True
    return any(fn(day.year) == day for _, name, fn in _MOVING
               if name in ("Thanksgiving", "Memorial Day", "Labor Day", "Martin Luther King Day", "Presidents' Day"))


def _hm(minute: float) -> str:
    m = int(round(minute)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _around(a: float, b: float) -> float:
    """Minutes between two times of day, the short way round."""
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


class Record:
    """The history, ready to ask: what was a light's state then, could the house be read, was anyone home."""

    def __init__(self, events: Iterable[Mapping[str, Any]], now: datetime, lat: float | None, lon: float | None) -> None:
        self.now, self.tz, self.lat, self.lon = now, now.tzinfo, lat, lon
        self.edges: dict[tuple[str, str, str], list[tuple[float, str]]] = {}
        self.states: dict[tuple[str, str], tuple[list[float], list[str]]] = {}
        self.gaps: list[tuple[float, float]] = []
        self._dark: dict[int, bool] = {}
        self._where: dict[float, tuple[date, int]] = {}
        opened: float | None = None
        last: dict[tuple[str, str], str] = {}
        end = now.timestamp()
        self.first = end
        for e in sorted(events, key=lambda x: float(x["at"])):
            at, kind, key, state = float(e["at"]), str(e["kind"]), str(e["key"]), str(e["state"])
            if at > end:
                break
            self.first = min(self.first, at)
            if kind == "gap":
                if state == "start":
                    opened = at
                elif opened is not None:
                    self.gaps.append((opened, at))
                    opened = None
                    for k in last:  # unknown until it reports again
                        self._put(k, at, "lost")
                    last.clear()
                continue
            if kind in ("door", "switch") and forbidden(key):
                continue
            before = last.get((kind, key))
            if before == state:
                continue
            last[(kind, key)] = state
            self._put((kind, key), at, state)
            if before in (None, "lost") or state == "lost":
                continue  # back from silence: how it is, not something that happened
            self.edges.setdefault((kind, key, state), []).append((at, str(e.get("by") or "")))
        if opened is not None:
            self.gaps.append((opened, end))

    def _put(self, k: tuple[str, str], at: float, state: str) -> None:
        times, states = self.states.setdefault(k, ([], []))
        times.append(at)
        states.append(state)

    def state(self, kind: str, key: str, at: float) -> str:
        times, states = self.states.get((kind, key), ([], []))
        i = bisect_right(times, at) - 1
        return states[i] if i >= 0 else "lost"

    def blind(self, at: float) -> bool:
        return at < self.first or any(a <= at <= b for a, b in self.gaps)

    def where(self, at: float) -> tuple[date, int]:
        """(the day it belongs to, minutes from that day's midnight): 12:30 AM is minute 1470 of the evening before."""
        if at not in self._where:
            t = datetime.fromtimestamp(at, self.tz)
            m = t.hour * 60 + t.minute
            self._where[at] = (t.date(), m) if m >= DAY_START else (t.date() - timedelta(days=1), m + 1440)
        return self._where[at]

    def at(self, day: date, minute: float) -> float:
        d = day + timedelta(days=int(minute // 1440))
        m = int(minute % 1440)
        return datetime(d.year, d.month, d.day, m // 60, m % 60, tzinfo=self.tz).timestamp()

    def sun(self, day: date, which: str) -> int:
        return self.where(sun_event(day, which, self.lat, self.lon, self.tz).timestamp())[1]

    def dark(self, at: float) -> bool:
        slot = int(at // 300)
        if slot not in self._dark:
            self._dark[slot] = is_dark(datetime.fromtimestamp(at, self.tz), self.lat, self.lon)
        return self._dark[slot]

    def days(self, look: int, group: Sequence[int]) -> list[date]:
        today = self.where(self.now.timestamp())[0]
        out = [today - timedelta(days=n) for n in range(look, 0, -1)]
        return [d for d in out if d.weekday() in group and not holiday(d)]

    def changes(self, room: str, state: str) -> list[float]:
        return [at for at, by in self.edges.get(("light", room, state), []) if by == "person"]


def _steady(good: Sequence[bool]) -> bool:
    """Still going: more than half of the last week's chances."""
    last = good[-7:]
    return sum(last) * 2 > len(last)


def _lately(hits: Iterable[date], days: Sequence[Any], today: date) -> bool:
    """It happened in the last week and a half (a weekend habit gets two weekends): silence is an end too."""
    back = (today - max(hits)).days
    return back <= (15 if all(_weekday(d) in WEEKEND for d in days) else 10)


def _weekday(d: Any) -> int:
    return d.weekday() if isinstance(d, date) else int(d)


# ------------------------------------------------------------------ about the same time
def _cluster(points: Mapping[date, list[float]], days: list[date], spread: float = TIME_SPREAD
             ) -> tuple[float, dict[date, float]]:
    """The moment with the most days near it, and each of those days' closest change."""
    best: tuple[int, float, float] = (0, 0.0, 0.0)
    for c in sorted({m for d in days for m in points.get(d, [])}):
        near = [x for x in (min(abs(m - c) for m in points[d]) for d in days if points.get(d)) if x <= spread]
        if (len(near), -sum(near)) > best[:2]:
            best = (len(near), -sum(near), c)
    if not best[0]:
        return 0.0, {}
    center, got = best[2], dict[date, float]()
    for _ in range(2):  # settle on the middle of the days it catches
        got = {d: min(points[d], key=lambda m: abs(m - center)) for d in days if points.get(d)}
        got = {d: m for d, m in got.items() if abs(m - center) <= spread}
        center = statistics.median(got.values()) if got else center
    return center, got


def _background(points: Mapping[date, list[float]], days: list[date], center: float, spread: float) -> float:
    """How often the light changes that way around other times nearby: what chance alone would give."""
    return statistics.mean(sum(any(abs(m - center - shift) <= spread for m in points.get(d, [])) for d in days) / len(days)
                           for shift in (-150, -100, -60, 60, 100, 150))


def _could(rec: Record, room: str, state: str, day: date, minute: float) -> bool:
    """A day counts only if the light could be read then, somebody may have been home, and it wasn't already so."""
    at = rec.at(day, minute)
    if rec.blind(at) or rec.state("light", room, at) == "lost" or rec.state("presence", "house", at) == "away":
        return False
    if rec.state("light", room, at - TIME_SPREAD * 60) != state:
        return True
    # already so: a miss when it was done at some other time not long before, no chance at all when it was never due
    return any(at - ALREADY_S <= c <= at for c in rec.changes(room, state))


def _timed(rec: Record, room: str, state: str) -> list[Habit]:
    by_day: dict[date, list[float]] = {}
    for at in rec.changes(room, state):
        d, m = rec.where(at)
        by_day.setdefault(d, []).append(m)
    bases = ("clock", "sunset", "sunrise") if sun_times(rec.now.date(), rec.lat, rec.lon, rec.tz) else ("clock",)
    found: dict[str, list[dict[str, Any]]] = {}
    for name, group in GROUPS.items():
        all_days = rec.days(WEEKEND_LOOK if name == "weekends" else LOOK_DAYS, group)
        left = {d: list(ms) for d, ms in by_day.items()}
        offs = {b: {d: 0 if b == "clock" else rec.sun(d, b) for d in all_days} for b in bases}
        for _ in range(3):  # a light can have a morning habit and an evening one
            best: dict[str, Any] | None = None
            for base in bases:
                off = offs[base]
                pts: dict[date, list[float]] = {d: [m - off[d] for m in left[d]] for d in all_days if d in left}
                center, got = _cluster(pts, all_days)
                if not got or base != "clock" and abs(center) > 90:
                    continue  # three hours after sunset is a time of day, not the sun
                days = [d for d in all_days if d in got or _could(rec, room, state, d, center + off[d])]
                wide = statistics.pstdev(got.values()) if len(got) > 1 else 0.0
                rank = (len(got) - (1 if base != "clock" else 0), -wide)  # the clock unless the sun is clearly better
                if best is None or rank > best["rank"]:
                    best = {"base": base, "center": center, "got": got, "days": days, "rank": rank, "off": off,
                            "rate": len(got) / len(days), "today": rec.where(rec.now.timestamp())[0], "bg": _background(pts, days, center, TIME_SPREAD),
                            "minute": statistics.median(got[d] + off[d] for d in got),
                            "away": any(rec.state("presence", "house", rec.at(d, center + off[d])) == "away"
                                        for d in all_days)}
            if best is None:
                break
            best["echo"] = _echo(rec, room, state, best)
            for d, m in best["got"].items():
                left[d] = [x for x in left[d] if abs(x - m - best["off"][d]) > TIME_SPREAD]
            found.setdefault(name, []).append(best)
    return _both(room, state, found)


def _echo(rec: Record, room: str, state: str, b: dict[str, Any]) -> bool:
    """A light that goes off a set while after it came on follows its own start, not the time of day."""
    ons = rec.changes(room, "on")
    starts, holds = [], []
    for d, m in b["got"].items():
        at = rec.at(d, m + b["off"][d])
        i = bisect_right(ons, at) - 1
        if i >= 0:
            starts.append(m + b["off"][d] - (at - ons[i]) / 60)
            holds.append((at - ons[i]) / 60)
    return state == "off" and len(holds) > 2 and statistics.median(holds) < 120 \
        and statistics.median(abs(x - statistics.median(starts)) for x in starts) < 20


def _good(b: dict[str, Any], least: int, rate: float = RATE) -> bool:
    return not b["echo"] and _lately(b["got"], b["days"], b["today"]) and len(b["got"]) >= least and b["rate"] >= rate and b["rate"] - b["bg"] >= 0.4 \
        and _steady([d in b["got"] for d in b["days"]])


def _both(room: str, state: str, found: dict[str, list[dict[str, Any]]]) -> list[Habit]:
    """Weekdays and weekends each stand alone, or join as every day when they agree."""
    out: list[Habit] = []
    ends = list(found.get("weekends", []))
    for b in found.get("weekdays", []):
        if not _good(b, MIN_HITS):
            continue
        mate = next((w for w in ends if w["base"] == b["base"] and abs(w["center"] - b["center"]) <= TIME_SPREAD
                     and _good(w, 4, 0.6)), None)
        if mate is None:
            out.append(_time_habit(room, state, b, WEEKDAYS))
            continue
        ends.remove(mate)
        out.append(_time_habit(room, state, {**b, "got": {**b["got"], **mate["got"]}, "away": b["away"] or mate["away"],
                                             "days": [*b["days"], *mate["days"]]}, EVERY_DAY))
    return out + [_time_habit(room, state, w, WEEKEND) for w in ends if _good(w, MIN_WEEKEND, 0.75)]


def _time_habit(room: str, state: str, b: dict[str, Any], days: list[int]) -> Habit:
    five = int(round(b["center"] / 5) * 5)
    if b["base"] == "clock":  # 12:30 AM after a weekday is the next day's rule
        trigger: dict[str, Any] = {"type": "time", "at": _hm(five), "days": sorted((d + five // 1440) % 7 for d in days)}
    else:
        trigger = {"type": "sun", "event": b["base"], "offset_min": five, "days": list(days)}
    rate = len(b["got"]) / len(b["days"])
    return Habit({"trigger": trigger, "conditions": [{"type": "presence", "is": "home"}] if b["away"] else [],
                  "actions": [_light(room, state)], "skip_quiet": False},
                 len(b["got"]), len(b["days"]), int(b["minute"]) % 1440, score=rate + 0.004 * len(b["got"]) + PLAIN["time"],
                 parts=[(room, state == "on")], marks=[(d, d in b["got"]) for d in b["days"]])


def _light(room: str, state: str) -> dict[str, Any]:
    return {"type": "light", "room": room, "on": state == "on"}


# ------------------------------------------------------------------ one thing after another
@dataclass
class Chance:
    at: float
    day: date
    minute: int
    hit: bool
    wait: float = 0.0


def _chances(rec: Record, a: tuple[str, str, str], room: str, state: str, since: float) -> list[Chance]:
    before, after = REACH[(a[0], a[2])]
    changes = rec.changes(room, state)
    other = "off" if state == "on" else "on"
    out: list[Chance] = []
    last = 0.0
    for at, by in rec.edges.get(a, []):
        if at < since or a[0] in ("light", "switch") and by != "person":
            continue
        if at - last < 600:
            continue  # the same visit
        if rec.blind(at) or rec.state("light", room, at - before - 1) != other:
            continue  # already so, or the light couldn't be read: no chance to do it
        day, minute = rec.where(at)
        if holiday(day):
            continue
        last = at
        i = bisect_right(changes, at - before)
        hit = i < len(changes) and changes[i] <= at + after
        out.append(Chance(at, day, minute, hit, max(0.0, changes[i] - at) if hit else 0.0))
    return out


def _window(chances: list[Chance]) -> tuple[int, int] | None:
    """The stretch of the day where the light follows most reliably: hits earn, misses cost, the best run wins."""
    cost = -VISITS / (1 - VISITS)
    ordered = sorted(chances, key=lambda c: c.minute)
    best, total, start = (0.0, 0, 0), 0.0, 0
    for i, c in enumerate(ordered):
        if total <= 0:
            total, start = 0.0, i
        total += 1 if c.hit else cost
        if total > best[0]:
            best = (total, start, i)
    return (ordered[best[1]].minute, ordered[best[2]].minute) if best[0] else None


def _follows(rec: Record, a: tuple[str, str, str], room: str, state: str) -> list[Habit]:
    now = rec.now.timestamp()
    every = _chances(rec, a, room, state, now - WEEKEND_LOOK * 86400)
    recent = [c for c in every if c.at >= now - LOOK_DAYS * 86400]
    options = []
    for days, pool in ((EVERY_DAY, recent), (WEEKDAYS, [c for c in recent if c.day.weekday() in WEEKDAYS]),
                       (WEEKEND, [c for c in every if c.day.weekday() in WEEKEND])):
        for dark in (False, True) if state == "on" else (False,):
            h = _follow_habit(rec, a, room, state, days, dark, [c for c in pool if not dark or rec.dark(c.at)])
            if h:
                options.append(h)
    return options  # the surest for each part of the day is picked in _best


def _follow_habit(rec: Record, a: tuple[str, str, str], room: str, state: str, days: list[int], dark: bool,
                  pool: list[Chance]) -> Habit | None:
    least = MIN_WEEKEND if days == WEEKEND else MIN_HITS
    span = _window(pool) if sum(c.hit for c in pool) >= least else None
    if span is None:
        return None
    lo, hi = max(DAY_START, span[0] - 10), min(DAY_START + 1439, span[1] + 10)
    use = [c for c in pool if lo <= c.minute <= hi]
    hits = [c for c in use if c.hit]
    by_day: dict[date, bool] = {}
    for c in use:
        by_day[c.day] = by_day.get(c.day, False) or c.hit
    good = sum(by_day.values())
    rate = good / len(by_day)
    if good < least or rate < RATE or not _lately([d for d, hit in by_day.items() if hit], days, rec.where(rec.now.timestamp())[0]) \
            or len(hits) / len(use) < VISITS or not _steady([by_day[d] for d in sorted(by_day)]):
        return None
    if days == EVERY_DAY:  # it has to hold on both, or it is a weekday habit
        for group in (WEEKDAYS, WEEKEND):
            part = [c.hit for c in use if c.day.weekday() in group]
            if len(part) < 3 or sum(part) / len(part) < 0.6:
                return None
    # chance alone: how often the light changes that way in the same reach of a moment a little earlier or later
    before, after = REACH[(a[0], a[2])]
    changes, width = rec.changes(room, state), before + after
    luck = statistics.mean(bisect_right(changes, c.at + after + s) > bisect_right(changes, c.at - before + s)
                           for c in use for s in (-2 * width, -width, width, 2 * width))
    if len(hits) / len(use) < luck + 0.35:
        return None
    conds: list[dict[str, Any]] = [{"type": "device", "kind": "light", "id": room, "is": "off" if state == "on" else "on"}]
    if dark:
        conds.append({"type": "dark"})
    if hi - lo < 1080:
        conds.append({"type": "between", "start": _hm(lo // 5 * 5), "end": _hm((hi // 5 + 1) * 5)})
    if days != EVERY_DAY:
        conds.append({"type": "days", "days": list(days)})
    trigger: dict[str, Any] = {"type": "presence", "to": a[2]} if a[0] == "presence" else \
        {"type": "device", "kind": RULE_KIND[a[0]], "id": a[1], "to": a[2]}
    return Habit({"trigger": trigger, "conditions": conds, "actions": [_light(room, state)], "skip_quiet": False,
                  "cooldown_min": 30},
                 good, len(by_day), int(statistics.median(c.minute for c in hits)) % 1440, private=a[0] == "presence",
                 score=rate + 0.004 * good + (0.03 if days == EVERY_DAY else 0.0) - (0.05 if dark else 0.0)
                 + PLAIN.get(a[0], 0.0),
                 seconds=statistics.median(c.wait for c in hits), parts=[(room, state == "on")], marks=list(by_day.items()))


def days_of(rule: Mapping[str, Any]) -> list[int]:
    if rule["trigger"].get("days"):
        return list(rule["trigger"]["days"])
    return next((list(c["days"]) for c in rule["conditions"] if c["type"] == "days"), list(EVERY_DAY))


# ------------------------------------------------------------------ a home with no sensors
def _pc_start(rec: Record) -> list[Habit]:
    """The first time the PC is used each day. With a calendar connected, what's next can be on screen by then."""
    first: dict[date, list[float]] = {}
    for at, _ in rec.edges.get(("pc", "pc", "active"), []):
        d, m = rec.where(at)
        if d not in first and m >= DAY_START + 30:
            first[d] = [m]
    out = []
    for name, group in GROUPS.items():
        days = [d for d in rec.days(WEEKEND_LOOK if name == "weekends" else LOOK_DAYS, group)
                if not rec.blind(rec.at(d, 12 * 60))]
        center, got = _cluster(first, days, 45)
        least = MIN_WEEKEND if name == "weekends" else MIN_HITS
        if len(got) < least or len(got) / len(days) < 0.75 or not _steady([d in got for d in days]):
            continue
        lo, hi = min(got.values()) // 5 * 5, max(got.values()) // 5 * 5 + 10
        out.append(Habit({"trigger": {"type": "device", "kind": "pc", "id": "pc", "to": "active"},
                          "conditions": [{"type": "between", "start": _hm(lo), "end": _hm(hi)},
                                         {"type": "days", "days": list(group)}],
                          "actions": [{"type": "next_event"}], "skip_quiet": False, "cooldown_min": 720},
                         len(got), len(days), int(center) % 1440, score=len(got) / len(days),
                         marks=[(d, d in got) for d in days]))
    return out


# ------------------------------------------------------------------ all of it
def same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Two habits a person would call the same thing: the same light the same way, at about the same time of day."""
    def does(h: Mapping[str, Any]) -> set[tuple[Any, ...]]:
        return {(x["type"], x.get("room"), x.get("on")) for x in h["rule"]["actions"]}
    return bool(does(a) & does(b)) and _around(int(a["center"]), int(b["center"])) <= 180


def standing(past: Sequence[Mapping[str, Any]], one: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The past offers that still block asking about `one`, oldest first: one that a later offer moved away from no
    longer does, so a wake-up that moved and then came back is asked about again, once. A no stands for good."""
    if sum(same(one, p) and _around(int(one["center"]), int(p["center"])) < MOVE_MIN for p in past) >= 2:
        return list(past)  # it has been back to this time before: two habits taking turns, not a move
    return [p for i, p in enumerate(past) if p.get("answer") == "no" or not any(same(q, p) for q in past[i + 1:])]


def moved(new: Mapping[str, Any], old: Mapping[str, Any], events: Iterable[Mapping[str, Any]], now: datetime, *,
          lat: float | None = None, lon: float | None = None) -> bool:
    """The same light the same way, at a clearly different time, and the old time has stopped: a habit that moved for
    good (the wake-up an hour later), not a second habit. The app's own changes count as the old time holding, so a rule
    still doing it at the old time keeps it from looking stopped."""
    if not same(new, old) or _around(int(new["center"]), int(old["center"])) < MOVE_MIN \
            or "presence" in (new["rule"]["trigger"]["type"], old["rule"]["trigger"]["type"]):
        return False  # an arrival has no set time to move from: its middle just wanders with the days
    rec = Record(events, now, lat, lon)
    parts = [(a["room"], "on" if a.get("on", True) else "off") for a in old["rule"]["actions"] if a["type"] == "light"]
    days = [d for d in rec.days(14, days_of(old["rule"])) if not rec.blind(rec.at(d, int(old["center"])))]
    if len(days) < 4:
        return False
    times = sorted(at for room, state in parts for at, _ in rec.edges.get(("light", room, state), []))
    held = sum(bisect_right(times, rec.at(d, int(old["center"]) + 30)) > bisect_right(times, rec.at(d, int(old["center"]) - 30))
               for d in days)
    return held / len(days) < GONE


def find(events: Iterable[Mapping[str, Any]], now: datetime, *, lat: float | None = None, lon: float | None = None,
         rooms: Mapping[str, str] | None = None, calendar: bool = False) -> list[Habit]:
    """Every habit that passes the bar, the surest first."""
    rec = Record(events, now, lat, lon)
    if now.timestamp() - rec.first < MIN_DAYS * 86400:
        return []
    raw: list[Habit] = []
    sources = sorted(k for k in rec.edges if (k[0], k[2]) in REACH)
    for room in sorted({k for kind, k in rec.states if kind == "light"}):
        for state in ("on", "off"):
            if not rec.changes(room, state):
                continue
            mine = _timed(rec, room, state)
            for a in sources:
                if a[0] == "light" and a[1] == room or a[0] == "motion" and a[1] != room:
                    continue  # motion speaks for its own room only
                if state == "off" and (a[0], a[2]) not in TURNS_OFF or state == "on" and a[2] in ("away", "idle"):
                    continue
                mine += _follows(rec, a, room, state)
            raw += _best(mine)
    if calendar:
        raw += _pc_start(rec)
    out = _joined(raw)
    for h in out:
        h.rule = validate(h.rule)
        h.says, h.ask = words(h, rooms or {})
    return sorted(out, key=lambda h: h.score, reverse=True)


def _best(mine: list[Habit]) -> list[Habit]:
    """One explanation for each change of a light: the surest. Walking in and "at 6:40" are the same habit."""
    out: list[Habit] = []
    for h in sorted(mine, key=lambda x: x.score, reverse=True):
        if not any(_around(h.center, o.center) <= 120 and set(days_of(h.rule)) & set(days_of(o.rule)) for o in out):
            out.append(h)
    return out


def _joined(raw: list[Habit]) -> list[Habit]:
    """Lights that go together become one offer: the bedroom light comes on, the kitchen and the hall go off."""
    out: list[Habit] = []
    for h in sorted(raw, key=lambda x: x.score, reverse=True):
        t = h.rule["trigger"]
        for o in out:
            ot = o.rule["trigger"]
            alike = ot["type"] == t["type"] and _around(h.center, o.center) <= 10 if t["type"] in ("time", "sun") else \
                ot == t and _around(h.center, o.center) <= 60
            if alike and h.parts and o.parts and h.parts[0][1] == o.parts[0][1] and len(o.parts) < 4 \
                    and days_of(h.rule) == days_of(o.rule):
                o.rule["actions"] += h.rule["actions"]
                o.parts += h.parts
                o.rule["conditions"] = [c for c in o.rule["conditions"] if c.get("kind") != "light"]
                if h.hits / h.chances < o.hits / o.chances:  # the weaker light's count speaks for both
                    o.hits, o.chances, o.marks = h.hits, h.chances, h.marks
                break
        else:
            out.append(h)
    return out


# ------------------------------------------------------------------ plain words
def _count(n: int, of: int, days: list[int], center: int) -> str:
    part = "mornings" if 240 <= center < 720 else "afternoons" if 720 <= center < 1020 else \
        "evenings" if 1020 <= center < 1290 else "nights"
    kind = "weekday " if len(days) == 5 else "weekend " if len(days) == 2 else ""
    return f"{n} {kind}{part} of {of}"


def words(h: Habit, rooms: Mapping[str, str]) -> tuple[str, str]:
    """(the evidence, the question). It never says who."""
    def name(key: str) -> str:
        return rooms.get(key, key.replace("_", " ")).lower()

    t = h.rule["trigger"]
    count = _count(h.hits, h.chances, days_of(h.rule), h.center)
    if not h.parts:
        return f"The PC is first used around {clock(_hm(h.center // 5 * 5))}, {count}.", \
            "Want what's next on your calendar on screen then?"
    lights = [name(r) for r, _ in h.parts]
    listed = lights[0] if len(lights) == 1 else ", ".join(lights[:-1]) + " and " + lights[-1]
    what = f"The {listed} light{'s go' if len(lights) > 1 else ' goes'} {'on' if h.parts[0][1] else 'off'}"
    if t["type"] == "time":
        how = f"around {clock(t['at'])}"
    elif t["type"] == "sun":
        off = t["offset_min"]
        how = f"around {t['event']}" if abs(off) < 10 else \
            f"about {abs(off)} minutes {'before' if off < 0 else 'after'} {t['event']}"
    elif t["type"] == "presence":
        how = "when someone gets home" if t["to"] == "home" else "when the house empties"
        count = f"{h.hits} days of {h.chances}"
    else:
        wait = "within a minute" if h.seconds <= 60 else f"within {int(h.seconds // 60) + 1} minutes"
        cause = {"motion": "someone walking in", "contact": f"the {name(t['id'])} opening",
                 "light": f"the {name(t['id'])} light going {t['to']}", "plug": f"the {name(t['id'])} plug going {t['to']}",
                 "pc": "the PC waking up"}[t["kind"]]
        if t["kind"] == "pc" and t["to"] == "idle":
            cause = "the PC going idle"
        how = f"{wait} of {cause}"
    return f"{what} {how}, {count}.", "Want me to take that?"
