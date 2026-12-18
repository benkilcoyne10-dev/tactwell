"""Wake light: one chosen light or plug comes on gently in the morning, at a time worked out from last night.

Off until the user turns it on and picks the light. Each morning, for each person set up (one or two):

* Fell asleep: the sleep start the watch reports for last night, if it has synced; else the last bedroom movement
  after 9 PM that is followed by 90 quiet minutes in every room with a motion sensor; else 11 PM.
* Wake time: that plus the hours the person asked for, inside their window. After several short nights it adds
  a little (15 or 30 minutes), still inside the window. An early first calendar event pulls it earlier (the
  morning plan's wake-up when there is one, else an hour before), but never more than an hour before the window.
* Restless: two bedroom movements within 10 minutes in the half hour before the wake time start it then.
* A light that can dim brightens over 5 minutes; a plug is just switched on. It goes off 10 minutes later,
  also when the app was stopped in between (the next look switches it off, whatever the day or hour).
* Nothing happens when the person said "not tomorrow", when nobody is home, when they are already up (the light
  is already on, or movement outside the bedroom), or when the light is shared and already came on for the other
  person.

It does not track sleep stages or cycles. It uses the sleep start the watch reports and simple signs of
restlessness, nothing else, and it makes no health claims.

This file is the pure part: plain data in, a plan and a decision out, no clock, network or device. The runner
that reads the house and switches the light is ``wakelight_run.py``.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any

UTC = timezone.utc

EVENING = time(21, 0)          # bedroom motion is read from 9 PM
QUIET_MIN = 90                 # this long with no movement anywhere counts as settled down: someone awake in a room
                               # without a sensor still leaves gaps of more than 45 minutes
DEFAULT_ASLEEP = time(23, 0)   # used when nothing else is known
EARLY_MIN = 30                 # restlessness may start the light this much before the wake time
ON_MAX_MIN = 10                # the light is never left on longer than this
RAMP_MAX_MIN = 5               # brightening is done halfway, so it is at full for the rest
PAIR_MIN = 10                  # two bedroom movements this close count as restless
SHORT_MARGIN_H = 0.75          # a night this far under the asked-for hours counts as short
LOOK_BACK = 4                  # nights looked at for a short-night run
EXTRA_FOR = {2: 15, 3: 30, 4: 30}  # short nights out of the last four -> extra minutes
EVENT_LEAD_MIN = 60            # without a morning plan, wake this long before the first event
EARLIER_LIMIT_MIN = 60         # the calendar never pulls the wake-up more than this before the window
EVENT_FROM = time(4, 0)        # events before 4 AM are last night's business, not this morning's
TOO_EARLY_STEP = 10            # "that was too early" moves later wake-ups this much
TOO_EARLY_MAX = 30             # ...up to this much in all
UNTIL_EARLIEST, UNTIL_LATEST = time(4, 0), time(12, 0)
MISSED_AFTER_MIN = 30          # the app wasn't running: past the window end by this much, the morning is over
UP_LOOK_MIN = 60               # movement outside the bedroom this long before the earliest wake-up means up
WATCH_FROM = time(18, 0)       # a watch sleep start must be after 6 PM the evening before


# ------------------------------------------------------------------ time helpers
def as_utc(moment: datetime) -> datetime:
    """Every sum is done in UTC, so a clock change never adds or loses an hour."""
    if moment.tzinfo is None:
        raise ValueError("times must carry their time zone")
    return moment.astimezone(UTC)


def hm(text: str) -> time:
    m = re.fullmatch(r"\s*([01]?\d|2[0-3]):([0-5]\d)\s*", str(text))
    if not m:
        raise ValueError(f"not a time like 06:30: {text!r}")
    return time(int(m.group(1)), int(m.group(2)))


def local_at(day: date, at: time, tz: tzinfo) -> datetime:
    """That wall-clock time on that day, as UTC. A time in a spring-forward gap moves on by the gap."""
    return datetime(day.year, day.month, day.day, at.hour, at.minute, tzinfo=tz).astimezone(UTC)


def clock(moment: datetime | None, tz: tzinfo) -> str:
    """6:40 AM, as said out loud."""
    if moment is None:
        return "unknown"
    return moment.astimezone(tz).strftime("%I:%M %p").lstrip("0")


def minutes(n: float) -> str:
    n = int(round(n))
    return f"{n} minute" + ("" if n == 1 else "s")


def hours_text(h: float) -> str:
    whole, part = divmod(int(round(h * 60)), 60)
    return f"{whole} hours" + (f" {part} minutes" if part else "")


# ------------------------------------------------------------------ data
@dataclass
class Profile:
    """One person's wake-up. ``entity`` is a Home Assistant light or switch id (light.x, switch.x), or
    ``room:<key>`` for a room light on the simulator, a Hue bridge or Kasa devices."""

    name: str
    entity: str
    window_start: str = "06:30"
    window_end: str = "08:30"
    sleep_hours: float = 8.0
    bedroom: str = "bedroom"
    up_rooms: list[str] | None = None   # None: every other room, but only when one person is set up
    watch: bool = True                  # this person's watch (the app's Garmin) reports their sleep
    calendar: bool = True               # the app's calendar is this person's
    presence: bool = True               # the app's phone presence is this person's
    dimmable: bool | None = None        # None: ask the device
    ramp_minutes: int = RAMP_MAX_MIN
    stay_on_minutes: int = ON_MAX_MIN
    later_minutes: int = 0              # from "that was too early"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        known = {k: data[k] for k in asdict(cls("x", "x")) if k in data}
        p = cls(**known)
        p.stay_on_minutes = min(int(p.stay_on_minutes), ON_MAX_MIN)  # a wake-up saved before 0.2 had 25 and 10
        p.ramp_minutes = min(int(p.ramp_minutes), RAMP_MAX_MIN)
        p.check()
        return p

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def check(self) -> None:
        if not str(self.name).strip():
            raise ValueError("each wake-up needs a name")
        if not entity_ok(self.entity):
            raise ValueError(f"{self.entity!r} isn't a light or plug the wake light may use")
        start, end = hm(self.window_start), hm(self.window_end)
        if not (time(3, 0) <= start < end <= time(12, 0)):
            raise ValueError("the window has to start after 3 AM and end by noon, start first")
        if not 4 <= float(self.sleep_hours) <= 11:
            raise ValueError("the hours asked for are 4 to 11")
        if not 0 <= int(self.ramp_minutes) <= RAMP_MAX_MIN or not 5 <= int(self.stay_on_minutes) <= ON_MAX_MIN:
            raise ValueError(f"brightening takes 0 to {RAMP_MAX_MIN} minutes and the light stays on 5 to {ON_MAX_MIN}")
        self.later_minutes = max(0, min(TOO_EARLY_MAX, int(self.later_minutes)))


_NEVER_WORDS = re.compile(r"lock|garage|gate|door|alarm|siren|valve|heater|oven|stove|kettle|iron", re.I)


def entity_ok(entity: str) -> bool:
    """Only a light, a plug-type switch, or a room's light. Never anything that opens, locks, heats or alarms,
    even when it is wired as a switch."""
    entity = str(entity or "").strip()
    if entity.startswith("room:"):
        return bool(re.fullmatch(r"room:[a-z0-9_]+", entity))
    m = re.fullmatch(r"(light|switch)\.([a-z0-9_]+)", entity)
    return bool(m) and not (m.group(1) == "switch" and _NEVER_WORDS.search(m.group(2)))


@dataclass
class Night:
    """What is known about one person's night, for the morning of ``day``. Times are aware datetimes."""

    day: date
    tz: tzinfo
    watch_asleep: datetime | None = None
    motion: list[tuple[str, datetime]] = field(default_factory=list)  # (room, when a movement started)
    recent_hours: list[float] = field(default_factory=list)           # nights before this one, newest first
    recent_from: str = ""                                             # "your watch" / "my own records"
    first_event: tuple[datetime, str] | None = None
    plan_wake: datetime | None = None   # the morning plan's wake-up for that event, from the user's own steps
    sunrise: datetime | None = None
    sunrise_lamp_same: bool = False     # the sunrise lamp automation is on for this same light
    skip: bool = False                  # "not tomorrow"
    until: str = ""                     # "let me sleep until 8" -> "08:00"
    away: bool = False
    up_rooms: list[str] = field(default_factory=list)


