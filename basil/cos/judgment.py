"""The morning judgment: the three things worth saying this morning, across every domain.

Everything the daily briefing gathers (recovery, calendar, weather, inbox, house) plus his own goals is turned into
candidates, one sentence each, and ranked by consequence and by how soon it matters. Only what he can't easily see
himself is a candidate: a normal night, a calendar he can read, today's high and low, and a locked house say nothing.
The top three are the HUD card; the same three sentences are the spoken version, said only while the house is sure
he's alone (``alone.Alone``). It happens once a day, at the first motion after quiet hours end or at his first HUD
open, and never between 9 PM and 8 AM.

Nothing here is phrased by the model: each sentence is built from numbers and names in the data, so the wording
rules (no judgment words, no stock reminders, nothing about a run he dropped) are checked in code.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from ..nagfilter import strip_nags
from .closeness import DROPPED
from .pushes import quiet

log = logging.getLogger(__name__)

DAY_KEY = "judgment.day"
CARD_KEY = "judgment.card"
TOP = 3
SPEAK_UNTIL = 12  # it's a morning word: after noon the card still shows, nothing is said
SOON_MIN = 90  # a first event this close is worth saying; later ones he can read on his calendar
LOW_READINESS = 55
SHORT_NIGHT_H = 1.25  # hours under his own week's average before a night is worth a word
LOW_BATTERY = 15
# words that judge him or his plans, and stock reminders: a sentence with one is left out, never reworded
BANNED = re.compile(r"\b(stale|broken|neglected|behind|should|must|poor|bad|lazy|slack\w*|you failed|"
                    r"you'?re failing|finally|don'?t forget|remember to|make sure|you need to)\b", re.I)
WEATHER_KINDS = {"weather", "route_weather"}
# not "event": "X in 20 min" goes out of date on an all-day card, and the first-event line already covers it
CALENDAR_KINDS = {"conflict", "flight", "deadline"}
WATCHED = {"lock", "cover", "camera"}  # Home Assistant devices worth a word when they stop answering
HOUSE_NOW = {"home:link", "home:open", "home:unread", "home:offline"}  # true when read, maybe not an hour later
# a period after a title or a single letter ("Dr. Lee", "St. Paul", "p.m. today") doesn't end a sentence
_END = re.compile(r"[.!?]+$|(?<!\bDr)(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bMt)(?<!\bSt)(?<!\bvs)(?<!\b[A-Za-z])\.\s+"
                  r"|[!?]+\s+|[.!?]{2,}\s+")
_REPLY = re.compile(r"^(\s*(re|fwd?)\s*:\s*)+", re.I)  # mail clients' prefixes, noise when read aloud


def one(text: str) -> str:
    """One clean sentence, or "" when the words break a rule."""
    text = " ".join(str(text or "").replace(" · ", ", ").split())
    text = _END.sub("; ", text).strip("; ").strip()
    if not text or BANNED.search(text) or DROPPED.search(text) or strip_nags(text + ".", "morning") != text + ".":
        return ""
    return text[0].upper() + text[1:] + "."


def mail_subject(raw: Any) -> str:
    """A subject as it's said: no reply prefixes."""
    return _REPLY.sub("", str(raw or "")) or "no subject"


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00", "")


def _door(key: str) -> str:
    """A lock's or contact sensor's key ("front", "garage_entry") as words."""
    name = key.replace("_", " ")
    return name if name.endswith("door") else f"{name} door"


def _item(domain: str, text: str, consequence: int, hours: float, key: str = "",
          plain: str = "") -> dict[str, Any] | None:
    """``plain`` is the same news without the quoted title, for when someone else's words trip a rule
    ("You must bring ID" as an event name). A dropped subject stays unsaid either way."""
    said = one(text) or ("" if DROPPED.search(text) else one(plain))
    if not said:
        return None
    # consequence leads; inside twelve hours, sooner counts for more
    score = consequence * 20 + max(0.0, 12.0 - max(0.0, hours)) * 4
    return {"domain": domain, "text": said, "score": round(score, 1), "key": key or domain}


