"""Workouts the user says or types in their own words, and the morning's training and recovery report.

"three sets of ten bench at 185", "ran 5k in 28 minutes", "plank 90 seconds": one line is read, saved and said back
in a sentence. Lifting sets go into the lift log (cos/lifts.py), so progression and the gym glance see them. Runs,
rides and timed holds go into ``logged_workouts``; a run also gets a row in ``workouts``, which the Health card and
the briefing already read. ``training_summary`` ends in one call for the day: last night's readiness against what he
has on (his own session, meetings, things due) and what he has trained. The numbers behind it are there when he
asks. A scheduling call from his own numbers, never medical advice; what wasn't read is named.
"""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from typing import Any

from ..cos import training as plan
from ..cos.lifts import BW_EASY, BW_HARD, MAX_REPS, UNLABELED, parse_sets, set_text, top_set
from ..security import PERSON_SOURCES
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from ..tools.reminders import parse_duration

LB_PER_KG = 2.2046226
METERS = {"k": 1000.0, "km": 1000.0, "kms": 1000.0, "kilometer": 1000.0, "kilometers": 1000.0,
          "kilometre": 1000.0, "kilometres": 1000.0, "mi": 1609.344, "mile": 1609.344, "miles": 1609.344,
          "m": 1.0, "meter": 1.0, "meters": 1.0, "metre": 1.0, "metres": 1.0,
          "yd": 0.9144, "yds": 0.9144, "yard": 0.9144, "yards": 0.9144}
# what he says -> the name it's filed under
CARDIO = {"ran": "run", "run": "run", "running": "run", "jog": "run", "jogged": "run", "jogging": "run",
          "walk": "walk", "walked": "walk", "walking": "walk", "hike": "hike", "hiked": "hike", "hiking": "hike",
          "bike": "ride", "biked": "ride", "biking": "ride", "cycle": "ride", "cycled": "ride", "cycling": "ride",
          "rode": "ride", "ride": "ride", "swim": "swim", "swam": "swim", "swimming": "swim",
          "row": "row", "rowed": "row", "rowing": "row"}
WORKOUT_KIND = {"run": "Running", "walk": "Walking", "hike": "Hiking", "ride": "Cycling", "swim": "Swimming",
                "row": "Rowing"}  # the names Garmin's activities get in ``workouts``
ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_WORD = "|".join((*ONES, *TENS))
# "one-arm row" and "two-hand swing" are names, not counts
_NUMBER_RUN = re.compile(rf"\b(?:{_WORD})(?:[\s-]+(?:{_WORD}))*\b(?![\s-]+(?:arm|leg|hand)(?:ed)?\b)")
_NUM = r"(\d+(?:\.\d+)?)"
_LEAD = re.compile(r"^(?:(?:basil|i|just|did|do|done|log|logged|add|hit|got|today)\b[\s,]*)+")
_KG = re.compile(rf"{_NUM}\s*(?:kgs?|kilos?|kilograms?)\b")
_WEIGHT = re.compile(rf"(?:\b(?:at|with)\s+|@\s*){_NUM}(?:\s*(?:lbs?|pounds?))?(?![\w.])|{_NUM}\s*(?:lbs?|pounds?)\b")
_BODYWEIGHT = re.compile(r"\b(?:(?:at|with)\s+)?body\s?weight\b")
_SETS_REPS = re.compile(r"\b(\d+)\s*(?:sets?\s*(?:of|x)?|x|by)\s*(\d+)(?:\s*reps?)?\b")
_REPS = re.compile(r"\b(\d+)\s*(?:reps?|times)\b")
_SETS = re.compile(r"\b(\d+)\s*sets?\b")
_DISTANCE = re.compile(rf"(?<![\w.]){_NUM}\s*({'|'.join(sorted(METERS, key=len, reverse=True))})\b")
_TIME_UNIT = r"(?:hours?|hrs?|h|minutes?|mins?|seconds?|secs?|s)"  # a bare "m" is metres here
_DURATION = re.compile(rf"(?<![\w.])\d+(?:\.\d+)?\s*{_TIME_UNIT}\b(?:\s*(?:and\s+)?\d+(?:\.\d+)?\s*{_TIME_UNIT}\b)*")
_CLOCK = re.compile(r"(?<![\w:.])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\w:])")
_NAME = re.compile(r"[a-z]+(?:[-'][a-z]+)*")
# sets that differ: "bench 185 for 5, 5, 4", "bench 5-5-4 at 185", "5, 5 and 4 on bench at 185"
_LIST = r"(?P<list>\d{1,3}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*[-/]\s*|\s+)\d{1,3}){1,11})(?:\s*reps?)?"
_LB = r"(?:\s*(?:lbs?|pounds?))?"
_LIFT = r"(?P<ex>[a-z][a-z '-]*[a-z])"
_UNEVEN = (re.compile(rf"^{_LIFT}\s*,?\s*(?:at\s+)?{_NUM}{_LB}\s*,?\s*(?:for|x)\s*{_LIST}$"),
           re.compile(rf"^{_LIFT}\s*,?\s*(?:\d{{1,2}}\s*sets?\s*(?:of|,)?\s*|for\s+)?{_LIST}(?:\s*,?\s*(?:at|@|with)\s*{_NUM}{_LB})?$"),
           re.compile(rf"^{_LIST}\s+(?:of|on)\s+(?:the\s+)?{_LIFT}(?:\s*,?\s*(?:at|@|with)\s*{_NUM}{_LB})?$"))