@dataclass
class Plan:
    day: date
    asleep: datetime
    asleep_from: str        # "watch", "motion" or "default"
    target: datetime
    early_start: datetime
    window_start: datetime
    window_end: datetime
    up_from: datetime
    extra_minutes: int
    reasons: list[str]
    tight: str = ""         # the calendar wanted earlier than the limit allows


def asleep_from_motion(motion: list[tuple[str, datetime]], room: str, evening: datetime,
                       now: datetime) -> datetime | None:
    """The first bedroom movement after 9 PM that is followed by QUIET_MIN with no movement in any room (None: not
    yet). Every room counts, not the bedroom alone: someone up in the living room has a still bedroom too. With only a
    bedroom sensor, that is the bedroom.

    Counted from a movement, so an empty bedroom from 9 to 10 PM isn't taken for sleep."""
    quiet = timedelta(minutes=QUIET_MIN)
    every = sorted(as_utc(t) for _, t in motion if as_utc(t) >= evening)
    for when in sorted(as_utc(t) for r, t in motion if r == room and as_utc(t) >= evening):
        after = next((t for t in every if t > when), None)
        if (after if after is not None else now) - when >= quiet:
            return when
    return None


def fell_asleep(profile: Profile, night: Night, now: datetime) -> tuple[datetime, str, str]:
    tz = night.tz
    evening = local_at(night.day - timedelta(days=1), EVENING, tz)
    lo = local_at(night.day - timedelta(days=1), WATCH_FROM, tz)
    hi = min(as_utc(now), local_at(night.day, hm(profile.window_end), tz))
    if night.watch_asleep is not None and lo <= as_utc(night.watch_asleep) <= hi:
        t = as_utc(night.watch_asleep)
        return t, "watch", f"Your watch reported you fell asleep at {clock(t, tz)}."
    found = asleep_from_motion(night.motion, profile.bedroom, evening, as_utc(now))
    if found is not None:
        return found, "motion", (f"Going by the {profile.bedroom.replace('_', ' ')} motion sensor, you settled down "
                                 f"at about {clock(found, tz)} (its last movement before {QUIET_MIN} quiet minutes in the house, "
                                 "after 9 PM).")
    t = local_at(night.day - timedelta(days=1), DEFAULT_ASLEEP, tz)
    return t, "default", "I had nothing to go on for when you fell asleep, so I counted from 11 PM."