def _until(item: dict[str, Any] | None, source: dict[str, Any]) -> dict[str, Any] | None:
    """A flight that has left, a clash or a plan's weather that has passed comes off the card."""
    if item and source.get("ends"):
        item["until"] = source["ends"]
    return item


def _health(data: dict[str, Any], now: datetime) -> list[Any]:
    health = data.get("health") or {}
    latest, readiness = health.get("latest") or {}, health.get("readiness") or {}
    day = str(latest.get("date") or "")[:10]
    if day not in (now.date().isoformat(), (now.date() - timedelta(days=1)).isoformat()):
        return []  # an older row isn't last night
    score, slept = readiness.get("score"), latest.get("sleep_hours")
    usual = (health.get("baseline_7d") or {}).get("sleep_hours")
    low = score is not None and score < LOW_READINESS
    short = bool(slept and usual and usual - slept >= SHORT_NIGHT_H)
    if not (low or short):
        return []
    parts = [f"readiness is {round(score)}"] if low else []
    if short:
        parts.append(f"you slept {slept:.1f} hours, {usual - slept:.1f} under your week's average")
    # before the watch syncs the newest row is yesterday's: never pass it off as last night
    as_of = "" if day == now.date().isoformat() else "As of yesterday, "
    return [_item("recovery", as_of + " and ".join(parts), 4 if low and score < 40 else 3 if low else 2, 1,
                  "recovery")]


def _calendar(data: dict[str, Any], now: datetime) -> list[Any]:
    out: list[Any] = []
    timed = []
    for e in data.get("calendar") or []:
        try:
            start = datetime.fromisoformat(e["start"])
        except (KeyError, TypeError, ValueError):
            continue
        if not e.get("all_day") and start > now:
            timed.append((start, e))
    if timed:
        start, first = min(timed, key=lambda t: t[0])
        minutes = round((start - now).total_seconds() / 60)
        if minutes <= SOON_MIN:
            item = _item("calendar", f"{first.get('title') or 'Your first event'} starts at {_clock(start)}, "
                                     f"{minutes} minute{'' if minutes == 1 else 's'} from now", 4,
                         minutes / 60, "calendar:first",
                         f"Your first event starts at {_clock(start)}, "
                         f"{minutes} minute{'' if minutes == 1 else 's'} from now")
            if item:  # the card stays up all day: no countdown on it, and the line leaves once the event starts
                item["card"] = re.sub(r", \d+ minutes? from now\.$", ".", item["text"])
                item["until"] = start.isoformat()
                out.append(item)
    for i in data.get("heads_up") or []:
        if i.get("kind") in CALENDAR_KINDS:
            out.append(_until(_item("calendar", i.get("short") or i.get("text") or "", 4,
                                    2 if i.get("urgent") else 7, f"calendar:{i.get('key') or i.get('text')}"), i))
    return out


def _hard_dates(data: dict[str, Any], now: datetime) -> list[Any]:
    """A fixed date inside three days (a filing, a flight) is news; a goal's soft date never is."""
    loops = [lp for lp in (data.get("open_loops") or {}).get("hard_soon") or []
             if lp.get("hard") and lp.get("due")]
    if not loops:
        return []
    today = now.date()
    try:
        loops.sort(key=lambda lp: lp["due"])
        days = (datetime.fromisoformat(loops[0]["due"][:10]).date() - today).days
    except ValueError:
        return []
    when = "today" if days <= 0 else "tomorrow" if days == 1 else f"in {days} days"
    more = f", plus {len(loops) - 1} more fixed date{'s' if len(loops) > 2 else ''} this week" if len(loops) > 1 else ""
    what = str(loops[0].get("what") or "").strip()
    return [_item("deadlines", f"{what} is due {when}{more}", 4, max(days, 0) * 24, "deadlines:hard",
                  f"A fixed date is due {when}{more}")]


def _hm(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    if not h:
        return f"{m} minutes"
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m} minutes" if m else "")


