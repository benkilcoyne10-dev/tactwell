""""When is Thanksgiving?": the holidays whose date moves, and the clock changes, worked out in code.

Christmas and New Year by name stay with ``parse_when`` in instant.py; they're here only for "the next
holiday". US dates.
"""
from __future__ import annotations

import re
from datetime import date, timedelta


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th weekday (Monday = 0) of a month."""
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _memorial(year: int) -> date:
    last = date(year, 5, 31)
    return last - timedelta(days=last.weekday())


def _easter(year: int) -> date:
    """The anonymous Gregorian computus."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    wd = (32 + 2 * e + 2 * i - h - k) % 7
    month, day = divmod(h + wd - 7 * ((a + 11 * h + 22 * wd) // 451) + 114, 31)
    return date(year, month, day + 1)


# how it's said (a pattern), how Basil says it back, its date in a given year
_DAYS = (
    (r"thanksgiving(?: day)?", "Thanksgiving", lambda y: _nth(y, 11, 3, 4)),
    (r"easter(?: sunday)?", "Easter", _easter),
    (r"mother'?s'? day", "Mother's Day", lambda y: _nth(y, 5, 6, 2)),
    (r"father'?s'? day", "Father's Day", lambda y: _nth(y, 6, 6, 3)),
    (r"memorial day", "Memorial Day", _memorial),
    (r"labor day", "Labor Day", lambda y: _nth(y, 9, 0, 1)),
    (r"(?:martin luther king(?: jr\.?)?|mlk) day", "Martin Luther King Day", lambda y: _nth(y, 1, 0, 3)),
    (r"presidents'?s? day", "Presidents' Day", lambda y: _nth(y, 2, 0, 3)),
    (r"veterans'?s? day", "Veterans Day", lambda y: date(y, 11, 11)),
    (r"halloween", "Halloween", lambda y: date(y, 10, 31)),
    (r"valentine'?s'? day", "Valentine's Day", lambda y: date(y, 2, 14)),
    (r"(?:the )?(?:fourth|4th) of july|july (?:fourth|4th)|independence day", "The Fourth of July",
     lambda y: date(y, 7, 4)),
)
_SPRING = lambda y: _nth(y, 3, 6, 2)  # noqa: E731
_FALL = lambda y: _nth(y, 11, 6, 1)  # noqa: E731

_NAMES = "|".join(p for p, _, _ in _DAYS)
_WHEN = re.compile(rf"^(?:what day is|when is|when's|what day of the week is|what(?:'s| is) the date of) "
                   rf"(?P<name>{_NAMES})(?P<this> this year)?$", re.I)
_UNTIL = re.compile(rf"^how many (?:more )?(?P<unit>days|sleeps|weeks)(?: are)?(?: there)?(?: left)? "
                    rf"(?:until|till|til) (?P<name>{_NAMES})$", re.I)
_DST = r"day ?light savings?(?: time)?"
_CLOCKS = re.compile(rf"^when (?:(?:does|is) {_DST} (?P<edge>start|begin|end|over)(?:ing|s)?"
                     rf"|do (?:we|the clocks) (?P<move>spring forward|fall back|change)"
                     rf"|(?:is|does) the (?:next )?(?:time|clock) change)$", re.I)
# "the next holiday": the list above plus the two that parse_when names
_ALL = [(n, r) for _, n, r in _DAYS] + [("Christmas", lambda y: date(y, 12, 25)),
                                         ("New Year's Day", lambda y: date(y, 1, 1))]
_ANY = re.compile(r"^(?:(?:when|what)(?:'s| is) (?:the |our )?next holiday|what(?:'s| is) the next holiday coming up"
                  r"|what holiday is (?:next|coming up)"
                  r"|how many (?:more )?(?P<unit>days|sleeps)(?: are)?(?: there)?(?: left)? (?:until|till|til) "
                  r"(?:the )?next holiday)$", re.I)


# "how long ago was Halloween", "how many days since New Year's": the last one that has happened
_SINCE = re.compile(rf"^(?:how many days (?:(?:has it been |is it )?since|ago was)|how long (?:ago was|has it been since|since)) "
                    rf"(?P<name>{_NAMES}|christmas(?: day)?|new year'?s(?: day)?)$", re.I)


_IS_HOLIDAY = re.compile(r"^is (?P<day>today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day) (?:a )?holiday$", re.I)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


def _next(rule, today: date) -> date:  # type: ignore[no-untyped-def]
    day = rule(today.year)
    return day if day >= today else rule(today.year + 1)


def _said(day: date, today: date) -> str:
    year = f", {day.year}" if day.year != today.year else ""
    return f"{day.strftime('%A, %B')} {day.day}{year}"


def answer(text: str, today: date) -> str | None:
    """The reply, or None when this isn't one of these questions."""
    text = text.replace("’", "'").rstrip(" .!?")
    m = _CLOCKS.match(text)
    if m:
        which = (m.group("edge") or m.group("move") or "change").lower()
        spring, fall = _next(_SPRING, today), _next(_FALL, today)
        forward = which in ("start", "begin", "spring forward") or (which == "change" and spring < fall)
        day = spring if forward else fall
        way = "forward" if forward else "back"
        return f"The clocks go {way} an hour on {_said(day, today)}, at 2 AM."
    m = _IS_HOLIDAY.match(text)
    if m:
        said = m.group("day").lower()
        if said in _WEEKDAYS:
            day = today + timedelta(days=(_WEEKDAYS.index(said) - today.weekday()) % 7)
        else:
            day = today + timedelta(days=said == "tomorrow")
        name = next((n for n, r in _ALL if r(day.year) == day), None)
        if name:
            return f"Yes, {_said(day, today)} is {name}."
        upcoming, name = min((_next(r, day), n) for n, r in _ALL)
        return f"No, {_said(day, today)} isn't. The next holiday is {name}, {_said(upcoming, today)}."
    m = _SINCE.match(text)
    if m:
        said = m.group("name")
        name, rule = next((n, r) for p, n, r in (*_DAYS, (r"christmas(?: day)?", *_ALL[-2]),
                                                  (r"new year'?s(?: day)?", *_ALL[-1])) if re.fullmatch(p, said, re.I))
        day = rule(today.year)
        day = day if day <= today else rule(today.year - 1)
        away = (today - day).days
        if not away:
            return f"{name} is today."
        return f"{away} day{'s' if away != 1 else ''} since {name}, {_said(day, today)}."
    m = _ANY.match(text)
    if m:
        day, name = min((_next(r, today), n) for n, r in _ALL)
        away, unit = (day - today).days, m.group("unit")
        if unit and away:
            word = "sleep" if unit.lower() == "sleeps" else "day"
            return f"{away} {word}{'s' if away != 1 else ''} until {name}, {_said(day, today)}."
        return f"The next holiday is {name}, {'today' if not away else _said(day, today)}."
    m = _WHEN.match(text) or _UNTIL.match(text)
    if not m:
        return None
    name, rule = next((n, r) for p, n, r in _DAYS if re.fullmatch(p, m.group("name"), re.I))
    unit = m.groupdict().get("unit")
    if m.groupdict().get("this"):
        day = rule(today.year)
        return f"{name} {'was' if day < today else 'is'} {_said(day, today)}."
    day = _next(rule, today)
    away = (day - today).days
    if not away:
        return f"{name} is today."
    if not unit:
        return f"{name} is {_said(day, today)}."
    if unit.lower() == "weeks" and away >= 7:
        weeks, rest = divmod(away, 7)
        span = f"{weeks} week{'s' if weeks != 1 else ''}" + (f" and {rest} day{'s' if rest != 1 else ''}" if rest else "")
    else:
        word = "sleep" if unit.lower() == "sleeps" else "day"
        span = f"{away} {word}{'s' if away != 1 else ''}"
    return f"{span} until {name}, {_said(day, today)}."