def short_run(profile: Profile, recent: list[float]) -> tuple[int, int, int]:
    """(extra minutes, short nights, nights looked at) from the last few nights."""
    nights = [h for h in recent[:LOOK_BACK] if h is not None and h > 0]
    if len(nights) < 2:
        return 0, 0, len(nights)
    short = sum(1 for h in nights if h < float(profile.sleep_hours) - SHORT_MARGIN_H)
    return EXTRA_FOR.get(short, 0), short, len(nights)


def plan_morning(profile: Profile, night: Night, now: datetime) -> Plan:
    """The wake time for ``night.day`` and the plain reasons for it, in order."""
    tz = night.tz
    asleep, source, said = fell_asleep(profile, night, now)
    reasons = [said]
    need = timedelta(hours=float(profile.sleep_hours))
    target = asleep + need
    reasons.append(f"{hours_text(float(profile.sleep_hours))} after that (your setting) is {clock(target, tz)}.")
    extra, short, looked = short_run(profile, night.recent_hours)
    if extra:
        target += timedelta(minutes=extra)
        reasons.append(f"You've had {short} short nights out of the last {looked} ({night.recent_from or 'records'}), "
                       f"so I added {minutes(extra)}.")
    later = int(profile.later_minutes)
    if later:
        target += timedelta(minutes=later)
        reasons.append(f"You told me wake-ups were too early, so it's {minutes(later)} later than that.")
    w_start = local_at(night.day, hm(profile.window_start), tz)
    w_end = local_at(night.day, hm(profile.window_end), tz)
    floor = w_start + timedelta(minutes=later)
    if floor > w_end:
        floor = w_end
    if target < floor:
        target = floor
        reasons.append(f"That's before your window opens, so {clock(target, tz)}.")
    elif target > w_end:
        target = w_end
        reasons.append(f"That's after your window closes, so {clock(target, tz)} at the latest.")
    tight = ""
    limit = w_start - timedelta(minutes=EARLIER_LIMIT_MIN)
    if night.until:
        until = local_at(night.day, hm(night.until), tz)
        target = until
        reasons.append(f"You asked me to let you sleep until {clock(until, tz)}, so I waited until then.")
        if night.first_event is not None and as_utc(night.first_event[0]) < until + timedelta(minutes=EVENT_LEAD_MIN):
            reasons.append(f"Your calendar has {night.first_event[1]} at {clock(night.first_event[0], tz)}; "
                           "you asked for the later time, so I kept it.")
    elif night.first_event is not None:
        start, title = as_utc(night.first_event[0]), night.first_event[1]
        if night.plan_wake is not None and as_utc(night.plan_wake) < start:
            latest, how = as_utc(night.plan_wake), "your morning plan has you up at"
        else:
            latest, how = start - timedelta(minutes=EVENT_LEAD_MIN), f"{EVENT_LEAD_MIN} minutes before that is"
        if latest < target:
            if latest >= limit:
                target = latest
                reasons.append(f"{title} is at {clock(start, tz)} and {how} {clock(latest, tz)}, so I made it "
                               f"{clock(target, tz)}.")
            else:
                target = limit
                tight = (f"{title} is at {clock(start, tz)}; {how} {clock(latest, tz)}, but I never go more than "
                         f"{minutes(EARLIER_LIMIT_MIN)} before your window, so {clock(limit, tz)} is as early as I went.")
                reasons.append(tight)
    if night.until or target < w_start:
        early = target
    else:
        early = max(target - timedelta(minutes=EARLY_MIN), w_start)
    up_from = min(target, w_start) - timedelta(minutes=UP_LOOK_MIN)
    return Plan(night.day, asleep, source, target, early, w_start, w_end, up_from, extra, reasons, tight)