_FILLER = frozenset("i did do done just a an the of for in at with on my today set sets rep reps and then held hold "
                    "holding log logged went to each this morning tonight x by times it was lb lbs pound pounds".split())
# a bare count with no "reps" is only read for moves counted that way: "20 push-ups", never "bench 185"
_COUNTED = re.compile(r"push-?ups?|burpees?|" + BW_HARD.pattern + "|" + BW_EASY.pattern, re.I)
CANT_READ = "Say it like \"three sets of ten bench at 185\", \"ran 5k in 28 minutes\" or \"plank 90 seconds\"."
BUSY_MEETINGS = 4  # this many meetings still ahead, or anything due, and the day is "full"
NO_CALL = "No recovery numbers from the watch this morning, so no call on training today."


def spell_to_digits(text: str) -> str:
    """'three sets of ten' -> '3 sets of 10'; 'twenty five' and 'twenty-five' -> '25'."""
    def number(match: re.Match[str]) -> str:
        return str(sum(ONES.get(w, 0) + TENS.get(w, 0) for w in re.split(r"[\s-]+", match.group(0))))
    text = re.sub(rf"\b({'|'.join(ONES)})\s+(?=(?:{'|'.join(ONES)})\b)", r"\1, ", text)  # "five five four" is three counts
    return _NUMBER_RUN.sub(number, text)


def _cut(text: str, match: re.Match[str]) -> str:
    return text[:match.start()] + " " + text[match.end():]


def _seconds(text: str) -> tuple[float | None, str]:
    """The time in a line and the line without it: '28 minutes', '1 hour 5 minutes', '90s' or a clock '28:30'."""
    match = _DURATION.search(text)
    if match:
        seconds = parse_duration(match.group(0))
        if seconds:
            return seconds, _cut(text, match)
    match = _CLOCK.search(text)
    if match:
        a, b, c = int(match.group(1)), int(match.group(2)), match.group(3)
        return float(a * 3600 + b * 60 + int(c) if c else a * 60 + b), _cut(text, match)  # 28:30 is min:sec
    return None, text


def _strength(exercise: str, sets: int, reps: int, weight: float, raw: str) -> dict[str, Any]:
    return {"kind": "strength", "exercise": exercise, "sets": sets, "reps": reps, "weight_lb": weight,
            "distance_m": None, "duration_s": None, "said": "", "raw": raw}


def uneven_sets(text: str) -> dict[str, Any] | None:
    """"bench 185 for 5, 5, 4" as an entry with ``reps_list`` ([5, 5, 4]; ``reps`` is the best of them). The weight is None
    when none was said for a lift that has one: the caller asks, or knows it from a plan."""
    raw = " ".join(str(text or "").split())
    line = _LEAD.sub("", spell_to_digits(raw.lower()).strip(" .!?"))
    line = _KG.sub(lambda m: f"{round(float(m.group(1)) * LB_PER_KG, 1):g}", _BODYWEIGHT.sub(" ", line))
    match = next((m for rx in _UNEVEN if (m := rx.match(" ".join(line.split())))), None)
    if match is None or any(w in CARDIO and w != "row" for w in match["ex"].split()):
        return None
    reps = [int(n) for n in re.findall(r"\d+", match["list"])]
    name, said = match["ex"], next((g for g in match.groups() if g and re.fullmatch(r"\d+(?:\.\d+)?", g)), None)
    weight = float(said) if said else 0.0 if _COUNTED.search(name) else None
    return {**_strength(name, len(reps), max(reps), 0.0, raw), "weight_lb": weight, "reps_list": reps}