def _fit(data: dict[str, Any], now: datetime) -> list[Any]:
    """Today's sized tasks against the free hours left on the calendar. Silent when they fit, when nothing is
    sized, or when the calendar couldn't be read (never a guess). Names what slides: the farthest-off, biggest first."""
    tasks = [t for t in data.get("due_today") or [] if (t.get("minutes") or 0) > 0]
    if not tasks or "calendar" not in data:
        return []
    from .weekend import free_blocks

    blocks = free_blocks(now.date(), data["calendar"] or [], now.tzinfo, not_before=now)
    free = round(sum((b - a).total_seconds() for a, b in blocks) / 60)
    need = sum(int(t["minutes"]) for t in tasks)
    if need <= free:
        return []
    keep, slide = sorted(tasks, key=lambda t: (str(t.get("due") or ""), int(t["minutes"]))), []
    while keep and need > free:  # the latest due, then the biggest, goes first
        out = max(keep, key=lambda t: (str(t.get("due") or ""), int(t["minutes"])))
        keep.remove(out)
        slide.append(out)
        need -= int(out["minutes"])
    names = str(slide[0].get("title") or "one task") + (f" and {len(slide) - 1} more" if len(slide) > 1 else "")
    total = sum(int(t["minutes"]) for t in tasks)
    return [_item("load", f"Today's tasks add up to {_hm(total)} and the calendar leaves {_hm(free)} free, "
                          f"so {names} slides", 3, 6, "load:fit",
                  f"Today's tasks add up to {_hm(total)} and the calendar leaves {_hm(free)} free")]


def _weather(data: dict[str, Any], now: datetime) -> list[Any]:
    # the heads-up only lists weather that touches a plan or the drive; today's high and low he can see
    return [_until(_item("weather", i.get("short") or i.get("text") or "", 4 if i.get("urgent") else 3,
                         2 if i.get("urgent") else 7, f"weather:{i.get('key') or i.get('text')}"), i)
            for i in data.get("heads_up") or [] if i.get("kind") in WEATHER_KINDS]


def _inbox(data: dict[str, Any], now: datetime) -> list[Any]:
    out: list[Any] = []
    waiting = (data.get("tasks") or {}).get("waiting_on_you") or []
    if waiting:
        n = len(waiting)
        count = f"{n} decision{'s wait' if n != 1 else ' waits'} on you"
        lead = f"{count}: " if n == 1 else f"{count}, first: "  # one thing has no "first"
        out.append(_item("inbox", lead + str(waiting[0].get("title", "")), 3, 5, "inbox:tasks", count))
    # a note to self or mail he's already opened isn't news to him
    mails = [m for m in data.get("email") or []
             if m.get("important") and m.get("unread", True) and not m.get("from_me")]
    if mails:
        n, m = len(mails), mails[0]
        lead = "Mail that looks like it needs you" if n == 1 else f"{n} emails look like they need you, first"
        out.append(_item("inbox", f"{lead}: {m.get('from') or 'someone'} about {mail_subject(m.get('subject'))}",
                         3, 6, "inbox:mail",
                         "Mail that looks like it needs you" if n == 1 else f"{n} emails look like they need you"))
    steps = (data.get("inbox_steps") or {}).get("emails_waiting")
    if steps:
        out.append(_item("inbox", f"{steps} email{'s have' if steps != 1 else ' has'} suggested steps waiting "
                                  "for your yes", 2, 8, "inbox:steps"))
    return out