@dataclass
class Run:
    """One person's morning so far (kept in the settings table, so a restart carries on)."""

    day: str = ""
    started_at: str = ""
    start_reason: str = ""
    level: int = 0
    finished_ramp: bool = False
    off_due: str = ""
    done: bool = False
    done_reason: str = ""
    reasons: list[str] = field(default_factory=list)
    asleep: str = ""
    asleep_from: str = ""

    @classmethod
    def from_dict(cls, data: Any, day: date) -> "Run":
        if isinstance(data, dict) and data.get("day") == day.isoformat():
            return cls(**{k: data[k] for k in asdict(cls()) if k in data})
        return cls(day=day.isoformat())


@dataclass
class Decision:
    action: str          # wait | start | ramp | off | end | nothing
    reason: str = ""
    level: int = 0       # brightness for start/ramp (0-100)


@dataclass
class Live:
    """What the device says right now."""

    light_on: bool | None = None      # None: couldn't read it
    dimmable: bool = True
    shared_used_by: str = ""          # another person's wake-up already used this light this morning


def ramp_level(elapsed: timedelta, ramp_minutes: int) -> int:
    """Slow start, like dawn: 1% at first, 100% at the end of the ramp."""
    if ramp_minutes <= 0:
        return 100
    frac = max(0.0, min(1.0, elapsed.total_seconds() / (ramp_minutes * 60)))
    return max(1, int(round(1 + 99 * frac ** 1.8)))


def restless(night: Night, room: str, since: datetime, now: datetime, tz: tzinfo) -> str:
    starts = sorted(as_utc(t) for r, t in night.motion if r == room and since <= as_utc(t) <= now)
    for a, b in zip(starts, starts[1:]):
        if b - a <= timedelta(minutes=PAIR_MIN):
            return (f"you moved twice within {PAIR_MIN} minutes ({clock(a, tz)} and {clock(b, tz)}), "
                    "so I started a little early")
    return ""


def already_up(night: Night, plan: Plan, now: datetime, tz: tzinfo) -> str:
    rooms = set(night.up_rooms)
    seen = sorted((as_utc(t), r) for r, t in night.motion if r in rooms and plan.up_from <= as_utc(t) <= now)
    if seen:
        when, room = seen[0]
        return f"there was movement in the {room.replace('_', ' ')} at {clock(when, tz)}, so you seemed to be up already"
    return ""