def parse_workout(text: str) -> dict[str, Any] | None:
    """One spoken or typed line as an entry, or None when it can't be read (the caller asks; nothing is guessed).

    kind is "strength" (sets, reps, weight in pounds; 0 is bodyweight), "cardio" (metres and/or seconds under a
    cardio verb) or "hold" (seconds under an exercise name)."""
    raw = " ".join(str(text or "").split())
    line = spell_to_digits(raw.lower().replace("×", "x")).strip(" .!?")
    line = _LEAD.sub("", line)
    line = re.sub(r"\bhalf\s+(?:a\s+|an\s+)?(mile|hour)\b", r"0.5 \1", line)
    line = re.sub(r"\ban?\s+(?=(?:mile|km|kilomet|hour|minute|second)\w*\b)", "1 ", line)  # "a mile", "an hour"
    line = re.sub(rf"\bin\s+{_NUM}\s*m\b", r"in \1 min", line)  # "5k in 28m": minutes, not metres
    line = _BODYWEIGHT.sub(" ", line)  # no weight is how the lift log keeps bodyweight
    line = re.sub(r"\b(?:each|per|a)\s+side\b", " ", line)
    line = _KG.sub(lambda m: f"{round(float(m.group(1)) * LB_PER_KG, 1):g}", line)  # the lift log is in pounds
    if not re.search(r"\d", line):
        return None

    # the lift log's own reader first: "bench 3x8 at 185", "squat 225 for 5", "3 sets of 10 pull-ups"
    known = parse_sets(re.sub(r"(\d)\s*reps?\b(?:\s+of\b)?", r"\1", line))
    if known:
        return _strength(known["exercise"], known["sets"], known["reps"], known["weight"], raw)

    several = uneven_sets(line)
    if several and several["weight_lb"] is not None:
        return {**several, "raw": raw}

    words = re.findall(r"[a-z]+", line)
    verb = next((CARDIO[w] for w in words if w in CARDIO), "")
    rest, sets, reps = line, None, None
    both = _SETS_REPS.search(rest)
    if both:
        sets, reps, rest = int(both.group(1)), int(both.group(2)), _cut(rest, both)
    else:
        match = _REPS.search(rest)
        if match:
            reps, rest = int(match.group(1)), _cut(rest, match)
            match = _SETS.search(rest)
            sets = int(match.group(1)) if match else 1
            rest = _cut(rest, match) if match else rest

    if reps is not None:  # "5 reps of deadlift at 225", "bench press 3 sets of 8 reps with 100 kg"
        weight = 0.0
        match = _WEIGHT.search(rest)
        if match:
            weight, rest = float(match.group(1) or match.group(2)), _cut(rest, match)
        # shortcut: a time or distance beside sets and reps ("plank 3x60 seconds") isn't read, so he's asked; give
        # holds a sets column when he logs them that way
        if re.search(rf"\d|\b{_TIME_UNIT}\b", rest):
            return None
        name = " ".join(w for w in _NAME.findall(rest) if w not in _FILLER)
        return _strength(name, sets or 1, reps, weight, raw) if len(name) >= 2 else None

    entry: dict[str, Any] = {"kind": "", "exercise": "", "sets": None, "reps": None, "weight_lb": None,
                             "distance_m": None, "duration_s": None, "said": "", "raw": raw}
    distance = _DISTANCE.search(rest)
    if distance:
        amount, unit = float(distance.group(1)), distance.group(2)
        entry["distance_m"] = round(amount * METERS[unit], 1)
        entry["said"] = f"{amount:g} " + ("km" if METERS[unit] == 1000.0 else "mi" if unit.startswith("mi") else
                                         "yd" if unit.startswith("y") else "m")
        rest = _cut(rest, distance)
    entry["duration_s"], rest = _seconds(rest)
    name = " ".join(w for w in _NAME.findall(rest) if w not in _FILLER and w not in CARDIO)
    numbers = re.findall(rf"(?<![\w.]){_NUM}(?![\w.])", rest)
    if verb or entry["distance_m"] is not None:
        if numbers or (entry["distance_m"] is None and entry["duration_s"] is None):
            return None  # "ran 5" has no unit
        entry["kind"], entry["exercise"] = "cardio", verb or name or "cardio"
    elif entry["duration_s"] is not None and name and not numbers:
        entry["kind"], entry["exercise"] = "hold", name
    elif len(numbers) == 1 and entry["duration_s"] is None and _COUNTED.search(name) \
            and float(numbers[0]).is_integer() and 1 <= float(numbers[0]) <= MAX_REPS:
        return _strength(name, 1, int(float(numbers[0])), 0.0, raw)  # "20 push-ups", "pull-ups, 10"
    else:
        return None
    return entry