def _home(data: dict[str, Any], now: datetime, states: dict[str, Any] | None = None) -> list[Any]:
    out: list[Any] = []
    house = data.get("house")
    if house is not None:  # absent while the house is the simulator
        if house.get("connected") is False:
            out.append(_item("home", "The house isn't connected, so doors and locks are unread", 3, 2, "home:link"))
        else:
            locks, doors = house.get("locks") or {}, house.get("doors") or {}
            is_open = (["the garage is open"] if house.get("garage") == "OPEN" else []) + \
                [f"the {_door(d)} is unlocked" for d, s in locks.items() if s == "UNLOCKED"] + \
                [f"the {_door(d)} is open" for d, s in doors.items() if s == "OPEN"]
            if is_open:
                out.append(_item("home", " and ".join(is_open), 4, 0, "home:open"))
            unread = [f"the {_door(d)}" for d in dict.fromkeys(
                          k for src in (locks, doors) for k, s in src.items() if s == "unknown")] + \
                (["the garage"] if house.get("garage") == "unknown" else [])
            if unread:
                out.append(_item("home", f"I can't read {' or '.join(unread)}", 3, 3, "home:unread"))
    low, offline = [], []
    for entity, s in (states or {}).items():
        attrs, state = s.get("attributes") or {}, str(s.get("state", ""))
        name = str(attrs.get("friendly_name") or entity.split(".", 1)[-1].replace("_", " "))
        if attrs.get("device_class") == "battery" and entity.startswith("sensor."):
            try:
                if float(state) <= LOW_BATTERY:
                    low.append((float(state), name))
            except ValueError:
                pass
        elif state == "unavailable" and entity.split(".", 1)[0] in WATCHED:
            offline.append(name)
    if offline:
        more = f" and {len(offline) - 1} more" if len(offline) > 1 else ""
        out.append(_item("home", f"{sorted(offline)[0]}{more} went offline", 3, 4, "home:offline"))
    if low:
        level, name = min(low)
        more = f", and {len(low) - 1} more {'is' if len(low) == 2 else 'are'} low" if len(low) > 1 else ""
        out.append(_item("home", f"{name} is at {round(level)}%{more}", 3 if level <= 5 else 2, 10, "home:battery"))
    if data.get("not_checked"):
        from ..unchecked import clause

        out.append(_item("home", clause(data["not_checked"]), 2, 9, "home:unchecked"))
    return out


def _goal(push: dict[str, Any] | None) -> list[Any]:
    if not push or not push.get("say"):
        return []
    nxt = str(push.get("next") or "") if push["kind"] == "push" else ""  # a win's next notch is in its line already
    if nxt.startswith("Today "):  # only "today" drops its capital: an open slot can start with a weekday
        nxt = "t" + nxt[1:]
    text = push["say"].rstrip(".") + (f"; {nxt}" if nxt else "")
    return [_item("goals", text, 3 if push["kind"] == "push" else 2, 8, f"goals:{push['goal']}")]