def decide(profile: Profile, night: Night, plan: Plan, run: Run, live: Live, now: datetime) -> Decision:
    """What to do at ``now``. Pure: the runner does what it says to the chosen light only."""
    tz = night.tz
    now = as_utc(now)
    if run.done:
        return Decision("nothing", run.done_reason)
    if run.started_at:
        started = datetime.fromisoformat(run.started_at).astimezone(UTC)
        off_due = datetime.fromisoformat(run.off_due).astimezone(UTC)
        if live.light_on is False and run.level > 0 and now - started >= timedelta(seconds=60):
            return Decision("end", "you switched the light off yourself, so I left it off")
        if night.sunrise_lamp_same and night.sunrise is not None and started < as_utc(night.sunrise) <= off_due:
            if now >= off_due:
                return Decision("end", f"sunrise at {clock(night.sunrise, tz)} came while it was on, so I left it "
                                       "on for your sunrise lamp")
        if now >= off_due:
            if live.light_on is None:
                return Decision("wait", "time to switch it off, but the light can't be read; trying again")
            return Decision("off", f"it had been on {minutes(profile.stay_on_minutes)}")
        if live.dimmable and not run.finished_ramp:
            level = ramp_level(now - started, int(profile.ramp_minutes))
            if level > run.level:
                return Decision("ramp", "brightening", level)
        return Decision("wait", f"on, switching off at {clock(off_due, tz)}")
    if night.skip:
        return Decision("end", "you said not tomorrow, so I left the light alone")
    if now > max(plan.window_end, plan.target) + timedelta(minutes=MISSED_AFTER_MIN):
        return Decision("end", "the morning's window had passed before I could start")
    why = ""
    if now >= plan.target:
        why = "it reached the wake time"
    elif now >= plan.early_start:
        why = restless(night, profile.bedroom, plan.early_start, now, tz)
    if not why:
        return Decision("wait", f"waiting for {clock(plan.target, tz)}")
    if night.away:
        return Decision("end", "nobody seemed to be home, so I left the light alone")
    if live.shared_used_by:
        return Decision("end", f"the light is shared, and it already came on this morning for "
                               f"{live.shared_used_by}'s wake-up")
    if night.sunrise_lamp_same and night.sunrise is not None and as_utc(night.sunrise) <= now:
        return Decision("end", f"sunrise at {clock(night.sunrise, tz)} came first, so I left it to your "
                               "sunrise lamp")
    up = already_up(night, plan, now, tz)
    if up:
        return Decision("end", up)
    if live.light_on is None:
        return Decision("wait", why + ", but the light can't be read right now; trying again")
    if live.light_on:
        return Decision("end", "the light was already on, so you seemed to be up; I did nothing")
    return Decision("start", why, 1 if live.dimmable and int(profile.ramp_minutes) > 0 else 100)


# ------------------------------------------------------------------ what the user says
_LEAD = r"^\s*(?:(?:hey|ok|okay)\s+)?(?:basil[\s,]+)?"
_FOR = r"(?:\s+for\s+(?P<who>[a-z][a-z' -]{0,30}?))?"
_END = r"[\s.!?]*$"
SKIP = re.compile(_LEAD + r"(?:not tomorrow|no wake[- ]?(?:light|up) tomorrow|skip (?:the )?wake[- ]?(?:light|up)"
                  r"(?: tomorrow)?|skip tomorrow'?s wake[- ]?(?:light|up)|don'?t wake me(?: up)? tomorrow|"
                  r"wake[- ]?light,? not tomorrow|not tomorrow,? wake[- ]?light)" + _FOR + _END, re.I)
UNSKIP = re.compile(_LEAD + r"(?:wake me(?: up)? tomorrow after all|wake[- ]?light tomorrow after all|"
                    r"put (?:the )?wake[- ]?(?:light|up) back(?: on)?(?: for tomorrow)?)" + _FOR + _END, re.I)
UNTIL = re.compile(_LEAD + r"(?:let me sleep(?: in)?|i(?:'ll| will) sleep(?: in)?|sleep(?: in)?|don'?t wake me"
                   r"(?: up)? before)\s+(?:until|till|til|to|'?til)?\s*(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*"
                   r"(?P<ap>a\.?m\.?|p\.?m\.?|o'?clock)?(?:\s+(?:tomorrow|today|this morning))?" + _FOR + _END, re.I)
WHY = re.compile(_LEAD + r"(?:why did (?:you|the (?:wake )?light|the lamp) (?:wake me(?: up)?|come on|turn on)"
                 r"(?: (?:then|so early|at that time|when you did|this morning|today))?|why then)" + _FOR + _END, re.I)