def clock(seconds: float) -> str:
    """1680 -> '28:00', 5400 -> '1:30:00', 90 -> '90 s'."""
    total = int(round(seconds))
    if total < 120:
        return f"{total} s"
    hours, left = divmod(total, 3600)
    minutes, secs = divmod(left, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def pace(distance_m: float, duration_s: float) -> str:
    """Minutes per kilometre, e.g. '5:36/km'. '' under 100 m, where a pace says nothing."""
    if distance_m < 100 or duration_s <= 0:
        return ""
    per_km = int(round(duration_s / (distance_m / 1000.0)))
    return f"{per_km // 60}:{per_km % 60:02d}/km"


def describe(entry: dict[str, Any]) -> str:
    """'bench 3x10 @ 185 lb', 'pull-ups 12 reps', 'run 5 km in 28:00 (5:36/km)', 'plank 90 s'."""
    name = entry.get("exercise") or "workout"
    if entry.get("kind") == "strength":
        sets = entry.get("sets") or 1
        if entry.get("reps_list"):
            return f"{name} {', '.join(map(str, entry['reps_list']))}" + (f" @ {entry['weight_lb']:g} lb" if entry.get("weight_lb") else "")
        text = f"{name} {sets}x{entry['reps']}" if sets > 1 else f"{name} {entry['reps']} reps"
        return text + (f" @ {entry['weight_lb']:g} lb" if entry.get("weight_lb") else "")
    bits = [name]
    distance, seconds = entry.get("distance_m"), entry.get("duration_s")
    if distance:
        bits.append(entry.get("said") or (f"{distance / 1000:g} km" if distance >= 1000 else f"{distance:g} m"))
    if seconds:
        bits.append(("in " if distance else "") + clock(seconds))
    if distance and seconds and name in ("run", "walk", "hike") and pace(distance, seconds):
        bits.append(f"({pace(distance, seconds)})")
    return " ".join(bits)


def _watch_kind(exercise: str) -> str:
    """'run' -> 'Running': the name the same workout has when it comes from the watch."""
    return WORKOUT_KIND.get(exercise, exercise.title())


def spoken(text: str) -> str:
    """The same lines for the voice: 'bench 3x10 @ 185 lb' -> 'bench 3 sets of 10 at 185 pounds'."""
    text = re.sub(r"\b(\d+)x(\d+)\b", r"\1 sets of \2", text).replace(" @ ", " at ").replace("/km", " per kilometer")
    text = re.sub(r"\btop ([\d.]+)×(\d+)", r"top \1 pounds for \2", text)
    return re.sub(r"(?<=\d) lb\b", " pounds", re.sub(r"(?<=\d) s\b", " seconds", text))


def lifts_text(sets: list[dict[str, Any]]) -> list[str]:
    """One day's lift sets, an exercise a line: 'bench 3x10 @ 185 lb', or 'squat 4 sets, top 225×5' when they vary."""
    by: dict[str, list[dict[str, Any]]] = {}
    for s in sets:
        by.setdefault(s["exercise"], []).append(s)
    out = []
    for name, rows in by.items():
        if len({(r["weight"], r["reps"]) for r in rows}) == 1:
            out.append(describe({"kind": "strength", "exercise": name, "sets": len(rows), "reps": rows[0]["reps"],
                                 "weight_lb": rows[0]["weight"]}))
        else:
            out.append(f"{name} {len(rows)} sets, top {set_text(top_set(rows) or rows[0])}")
    return out


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def due_now(board: Any, loops: Any, today: date) -> list[str] | None:
    """What's due today or overdue, by title: his open tasks and the loops he owes. None when neither is running."""
    if board is None and loops is None:
        return None
    out = [t["title"] for t in (board.list() if board is not None else [])
           if (d := _day(t.get("due"))) is not None and d <= today]
    return out + [o["what"] for o in (loops.list() if loops is not None else [])
                  if o.get("direction") == "i_owe" and (d := _day(o.get("due"))) is not None and d <= today]


def day_call(score: float | None, trained_today: bool, trained_yesterday: bool, days_since: int | None,
             session: dict[str, Any] | None, meetings: int | None, due: list[str] | None) -> str:
    """The one call for the day, a sentence: readiness against his own session, the meetings and what's due, and
    what he has trained. "" when there's no readiness and nothing planned: nothing to call. ``meetings`` and
    ``due`` are None when they weren't read. A scheduling judgment, never a health instruction."""
    work = [_count(meetings, "meeting")] if meetings else []
    if due:
        work.append(f"{due[0]} due" if len(due) == 1 else f"{len(due)} things due")
    load = " and ".join(work)
    busy = bool(due) or (meetings or 0) >= BUSY_MEETINGS
    room = load or ("a clear calendar" if meetings == 0 else "")
    if trained_today:
        return "Training is done for today." + (f" What's left: {load}." if load else "")
    what = f"{session['title']} at {session['when']}" if session else ""
    if score is None:
        return f"No recovery numbers from the watch this morning, so {what} stands as planned." if session else ""
    lead = f"Readiness {round(score)}"
    if score < plan.LOW:
        if session and session["intensity"] == "heavy":
            return (f"{lead}{' with ' + load if load else ''}: make {what} the lighter version"
                    + (" and spend the effort on the work." if busy else "."))
        if session:
            return f"{lead}: {what} is light enough to keep."
        if busy:
            return f"{lead} with {load}: leave the hard session for another day and spend today on the work."
        return f"{lead}{' and ' + room if room else ''}: an easy session at most."
    if session:
        return f"{lead}: {what} goes ahead as planned." + (f" Guard the slot: {load} around it." if busy else "")
    if busy:
        return f"{lead}, but {load}: a short session is what fits today."
    if days_since is not None and days_since >= 3:
        return f"{lead} and {days_since} days since the last session: today is the day."
    if trained_yesterday:
        return f"{lead} after yesterday's session: room to train again if you want it."
    return f"{lead}{' and ' + room if room else ''}: a good day for the full session."


# "when did I last work out?" A gym visit is presence, not a record, so that wording stays with the model
LAST_WORKOUT = re.compile(r"(?:when did i (?:last (?:work ?out|train|lift|exercise)|(?:work ?out|train|lift|exercise) last)"
                          r"|when was (?:my last|the last time i) (?:work(?:ed)? ?out|train(?:ed|ing)|lift(?:ed)?))[?.]?", re.I)


WEEK_COUNT = re.compile(r"how many (?:times|days) (?:did i|have i) (?:work(?:ed)? ?out|train(?:ed)?) this week[?.]?", re.I)
# "what did I lift last time on bench", "what did I squat last time", "what's my bench max"
LAST_LIFT = re.compile(r"(?:what did i (?:lift|do|hit) (?:the )?last time (?:on|for) (?:the )?(?P<a>[a-z][a-z \-]+?)"
                       r"|what did i (?P<b>bench|squat|deadlift) (?:the )?last(?: time)?"
                       r"|when did i last (?P<c>bench|squat|deadlift)"
                       r"|what(?:'s| is) my (?P<max>bench|squat|deadlift) (?:max|pr|record))[?.]?", re.I)
BIG_THREE = ("bench", "squat", "deadlift")


class WorkoutLog:
    """What the user logs by voice or text. ``lifts`` is the LiftLog their sets go into; ``health`` is the HealthStore the
    recovery numbers come from. Either can be missing: the line that needs it then says so instead of saving."""

    def __init__(self, db: Any, clock: Any, lifts: Any = None, health: Any = None, is_client: Any = None) -> None:
        self.db, self.clock, self.lifts, self.health = db, clock, lifts, health
        self.is_client = is_client  # a client's session on the calendar is work, never his own training
        self.private: Any = None  # async () -> bool; without it only the day is said
        self.drafts: Any = None  # voicelog.WorkoutDrafts: while it is on, a line is held until it is confirmed

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        if m := LAST_LIFT.fullmatch(t):
            return self._lift(m)
        week = WEEK_COUNT.fullmatch(t)
        if not week and not LAST_WORKOUT.fullmatch(t):
            return None
        today = self.clock.now().date()
        sql = ["SELECT date AS d FROM logged_workouts", "SELECT date AS d FROM workouts "
               "WHERE COALESCE(source,'') NOT IN ('demo', 'simulator', 'sim')"]
        if self.lifts is not None:
            sql.append("SELECT day AS d FROM lift_sets")
        days = f"({' UNION ALL '.join(sql)}) WHERE d<=?"
        if week:
            monday = (today - timedelta(days=today.weekday())).isoformat()
            n = self.db.one(f"SELECT COUNT(DISTINCT d) AS n FROM {days} AND d>=?", (today.isoformat(), monday))["n"]
            return (f"{n or 'No'} workout day{'' if n == 1 else 's'} logged or recorded since Monday.", "week_workouts")
        last = self.db.one(f"SELECT MAX(d) AS d FROM {days}", (today.isoformat(),))["d"]
        if not last:
            return "I have no workout logged or recorded yet.", "last_workout"
        day = date.fromisoformat(last)
        ago = (today - day).days
        when = "today" if not ago else "yesterday" if ago == 1 else f"{day:%A}, {day:%B} {day.day}, {ago} days ago"
        lines = self.day_lines(last) if self.private is not None and await self.private() else []
        return f"Your last workout was {when}" + (f": {'; '.join(lines)}" if lines else "") + ".", "last_workout"

    def _lift(self, m: re.Match[str]) -> tuple[str, str] | None:
        """From the lift log only. A name it doesn't know goes to the model, except the big three."""
        name = (m["a"] or m["b"] or m["c"] or m["max"]).lower()
        if self.lifts is None:
            return None
        names = (name, name + " press") if name == "bench" else (name,)
        rows = [(r, n) for n in names for r in self.lifts.history(n, 30)]
        if not rows:
            return (f"I have no {name} sets logged yet.", "last_lift") if name in BIG_THREE else None
        if m["max"]:
            sets = [(s, r["day"]) for r, n in rows for s in self.lifts.sets_on(n, r["day"])]
            best, when = max(sets, key=lambda x: (x[0]["weight"], x[0]["reps"]))
            lead, what = f"Your heaviest logged {name} set", set_text(best)
        else:
            row = max((r for r, _ in rows), key=lambda r: r["day"])
            lead, what, when = f"Last {name}", ", ".join(row["sets"]), row["day"]
        day = date.fromisoformat(when)
        return f"{lead}: {what.replace('×', ' for ')}, {day:%B} {day.day}.", "last_lift"

    def log(self, text: str, source: str = "manual") -> dict[str, Any]:
        """Read a line and save it. {"logged": False, "say": why} when it can't be read or saved; nothing is kept.
        ``heard`` is the line as it arrived, so a misheard one is never a silent miss."""
        heard = " ".join(str(text).split())[:160]
        entry = parse_workout(text)
        if entry is None:
            return {"logged": False, "heard": heard, "say": f'I heard "{heard}" and couldn\'t read a workout in it, so '
                                                           f"nothing was logged. {CANT_READ}"}
        if self.drafts is not None and self.drafts.on():
            return self.drafts.hold(entry, heard)
        return self.save(entry, heard, source)

    def save(self, entry: dict[str, Any], heard: str = "", source: str = "manual") -> dict[str, Any]:
        """Save an entry ``parse_workout`` read. {"logged": False, "say": why} when it can't be kept."""
        heard = heard or " ".join(str(entry.get("raw") or "").split())[:160]
        now = self.clock.now()
        day = now.date().isoformat()
        if entry["kind"] == "strength":
            if self.lifts is None:
                return {"logged": False, "heard": heard,
                        "say": "The lift log isn't running, so that set wasn't saved."}
            try:
                if entry.get("reps_list"):
                    self.lifts.add_each(entry["exercise"], entry["reps_list"], entry["weight_lb"])
                else:
                    self.lifts.add_many(entry["exercise"], entry["sets"], entry["reps"], entry["weight_lb"])
            except ValueError as exc:  # 40 sets, 900 reps: a misheard number
                return {"logged": False, "heard": heard, "say": f'I heard "{heard}". Not logged: {exc}.'}
        else:
            start = now.strftime("%H:%M")
            with self.db.transaction():  # both tables or neither
                # logged_at is the wall clock, like lift_sets.created_at: undo compares the two
                self.db.execute(
                    "INSERT INTO logged_workouts(date, start, logged_at, kind, exercise, distance_m, duration_s, raw, "
                    "source) VALUES(?,?,?,?,?,?,?,?,?)", (day, start, time.time(), entry["kind"], entry["exercise"],
                                                          entry["distance_m"], entry["duration_s"], entry["raw"], source))
                if entry["kind"] == "cardio":
                    # the Health card's list. OR IGNORE: a row the watch already wrote for that minute stays as it is
                    self.db.execute(
                        "INSERT OR IGNORE INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
                        (day, start, _watch_kind(entry["exercise"]),
                         round(entry["duration_s"] / 60, 1) if entry["duration_s"] else None, "logged"))
        return {"logged": True, "heard": heard, "date": day, **{k: entry[k] for k in (
            "kind", "exercise", "sets", "reps", "weight_lb", "distance_m", "duration_s")},
            "say": f"Logged: {describe(entry)}."}

    def undo_last(self) -> dict[str, Any]:
        """Take back the newest thing he logged today (a misheard line): one lift set, or one run or hold."""
        day = self.clock.now().date().isoformat()
        row = self.db.one("SELECT * FROM logged_workouts WHERE date=? ORDER BY logged_at DESC, id DESC LIMIT 1", (day,))
        lift = None if self.lifts is None else self.db.one(
            "SELECT created_at FROM lift_sets WHERE day=? AND garmin_activity_id IS NULL ORDER BY created_at DESC, "
            "id DESC LIMIT 1", (day,))
        plan = getattr(self.drafts, "plan", None)  # sets of the person the user coaches are in their plan, not in the log
        if plan is not None and plan.newest() > max(lift["created_at"] if lift else 0, row["logged_at"] if row else 0):
            return {"removed": True, "say": plan.take_back()}
        if lift and (row is None or lift["created_at"] >= row["logged_at"]):
            gone = self.lifts.undo_last()
            return {"removed": True, "say": f"Removed one set: {gone['exercise']} {set_text(gone)}."}
        if row is None:
            return {"removed": False, "say": "Nothing logged today to take back."}
        with self.db.transaction():
            self.db.execute("DELETE FROM logged_workouts WHERE id=?", (row["id"],))
            if row["kind"] == "cardio":  # its Health card row goes too, unless another entry of that minute shares it
                self.db.execute(
                    "DELETE FROM workouts WHERE date=? AND start=? AND kind=? AND source='logged' AND NOT EXISTS("
                    "SELECT 1 FROM logged_workouts WHERE date=? AND start=? AND exercise=? AND kind='cardio')",
                    (day, row["start"], _watch_kind(row["exercise"]), day, row["start"], row["exercise"]))
        return {"removed": True, "say": f"Removed: {describe(row)}."}

    def day_lines(self, day: str) -> list[str]:
        """Everything on file for one day, a line each: lift sets, logged runs and holds, then what only the watch
        has (a watch workout he also logged or has sets for isn't said twice)."""
        sets = self.db.query("SELECT exercise, weight, reps FROM lift_sets WHERE day=? AND exercise != ? "
                             "ORDER BY created_at, id", (day, UNLABELED)) if self.lifts is not None else []
        logged = self.db.query("SELECT * FROM logged_workouts WHERE date=? ORDER BY logged_at, id", (day,))
        covered = {_watch_kind(r["exercise"]) for r in logged if r["kind"] == "cardio"}
        if sets:
            covered.add("Strength Training")
        watch = self.db.query("SELECT kind, duration_min FROM workouts WHERE date=? AND COALESCE(source,'') NOT IN "
                              "('logged', 'demo') ORDER BY start", (day,))
        return (lifts_text(sets) + [describe(r) for r in logged]
                + [w["kind"] + (f" {round(w['duration_min'])} min" if w["duration_min"] else "")
                   for w in watch if w["kind"] not in covered])

    def training_summary(self, today: date | None = None, events: list[dict[str, Any]] | None = None,
                         due: list[str] | None = None) -> dict[str, Any]:
        """The call for the day (``call``, and ``say``), with what's behind it: yesterday's and today's training,
        the week's totals and last night's recovery numbers (``numbers`` is those in words). ``events`` is today's
        calendar and ``due`` what's due; None means not read, and ``say`` says so. A part with no data is named in
        ``missing``; nothing is filled in. Another day than today gets the numbers and no call."""
        now = self.clock.now()
        today = today or now.date()
        day, yesterday = today.isoformat(), (today - timedelta(days=1)).isoformat()
        since = (today - timedelta(days=6)).isoformat()
        health = self.health.summary(today) if self.health is not None else {}
        if health.get("demo"):  # the simulator's sample numbers are never the user's
            health = {}
        latest, baseline = health.get("latest") or {}, health.get("baseline_7d") or {}
        readiness = health.get("readiness") or {}
        missing: list[str] = []
        parts: list[str] = []

        days = {"yesterday": self.day_lines(yesterday), "today": self.day_lines(day)}
        for label, lines in days.items():
            if lines:
                parts.append(f"{label.title()}: {'; '.join(lines)}.")
        if not days["yesterday"] and not days["today"]:
            missing.append("training")
            parts.append("No workout logged or recorded yesterday or today.")

        sets = self.db.query("SELECT day, weight, reps FROM lift_sets WHERE day>=? AND day<=?", (since, day)) \
            if self.lifts is not None else []
        logged = self.db.query("SELECT date, kind, distance_m FROM logged_workouts WHERE date>=? AND date<=?",
                               (since, day))
        watch_days = self.db.query("SELECT DISTINCT date FROM workouts WHERE date>=? AND date<=? AND "
                                   "COALESCE(source,'') != 'demo'", (since, day))
        dates = {s["day"] for s in sets} | {r["date"] for r in logged} | {w["date"] for w in watch_days}
        trained = len(dates)
        volume = round(sum(s["weight"] * s["reps"] for s in sets))
        km = round(sum(r["distance_m"] or 0 for r in logged if r["kind"] == "cardio") / 1000, 1)
        totals = [f"{trained} training day{'s' if trained != 1 else ''}"] if trained else []
        if volume:
            totals.append(f"{volume:,} lb lifted")
        if km:
            totals.append(f"{km:g} km logged")
        if totals:
            parts.append("Last 7 days: " + ", ".join(totals) + ".")

        recovery: list[str] = []
        if latest.get("sleep_hours") is not None:
            night = latest.get("date")
            when = "" if night == day else " the night before last" if night == yesterday else f" on {night}"
            recovery.append(f"{latest['sleep_hours']:.1f} h sleep{when}")
        else:
            missing.append("sleep")
        for field, name in (("hrv", "HRV"), ("resting_hr", "resting HR")):
            value, usual = latest.get(field), baseline.get(field)
            if value is None:
                missing.append(name)
            else:
                recovery.append(f"{name} {value:g}" + (f" (7-day average {usual:g})" if usual else ""))
        if readiness.get("score") is not None:
            recovery.append(f"readiness {readiness['score']}")
        gaps = [m for m in missing if m != "training"]
        if recovery:
            parts.append("Recovery: " + ", ".join(recovery) + ".")
            if gaps:
                parts.append(f"Not synced yet: {', '.join(gaps)}.")
        else:
            parts.append("No recovery numbers from your watch yet.")
        numbers = " ".join(parts)
        call, say, session, meetings = "", numbers, None, None
        if today == now.date():
            if events is None:
                missing.append("calendar")
            else:  # what's still ahead today: his own sessions, and the rest is meetings
                ahead = [e for e in events if not e.get("all_day")
                         and (start := plan._start(e, now.tzinfo)) is not None and start.date() == today
                         and ((end := plan._end(e, now.tzinfo)) is None or end > now)]
                own = plan.own_sessions(ahead, now, self.is_client)
                meetings = len(ahead) - len(own)
                if own:
                    session = {"title": str(own[0].get("title") or ""), "when": plan._fmt_time(own[0]["_start"]),
                               "intensity": own[0]["intensity"]}
            if due is None:
                missing.append("deadlines")
            # yesterday's score is not this morning's: a night that hasn't synced gives no call
            fresh = str(latest.get("date") or "")[:10] in (day, "")
            last = max((d for d in dates if d < day), default=None)
            call = day_call(readiness.get("score") if fresh else None, day in dates, yesterday in dates,
                            (today - date.fromisoformat(last)).days if last else None, session, meetings, due)
            unread = [m for m in ("calendar", "deadlines") if m in missing]
            say = (call or NO_CALL) + (f" Not read: {' and '.join(unread)}, so that call leaves "
                                       f"{'them' if len(unread) > 1 else 'it'} out." if unread else "")
        return {
            "date": day, "call": call or None, "say": say, "numbers": numbers,
            "plan": {"session": session, "meetings": meetings, "due": due},
            "yesterday": days["yesterday"], "today": days["today"],
            "week": {"training_days": trained, "strength_volume_lb": volume, "logged_km": km},
            "recovery": {"sleep_hours": latest.get("sleep_hours"), "hrv": latest.get("hrv"),
                         "resting_hr": latest.get("resting_hr"), "from": latest.get("date"),
                         "readiness": readiness.get("score")},
            "missing": missing,
            "note": ("Say 'say' as written, once: it is the call for the day and names what wasn't read. Give "
                     "'numbers' only if he asks for them. A scheduling call from his own numbers, not medical advice."),
        }


def register_fitness_tools(registry: ToolRegistry, workouts: WorkoutLog, google: Any = None, board: Any = None,
                           loops: Any = None) -> None:
    async def log_workout(a: dict[str, Any], c: ToolContext) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:  # only the user logs their own training
            return {"error": "workouts are only logged from the user's own conversation"}
        return workouts.log(a["text"])

    async def undo_workout(a: dict[str, Any], c: ToolContext) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "workouts are only changed from the user's own conversation"}
        return workouts.undo_last()

    async def training_summary(a: dict[str, Any], c: ToolContext) -> Any:
        now = workouts.clock.now()
        day = date.fromisoformat(a["date"]) if a.get("date") else now.date()
        events = None
        if day == now.date() and google is not None and getattr(google, "name", "") != "fixture":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                events = await google.events(start, start + timedelta(days=1))
            except Exception:  # noqa: BLE001 - a calendar that won't answer is said as "wasn't read"
                events = None
        return workouts.training_summary(day, events, due_now(board, loops, day))

    for name, description, schema, handler in (
        ("log_workout", "Log a workout from the user's own words, one exercise per call: 'three sets of ten bench at 185', "
                        "'ran 5k in 28 minutes', 'plank 90 seconds', '20 push-ups'. Pass the line as he said it. "
                        "Reply with 'say': it says what was heard and what was saved. If logged is false nothing "
                        "was saved: say so and ask him for the missing number. "
                        "(log_set is for sets with the numbers already split out.)",
         obj_schema({"text": {"type": "string", "minLength": 2, "maxLength": 300}}, ["text"]), log_workout),
        ("undo_workout", "Take back the last workout line the user logged today ('scratch that', 'that was wrong'): one "
                         "lift set, or one run or hold. Reply with 'say'.", obj_schema({}), undo_workout),
        ("training_summary", "The one call for the user's day on training: last night's readiness against today's own "
                             "session, meetings and what's due, and what he has trained (logged and from the "
                             "watch). Use for 'how's my training looking', 'how did I recover', 'what's the call "
                             "today'. Say 'say' as written: one sentence, and it names what wasn't read. 'numbers' "
                             "has sleep, HRV, resting HR and the week's totals for when he asks. Not medical advice.",
         obj_schema({"date": {"type": "string", "description": "YYYY-MM-DD, default today"}}), training_summary),
    ):
        registry.register(Tool(name, description, schema, handler, category="health"))