def candidates(data: dict[str, Any], now: datetime, push: dict[str, Any] | None = None,
               states: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Everything worth saying this morning, unranked. Routine things never become a candidate."""
    found = [*_health(data, now), *_calendar(data, now), *_hard_dates(data, now), *_fit(data, now), *_weather(data, now), *_inbox(data, now),
             *_home(data, now, states), *_goal(push)]
    seen: set[str] = set()
    return [c for c in found if c and not (c["key"] in seen or seen.add(c["key"]))]


def pick(found: list[dict[str, Any]], top: int = TOP) -> list[dict[str, Any]]:
    """The top few by consequence and time, one line per domain so three things means three parts of his day.
    A tie keeps the order the domains are listed in."""
    best: dict[str, dict[str, Any]] = {}
    for c in sorted(found, key=lambda c: -c["score"]):
        best.setdefault(c["domain"], c)
    return list(best.values())[:top]


def spoken(items: list[dict[str, Any]]) -> str:
    return " ".join(i["text"] for i in items[:TOP])


class MorningJudgment:
    def __init__(self, db: Any, clock: Any, briefing: Any, pushes: Any = None, alone: Any = None,
                 speak: Any = None, home: Any = None, bus: Any = None) -> None:
        self.db, self.clock, self.briefing, self.pushes = db, clock, briefing, pushes
        self.alone, self.speak, self.home, self.bus = alone, speak, home, bus
        self.fits: Any = None  # WhatFits: the sized tasks due today, for "does it fit"
        self.patterns: Any = None  # insights.patterns.WeeklyPattern: a new health pattern, at most once a week

    def card(self) -> dict[str, Any] | None:
        """Today's judgment once it's been made; None before."""
        if self.db.get_setting(DAY_KEY, "") != self.clock.now().date().isoformat():
            return None
        try:
            card = json.loads(self.db.get_setting(CARD_KEY, "") or "null")
        except ValueError:
            return None
        if card:
            now = self.clock.now()
            card["items"] = [i for i in card["items"]
                             if "until" not in i or datetime.fromisoformat(i["until"]) > now]
        return card

    def due(self) -> bool:
        """Cheap enough for every motion event: not in quiet hours, and not made yet today."""
        now = self.clock.now()
        return not quiet(now) and self.db.get_setting(DAY_KEY, "") != now.date().isoformat()

    async def build(self) -> dict[str, Any]:
        now = self.clock.now()
        data = await self.briefing.gather()
        if self.fits is not None:
            try:  # only real estimates (plan steps, coursework), due today or earlier
                today = now.date()
                data["due_today"] = [{"title": o["title"], "minutes": o["minutes"], "due": o["due"].isoformat()}
                                     for o in await self.fits.options()
                                     if o["kind"] in ("plan", "course") and o["minutes"] and o["due"] and o["due"] <= today]
            except Exception:  # noqa: BLE001 - no fit line beats a wrong one
                log.debug("morning judgment: fit skipped", exc_info=True)
        push = None
        if self.pushes is not None:
            try:
                push = await self.pushes.next(mark=False)
            except Exception:  # noqa: BLE001 - no goal line beats a wrong one
                log.debug("morning judgment: goals skipped", exc_info=True)
        pattern = None
        if self.patterns is not None:
            try:
                pattern = await self.patterns.next()
            except Exception:  # noqa: BLE001 - no pattern line beats a wrong one
                log.debug("morning judgment: patterns skipped", exc_info=True)
        found = candidates(data, now, push, getattr(self.home, "states", None))
        if pattern:  # the lowest consequence: it fills a free slot, never pushes out today's news
            found.append(_item("patterns", pattern["brief"], 1, 12, f"patterns:{pattern['key']}"))
        items = pick([f for f in found if f])
        if push and any(i["domain"] == "goals" for i in items):
            await self.pushes.next()  # it's being said: the once-a-day and back-off rules count it
        if pattern and any(i["domain"] == "patterns" for i in items):
            self.patterns.mark(pattern)
        return {"day": now.date().isoformat(), "at": now.isoformat(timespec="minutes"), "said": False,
                "items": [{"domain": i["domain"], "score": i["score"],
                           # a door can be shut a minute later and the card stays up all day: say when it was read
                           "text": f"As of {_clock(now)}: {i['text']}" if i["key"] in HOUSE_NOW
                           else i.get("card", i["text"]),
                           **({"until": i["until"]} if "until" in i else {})} for i in items],
                "spoken": spoken(items)}

    async def fire(self, room: str | None = None, speak: bool = True) -> dict[str, Any] | None:
        """Make today's judgment if it's due, and say it when that's allowed. Returns today's card, or None in
        quiet hours."""
        if not self.due():
            return None if quiet(self.clock.now()) else self.card()
        day = self.clock.now().date().isoformat()
        self.db.set_setting(DAY_KEY, day)  # stamped first: a second motion event never builds it twice
        self.db.set_setting(CARD_KEY, "null")
        try:
            card = await self.build()
        except Exception:  # noqa: BLE001 - shortcut: a morning that can't be read has no card that day, not a retry
            log.exception("morning judgment failed")  # on every motion event; retry on a timer if this ever fires
            return None
        why = "the HUD asked" if not speak else "nothing to say" if not card["spoken"] else ""
        if not why and self.clock.now().hour >= SPEAK_UNTIL:
            why = "past noon"
        if not why and (self.speak is None or self.alone is None):
            why = "no voice or no way to tell who's home"
        if not why:
            try:
                read = await self.alone.read(room)
            except Exception as exc:  # noqa: BLE001 - any doubt is discreet
                read = {"alone": False, "reason": f"discreet: couldn't tell ({type(exc).__name__})"}
            if read.get("alone") is True:
                try:
                    await self.speak(card["spoken"], room)
                    card["said"] = True
                except Exception:  # noqa: BLE001 - it's still on the HUD
                    log.exception("speaking the morning judgment failed")
            why = str(read.get("reason", ""))
        log.debug("morning judgment: %s (%s)", "said" if card["said"] else "card only", why)
        self.db.set_setting(CARD_KEY, json.dumps(card))
        if self.bus is not None:
            await self.bus.publish("judgment.ready", card)
        return card