TOO_EARLY = re.compile(_LEAD + r"(?:that was (?:way |much |a bit |a little )?too early|you woke me(?: up)? "
                       r"(?:way |a bit |a little )?too early|too early(?: this morning)?, ?(?:basil|wake light))"
                       + _FOR + _END, re.I)
RESET = re.compile(_LEAD + r"(?:reset (?:my )?wake[- ]?(?:up|light)(?: timing)?|that was fine(?:, basil)?|"
                   r"wake me at the normal time again)" + _FOR + _END, re.I)
WHEN = re.compile(_LEAD + r"(?:when (?:will|are) you (?:going to )?wake me(?: up)?(?: tomorrow)?|"
                  r"when'?s my wake[- ]?(?:light|up)(?: tomorrow)?|what time is my wake[- ]?(?:light|up)"
                  r"(?: tomorrow)?)" + _FOR + _END, re.I)
SWITCH = re.compile(_LEAD + r"(?:turn|switch) (?P<onoff>on|off) (?:the |my )?wake[- ]?light" + _END + "|"
                    + _LEAD + r"(?:turn|switch) (?:the |my )?wake[- ]?light (?P<onoff2>on|off)" + _END, re.I)


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    """Which wake-light phrase this is, with its details, or None."""
    t = " ".join(str(text or "").split())
    for kind, pattern in (("skip", SKIP), ("unskip", UNSKIP), ("why", WHY), ("too_early", TOO_EARLY),
                          ("reset", RESET), ("when", WHEN)):
        m = pattern.match(t)
        if m:
            return kind, {"who": (m.group("who") or "").strip()}
    m = UNTIL.match(t)
    if m:
        h, mm = int(m.group("h")), int(m.group("m") or 0)
        ap = (m.group("ap") or "").lower().replace(".", "")
        if ap.startswith("p") and h < 12:
            h += 12
        if h > 23 or mm > 59:
            return None
        return "until", {"at": f"{h:02d}:{mm:02d}", "who": (m.group("who") or "").strip()}
    m = SWITCH.match(t)
    if m:
        return "switch", {"on": (m.group("onoff") or m.group("onoff2")).lower() == "on", "who": ""}
    return None


def until_ok(at: str) -> bool:
    return UNTIL_EARLIEST <= hm(at) <= UNTIL_LATEST


def coming_morning(now: datetime, tz: tzinfo) -> date:
    """The morning "tomorrow" means: before 4 AM that is today."""
    local = as_utc(now).astimezone(tz)
    return local.date() if local.time() < time(4, 0) else local.date() + timedelta(days=1)


WORDING = ("It goes by the sleep start your watch reports, or the bedroom motion sensor, and simple signs of "
           "restlessness. It doesn't track sleep stages or cycles.")


def explain(record: dict[str, Any], tz: tzinfo, name: str = "") -> str:
    """ "Why did you wake me then?": the real reasons this morning's plan had, in plain words."""
    who = f"{name}: " if name else ""
    if not record:
        return f"{who}I haven't run the wake light on a morning yet, so there's nothing to explain."
    if not record.get("started_at"):
        why = record.get("done_reason") or "nothing called for it"
        return f"{who}I didn't turn the light on that morning: {why}."
    started = datetime.fromisoformat(record["started_at"])
    head = f"{who}I turned the light on at {clock(started, tz)}"
    head += ", brightening over a few minutes" if record.get("dimmed") else ""
    head += f", because {record.get('start_reason') or 'it was the wake time'}."
    return " ".join([head, *record.get("reasons", [])])


def too_early_reply(before: int, after: int, window_end: str) -> str:
    if after == before:
        return (f"Wake-ups are already {minutes(after)} later than my plan, the most I move them on my own. "
                "To go later, set a later window.")
    return (f"Got it. From the next wake-up I'll come on {minutes(after - before)} later "
            f"({minutes(after)} later than my plan in all), still by {clock_text(window_end)} at the latest. "
            "Say \"reset my wake-up timing\" to go back.")


def clock_text(at: str) -> str:
    t = hm(at)
    return datetime(2000, 1, 1, t.hour, t.minute).strftime("%I:%M %p").lstrip("0")
