""""What day is March 3rd?": the calendar questions that are only arithmetic."""
from __future__ import annotations

import re
from calendar import isleap, monthrange
from datetime import date, datetime, timedelta, timezone, tzinfo

from ..tools.reminders import _NUMBER_WORD, parse_duration

_MONTHS = "january february march april may june july august september october november december".split()
_WEEKDAY_OF = re.compile(rf"^what day(?: of the week)? is (?:(?:the )?(?P<d1>\d{{1,2}})(?:st|nd|rd|th)? of (?P<m1>{'|'.join(_MONTHS)})"
                         rf"|(?P<m2>{'|'.join(_MONTHS)}) (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)(?P<ny> next year)?$", re.I)
_MONTH_LEFT = re.compile(r"^how many (?:more )?days(?: are)?(?: there)? (?:left (?:in )?(?:the|this) month|left in (?P<month>january|february|march|april|may|june|july|august|september|october|november|december)|(?:until|till|til) (?:the )?end of (?:the|this) month)$", re.I)
_MINUTES = re.compile(r"^(?:what(?:'s| is)|how much is|how long is|convert) (?P<n>\d{2,5}) (?:minutes (?:in|to|into) hours(?: and minutes)?|(?P<sec>seconds) (?:in|to|into) minutes(?: and seconds)?)$", re.I)
_MILITARY = re.compile(r"^what(?:'s| is) (?:(?:military|24 hour) time for (?P<a>[^?]+?)|(?P<b>[^?]+?) in (?:military|24 hour) time)$", re.I)
_REGULAR = re.compile(r"^what(?: time)?(?:'s| is) (?P<h>[01]\d|2[0-3]):?(?P<m>[0-5]\d)(?: in (?:regular|standard|normal) time)$", re.I)
_TWELVE = re.compile(r"^(?P<h>1[0-2]|0?[1-9])(?::(?P<m>[0-5]\d))? ?(?P<half>[ap])\.?m\.?$", re.I)
_NEAR = re.compile(r"^(?:(?:what(?:'s| is| was)|what (?:month|year) (?:is|was|will it be)) (?P<way>next|last) (?P<unit>month|year)"
                   r"|what (?P<unit2>month|year) (?:is|comes|was) (?P<way2>next|last))$", re.I)
_LEAP_LENGTH = re.compile(r"^how many days(?: are)?(?: there)? (?:are )?in a leap year$", re.I)
_WEEKS_A_YEAR = re.compile(r"^how many weeks(?: are)?(?: there)? (?:are )?in a year$", re.I)
_MONTHS_UNTIL = re.compile(rf"^how many months (?:until|till|til) (?P<month>{'|'.join(_MONTHS)})$", re.I)
_WEEKS_LEFT = re.compile(r"^how many weeks(?: are)?(?: there)?(?: left)? (?:left )?in (?:the|this) year$", re.I)
_WEEK_NO = re.compile(r"^(?:what week (?:of the year |number )?is (?:it|this(?: week)?)|what(?:'s| is) (?:the|this) week(?:'s)? number)$", re.I)
_MONTH_LENGTH = re.compile(rf"^how many days(?: are)?(?: there)? (?:are )?in (?P<month>{'|'.join(_MONTHS)}|(?:the|this) month)$", re.I)
_DAY_NO = re.compile(r"^what (?:day of the year is (?:it|this|today)|number day of the year is (?:it|today))$", re.I)
_QUARTER = re.compile(r"^(?:what|which) quarter (?:is (?:it|this)|are we in)$", re.I)
_WEEKEND_IN = re.compile(r"^how (?:many (?:more )?days|long)(?: is it)? (?:until|till|til) the weekend$", re.I)
_WEEKEND_NOW = re.compile(r"^is (?P<day>it|today|tomorrow)(?: the| a)? (?P<kind>weekend|weekday)(?: yet)?$", re.I)
_AGO = re.compile(r"^what (?:day|date|was the date|was the day)(?: was it| was)? "
                  rf"(?P<n>(?:\d+|a|{_NUMBER_WORD}) (?:day|week)s?) ago$", re.I)
_AGE = re.compile(r"^how old (?:is (?:someone|somebody|a person)|are you if you(?:'re| were)|am i if i (?:was|were)|would (?:someone|somebody) be if (?:they were )?|would (?:someone|somebody) (?=born))"
                  r" ?(?:who was )?born in (?P<year>(?:19|20)\d\d)(?: be)?$", re.I)
_FROM_DAY = re.compile(r"^what(?:(?:'s| is) (?:the )?(?:date|day)| day is) (?P<n>a|one|two|three|2|3) weeks? from "
                       r"(?P<day>tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)$", re.I)
_MONTH_EDGE = re.compile(r"^(?:what(?:'s| is)|what day is|when is) the (?P<edge>first|last)(?: day)? of (?P<which>next|this|the) month$", re.I)
_SEASON_START = re.compile(r"^(?:when is|when's|what day is|what(?:'s| is)) (?:the )?(?:first day of |start of )(?P<season>spring|summer|fall|autumn|winter)$", re.I)
_SEASON_BEGINS = re.compile(r"^when does (?P<season>spring|summer|fall|autumn|winter) (?:start|begin)$", re.I)
_SEASON_AWAY = re.compile(r"^how many (?:more )?(?P<unit>days|weeks)(?: are)?(?: there)?(?: left)? (?:until|till|til) "
                          r"(?:the )?(?:(?:first day|start) of )?(?P<season>spring|summer|fall|autumn|winter)(?: starts| begins)?$", re.I)
_SEASON_NOW = re.compile(r"^what season is (?:it|this)$", re.I)
_MONTH_OF_YEAR = re.compile(rf"^how many days(?: are)?(?: there)? (?:are )?in (?P<month>{'|'.join(_MONTHS)}) (?P<year>(?:19|20|21)\d\d)$", re.I)
_YEAR_OFF = re.compile(r"^what year (?:was (?:it )?(?P<ago>\d{1,3}) years? ago|(?:will it be|is it) (?:in (?P<a>\d{1,3}) years?|(?P<b>\d{1,3}) years? from now))$", re.I)
_YEARS_SINCE = re.compile(r"^how (?:long|many years) ago was (?:the year )?(?P<year>(?:19|20)\d\d)$", re.I)
_WAS_DAY = re.compile(rf"^what day(?: of the week)? was (?:(?:the )?(?P<d1>\d{{1,2}})(?:st|nd|rd|th)? of (?P<m1>{'|'.join(_MONTHS)})"
                      rf"|(?P<m2>{'|'.join(_MONTHS)}) (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)$", re.I)
_NEXT_LEAP = re.compile(r"^(?:when(?: is|'s)|what(?: is|'s)) the next leap year$", re.I)
_NEW_YEAR = re.compile(r"^how (?:long|many (?:more )?days)(?: is it)? (?:until|till|til) (?:the )?new year$", re.I)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_UNTIL_NTH = re.compile(r"^how many (?:more )?days(?: are)?(?: there)?(?: left)? (?:until|till|til) the (?P<n>\d{1,2})(?:st|nd|rd|th)$", re.I)
_FRIDAY_13 = re.compile(r"^(?:when(?: is|'s)|what(?: is|'s)) the next friday (?:the )?13th$", re.I)
_NTH_DAY = re.compile(rf"^(?:what(?:'s| is)|when is|what day is) the (?P<nth>first|second|third|fourth|last) (?P<day>{'|'.join(_WEEKDAYS)}) "
                      rf"(?:of|in) (?P<month>(?:next|this|the) month|{'|'.join(_MONTHS)})$", re.I)
_DAY_IN_YEAR = re.compile(rf"^what day(?: of the week)? (?:was|is|will) (?P<month>{'|'.join(_MONTHS)}) (?P<day>\d{{1,2}})(?:st|nd|rd|th)?,? "
                          r"(?P<year>(?:1[6-9]|2\d)\d\d)(?: be)?$", re.I)
_DATE_ON = re.compile(rf"^(?:what(?:(?:'s| is) the date| date is) (?:(?:on|this) )?(?P<day>{'|'.join(_WEEKDAYS)})"
                      rf"|what(?:'s| is) (?:this )?(?P<day2>{'|'.join(_WEEKDAYS)})'s date)$", re.I)
_DATE_LAST = re.compile(rf"^what (?:was the date|(?:date|day) was(?: it)?) (?:on )?last (?P<day>{'|'.join(_WEEKDAYS)})$", re.I)
_HOW_MANY_DAY = re.compile(rf"^how many (?P<day>{'|'.join(_WEEKDAYS)})s(?: are)?(?: there)? (?:are )?(?:in )?(?P<month>{'|'.join(_MONTHS)}|(?:the|this) month)$", re.I)
# "how many Fridays are left this year", "how many weekends until Christmas": counted from tomorrow
_DAYS_LEFT = re.compile(rf"^how many (?:more )?(?P<day>{'|'.join(_WEEKDAYS)}|weekend)s(?: are)?(?: there)?(?: left)? "
                        r"(?:(?P<year>(?:left )?(?:in )?(?:the|this) year)|(?:until|till|til) (?P<xmas>christmas))$", re.I)
_SEASONS = ("spring", "summer", "fall", "winter")


def _starts(year: int, tz: tzinfo | None) -> list[date]:
    """The equinoxes and solstices (Meeus' mean formula, northern hemisphere)."""
    y = (year - 2000) / 1000
    # shortcut: mean values only, within 20 minutes; add Meeus' periodic terms if one ever lands by midnight
    days = (2451623.80984 + 365242.37404 * y + .05169 * y * y, 2451716.56767 + 365241.62603 * y + .00325 * y * y,
            2451810.21715 + 365242.01767 * y - .11575 * y * y, 2451900.05952 + 365242.74049 * y - .06223 * y * y)
    noon = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    return [(noon + timedelta(days=jd - 2451545.0)).astimezone(tz).date() for jd in days]


_AM_PM = re.compile(r"^is it (?:a\.?m\.? or p\.?m|p\.?m\.? or a\.?m)(?:\.?)?(?: right now| now)?$", re.I)
_ZONE = re.compile(r"^what(?: is|'s)? (?:my |our |the |this )?time ?zone(?: (?:am i|are we) in| is (?:it|this)| here)?$", re.I)
_MORNING = re.compile(r"^is it (?:(?:the )?morning or (?:the )?(?:night|evening|afternoon)|(?:night|day) or (?:day|night))(?: right now| now)?$", re.I)
# "how much sleep will I get if I wake up at 6": the next 6 AM, counted from now
_SLEEP = re.compile(r"^(?:how (?:much|many hours(?: of)?) sleep (?:will|would|do|can) i get if i (?:wake|get) up at"
                    r"|if i (?:go to (?:bed|sleep)|fall asleep) (?:right )?now,? how (?:much|many hours(?: of)?) sleep (?:will|would|do|can) i get "
                    r"(?:before|by|until)) "
                    r"(?P<h>1[01]|[1-9])(?::(?P<m>[0-5]\d))?(?: ?a\.?m\.?)?(?: tomorrow)?$", re.I)
# "how many hours of sleep if I go to bed at 10 and wake at 6": bed is night and waking is morning unless said
_BED_TO_WAKE = re.compile(r"^how (?:much|many hours(?: of)?) sleep (?:(?:will|would|do) i get )?if i (?:go to (?:bed|sleep)|fall asleep) at "
                          r"(?P<a>1[0-2]|[1-9])(?::(?P<am>[0-5]\d))?(?: ?(?P<ah>[ap])\.?m\.?)? and (?:wake|get)(?: up)? at "
                          r"(?P<b>1[0-2]|[1-9])(?::(?P<bm>[0-5]\d))?(?: ?(?P<bh>[ap])\.?m\.?)?$", re.I)
_HOURS = r"(?: (?:for|to get|and get) (?P<n>[1-9]|1[0-2]) hours(?: of sleep)?)"
# "if I go to bed now when should I get up", "what time should I wake up for 8 hours of sleep"
_WAKE_AT = re.compile(rf"^(?:if i (?:go to (?:bed|sleep)|fall asleep) (?:right )?now,? (?:when|what time) (?:should|do) i (?:get|wake) up{_HOURS}?"
                      r"|(?:when|what time) (?:should|do) i (?:get|wake) up (?:for|to get) (?P<m>[1-9]|1[0-2]) hours(?: of sleep)?)$", re.I)
# "when should I go to bed to get up at 6": the next 6 AM, less the hours
_BED_AT = re.compile(r"^(?:when|what time) (?:should|do) i (?:need to )?go to (?:bed|sleep) (?:to (?:get|wake) up at|if i (?:(?:have|need) to )?(?:get|wake) up at) "
                     rf"(?P<h>1[01]|[1-9])(?::(?P<min>[0-5]\d))?(?: ?a\.?m\.?)?(?: tomorrow)?{_HOURS}?$", re.I)
# the same said hours first: "what time should I go to bed to get 8 hours if I wake at 6"
_BED_FOR = re.compile(rf"^(?:when|what time) (?:should|do) i (?:need to )?go to (?:bed|sleep){_HOURS} if i (?:wake|get)(?: up)? at "
                      r"(?P<h>1[01]|[1-9])(?::(?P<min>[0-5]\d))?(?: ?a\.?m\.?)?(?: tomorrow)?$", re.I)
_NOON = re.compile(r"^is it (?:noon|past noon|after noon)(?: yet)?$", re.I)
_DST = re.compile(r"^(?:when (?:is|does) (?:it )?daylight savings?(?: time)?(?: (?P<a>start|begin|end)s?)?"
                  r"|when do (?:the )?clocks? (?:change|(?P<b>spring forward|go forward)|(?P<c>fall back|go back)))(?: this year| again| next)?$", re.I)


def clock_answer(text: str, now: datetime, tz: tzinfo | None) -> str | None:
    """AM or PM, the time zone here, and the next clock change."""
    text = text.replace("’", "'").rstrip(" .!?")
    if _AM_PM.match(text):
        return f"{now.strftime('%p')}. It's {now.hour % 12 or 12}:{now.minute:02d}."
    if m := _SLEEP.match(text):
        up = now.replace(hour=int(m.group("h")), minute=int(m.group("m") or 0), second=0, microsecond=0)
        if up <= now:
            up += timedelta(days=1)
        # timestamps, so a clock change overnight counts
        hours, minutes = divmod(int(up.timestamp() - now.timestamp()) // 60, 60)
        if hours >= 14:  # asked in the daytime: he means from bedtime, which isn't known here
            return None
        rest = f" {_n(minutes, 'minute')}" if minutes else ""
        return f"{_n(hours, 'hour')}{rest} if you fall asleep now."
    if m := _WAKE_AT.match(text):
        if m.group("m") and 5 <= now.hour < 19:  # no "now" said in the daytime: he means from a bedtime unknown here
            return None
        hours = int(m.group("n") or m.group("m") or 8)
        # timestamps, so a clock change overnight counts
        up = datetime.fromtimestamp(now.timestamp() + hours * 3600, now.tzinfo)
        return f"Up at {_time(up)} gets you {_n(hours, 'hour')} from now."
    if m := _BED_TO_WAKE.match(text):
        def at(h: str, mins: str | None, half: str) -> int:
            return (int(h) % 12 + (12 if half.lower() == "p" else 0)) * 60 + int(mins or 0)
        bed, wake = m.group("a"), m.group("b")
        # an unsaid bedtime is night: 10 is PM, 12 and 1 to 6 are after midnight
        start = at(bed, m.group("am"), m.group("ah") or ("p" if 7 <= int(bed) <= 11 else "a"))
        hours, minutes = divmod((at(wake, m.group("bm"), m.group("bh") or "a") - start) % 1440, 60)
        rest = f" {_n(minutes, 'minute')}" if minutes else ""
        return f"{_n(hours, 'hour')}{rest}." if hours or minutes else None
    if m := _BED_AT.match(text) or _BED_FOR.match(text):
        hours = int(m.group("n") or 8)
        up = now.replace(hour=int(m.group("h")), minute=int(m.group("min") or 0), second=0, microsecond=0)
        if up <= now:
            up += timedelta(days=1)
        bed = datetime.fromtimestamp(up.timestamp() - hours * 3600, now.tzinfo)
        if bed <= now:
            left, mins = divmod(int(up.timestamp() - now.timestamp()) // 60, 60)
            rest = f" {_n(mins, 'minute')}" if mins else ""
            return f"Asleep now gets you {_n(left, 'hour')}{rest}."
        return f"Be asleep by {_time(bed)} for {_n(hours, 'hour')}."
    if _MORNING.match(text):
        part = ("Night" if now.hour < 5 or now.hour >= 21 else "Morning" if now.hour < 12
                else "Afternoon" if now.hour < 17 else "Evening")
        return f"{part}. It's {now.hour % 12 or 12}:{now.minute:02d} {now.strftime('%p')}."
    if _NOON.match(text):
        said = f"{now.hour % 12 or 12}:{now.minute:02d} {now.strftime('%p')}"
        return f"Yes, it's {said}." if now.hour >= 12 else f"Not yet, it's {said}."
    if _ZONE.match(text):
        # "CST" from a named zone, "Central Standard Time" from Windows itself
        name = now.tzname() or ""
        area = {"C": "Central", "E": "Eastern", "M": "Mountain", "P": "Pacific"}.get(name[:1])
        if area and (name[1:] in ("ST", "DT") or name.startswith(area)):
            return f"{area} time."
        return f"{name}." if name else None
    m = _DST.match(text)
    if not m:
        return None
    verb = (m.group("a") or "").lower()
    want = 1 if m.group("b") or verb in ("start", "begin") else -1 if m.group("c") or verb == "end" else 0

    def offset(day: date) -> timedelta:
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz)
        return (noon if tz else noon.astimezone()).utcoffset() or timedelta(0)

    day, was = now.date(), offset(now.date())
    for _ in range(400):
        day += timedelta(days=1)
        is_now = offset(day)
        if is_now != was and (not want or (is_now > was) == (want > 0)):
            how = "spring forward" if is_now > was else "fall back"
            return f"Clocks {how} {_on(day, now.date())}."
        was = is_now
    return None  # this zone never changes: the model can say so


def _on(day: date, today: date) -> str:
    year = f", {day.year}" if day.year != today.year else ""
    return f"{day.strftime('%A, %B')} {day.day}{year}"


def _time(at: datetime) -> str:
    return f"{at.hour % 12 or 12}:{at.minute:02d} {at.strftime('%p')}"


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def answer(text: str, today: date, tz: tzinfo | None = None) -> str | None:
    """The reply, or None when this isn't one of these questions."""
    text = text.replace("’", "'").rstrip(" .!?")
    # "when is the winter solstice" is asked of the same calendar as the first day of winter
    text = re.sub(r"\b(?:the )?(winter|summer) solstice$", r"the first day of \1", text, flags=re.I)
    text = re.sub(r"\b(?:the )?shortest day of the year$", "the first day of winter", text, flags=re.I)
    if re.match(r"^what (century|decade) (?:is it|are we in)$", text, re.I):
        return (f"The {today.year // 100 + 1}st century." if "century" in text.lower()
                else f"The {today.year // 10 % 10 * 10}s.")
    if re.match(r"^when (?:does (?:the|this) month end|is (?:the )?(?:last day|end) of (?:the|this) month)$", text, re.I):
        last = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return f"That's {_on(last, today)}."
    m = _DAY_IN_YEAR.match(text)
    if m:
        try:
            day = date(int(m.group("year")), _MONTHS.index(m.group("month").lower()) + 1, int(m.group("day")))
        except ValueError:
            return None
        verb = "was" if day < today else "is" if day == today else "will be"
        return f"{day.strftime('%B')} {day.day}, {day.year} {verb} a {day.strftime('%A')}."
    m = _DATE_ON.match(text)
    if m:  # the coming one, as reminders read it: on a Friday, "Friday" is a week off
        away = (_WEEKDAYS.index((m.group("day") or m.group("day2")).lower()) - today.weekday()) % 7 or 7
        return f"That's {_on(today + timedelta(days=away), today)}."
    m = _DATE_LAST.match(text)
    if m:  # the one before today: on a Friday, "last Friday" is a week back
        back = (today.weekday() - _WEEKDAYS.index(m.group("day").lower())) % 7 or 7
        return f"That was {_on(today - timedelta(days=back), today)}."
    m = _WAS_DAY.match(text)
    if m:  # "was": the one most recently gone by
        month = _MONTHS.index((m.group("m1") or m.group("m2")).lower()) + 1
        number = int(m.group("d1") or m.group("d2"))
        try:
            day = date(today.year, month, number)
            if day >= today:
                day = date(today.year - 1, month, number)
        except ValueError:
            return None
        year = f", {day.year}" if day.year != today.year else ""
        return f"{day.strftime('%B')} {day.day}{year} was a {day.strftime('%A')}."
    m = _UNTIL_NTH.match(text)
    if m and 1 <= (number := int(m.group("n"))) <= 31:  # the next month that has it, today not counted
        day = today + timedelta(days=1)
        while day.day != number:
            day += timedelta(days=1)
        return f"{_n((day - today).days, 'day')} until {_on(day, today)}."
    if _FRIDAY_13.match(text):
        day = today + timedelta(days=1)
        while not (day.day == 13 and day.weekday() == 4):
            day += timedelta(days=1)
        return f"That's {_on(day, today)}."
    m = _NTH_DAY.match(text)
    if m:
        said = m.group("month").lower()
        if said == "next month":
            year, month = divmod(today.year * 12 + today.month, 12)
            month += 1
        elif said.endswith(" month"):
            year, month = today.year, today.month
        else:
            month = _MONTHS.index(said) + 1
            year = today.year + (month < today.month)  # a month that's gone means the next one
        want = _WEEKDAYS.index(m.group("day").lower())
        hits = [d for d in range(1, monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == want]
        nth = {"first": 0, "second": 1, "third": 2, "fourth": 3, "last": -1}[m.group("nth").lower()]
        return f"That's {_on(date(year, month, hits[nth]), today)}."
    m = _HOW_MANY_DAY.match(text)
    if m:
        said, name = m.group("month").lower(), m.group("day").lower()
        month = today.month if said.endswith(" month") else _MONTHS.index(said) + 1
        year = today.year + (month < today.month)  # a month that's gone means the next one
        count = sum(date(year, month, d).weekday() == _WEEKDAYS.index(name) for d in range(1, monthrange(year, month)[1] + 1))
        when = f"{_MONTHS[month - 1].title()}{f' {year}' if year != today.year else ''}"
        return f"{when} has {count} {name.title()}s."
    m = _WEEKDAY_OF.match(text)
    if m:
        month = _MONTHS.index((m.group("m1") or m.group("m2")).lower()) + 1
        number = int(m.group("d1") or m.group("d2"))
        try:
            day = date(today.year + bool(m.group("ny")), month, number)
            if day < today:
                day = date(today.year + 1, month, number)
        except ValueError:  # February 30, or February 29 outside a leap year
            return None
        year = f", {day.year}" if day.year != today.year else ""
        return f"{day.strftime('%B')} {day.day}{year} is a {day.strftime('%A')}."
    m = _MONTH_LEFT.match(text)
    if m and (m.group("month") or f"{today:%B}").lower() == f"{today:%B}".lower():
        left = monthrange(today.year, today.month)[1] - today.day
        return f"{_n(left, 'day')} left in {today.strftime('%B')} after today."
    m = _MINUTES.match(text)
    if m and int(m.group("n")) >= 60:  # under an hour "in hours" is a fraction: the model's
        big, small = ("minute", "second") if m.group("sec") else ("hour", "minute")
        whole, rest = divmod(int(m.group("n")), 60)
        return f"{_n(whole, big)}{f' {_n(rest, small)}' if rest else ''}."
    m = _MILITARY.match(text)
    said = _TWELVE.match((m.group("a") or m.group("b")).strip()) if m else None
    if said:
        hour = int(said["h"]) % 12 + (12 if said["half"].lower() == "p" else 0)
        return f"{said['h'].lstrip('0')}:{said['m'] or '00'} {said['half'].upper()}M is {hour:02d}{said['m'] or '00'}."
    m = _REGULAR.match(text)
    if m:
        hour = int(m["h"])
        return f"{m['h']}{m['m']} is {hour % 12 or 12}:{m['m']} {'PM' if hour >= 12 else 'AM'}."
    m = _NEAR.match(text)
    if m:
        step = 1 if (m.group("way") or m.group("way2")).lower() == "next" else -1
        if (m.group("unit") or m.group("unit2")).lower() == "year":
            return f"{today.year + step}."
        year, month = divmod(today.year * 12 + today.month - 1 + step, 12)
        said = _MONTHS[month].title()
        return f"{said}{f' {year}' if year != today.year else ''}."
    m = _DAYS_LEFT.match(text)
    if m:
        if m.group("xmas"):  # up to, not counting, the day itself
            end = date(today.year + (today > date(today.year, 12, 25)), 12, 25) - timedelta(days=1)
            when = "before Christmas"
        else:
            end, when = date(today.year, 12, 31), f"left in {today.year} after today"
        name = m.group("day").lower()
        want = 5 if name == "weekend" else _WEEKDAYS.index(name)  # a weekend counts by its Saturday
        count = sum((today + timedelta(days=i)).weekday() == want for i in range(1, (end - today).days + 1))
        return f"{_n(count, name.title() if name != 'weekend' else name)} {when}."
    if _LEAP_LENGTH.match(text):
        return "366."
    if _WEEKS_A_YEAR.match(text):
        return "52 weeks and a day, or two days in a leap year."
    m = _MONTHS_UNTIL.match(text)
    if m:
        away = (_MONTHS.index(m.group("month").lower()) + 1 - today.month) % 12
        if away:  # this month's own name could mean now or a year off
            return f"{m.group('month').title()} starts {'next month' if away == 1 else f'{away} months from this one'}."
    if _WEEKS_LEFT.match(text):
        weeks, days = divmod((date(today.year, 12, 31) - today).days, 7)
        rest = f" and {_n(days, 'day')}" if days else ""
        return f"{_n(weeks, 'week')}{rest} left in {today.year} after today."
    if _WEEK_NO.match(text):
        return f"It's week {today.isocalendar()[1]}."
    m = _MONTH_LENGTH.match(text)
    if m:
        said = m.group("month").lower()
        month = today.month if said.endswith(" month") else _MONTHS.index(said) + 1
        year = today.year + (month < today.month)  # a month that's gone means the next one
        said = f"{_MONTHS[month - 1].title()}{f' {year}' if year != today.year else ''}"
        return f"{said} has {monthrange(year, month)[1]} days."
    m = _MONTH_OF_YEAR.match(text)
    if m:
        month, year = _MONTHS.index(m.group("month").lower()) + 1, int(m.group("year"))
        return f"{_MONTHS[month - 1].title()} {year} has {monthrange(year, month)[1]} days."
    m = _YEAR_OFF.match(text)
    if m:
        years = -int(m.group("ago")) if m.group("ago") else int(m.group("a") or m.group("b"))
        return f"{today.year + years}."
    m = _YEARS_SINCE.match(text)
    if m and (years := today.year - int(m.group("year"))) > 0:
        return f"{_n(years, 'year')} ago."
    if _NEXT_LEAP.match(text):
        return f"{next(y for y in range(today.year + 1, today.year + 9) if isleap(y))}."
    if _NEW_YEAR.match(text):
        away = (date(today.year + 1, 1, 1) - today).days
        return f"{_n(away, 'day')} until {_on(date(today.year + 1, 1, 1), today)}."
    if _DAY_NO.match(text):
        return f"It's day {today.timetuple().tm_yday} of {today.year}."
    if _QUARTER.match(text):
        return f"It's the {('first', 'second', 'third', 'fourth')[(today.month - 1) // 3]} quarter."
    weekend = today.weekday() >= 5
    if _WEEKEND_IN.match(text):
        if weekend:
            return "It's the weekend now."
        away = 5 - today.weekday()
        return "The weekend starts tomorrow." if away == 1 else f"{away} days until Saturday."
    if m := _WEEKEND_NOW.match(text):
        ahead = m.group("day").lower() == "tomorrow"
        day = today + timedelta(days=ahead)
        yes = (day.weekday() >= 5) == (m.group("kind").lower() == "weekend")
        return f"{'Yes' if yes else 'No'}, {'tomorrow is' if ahead else 'it' + chr(39) + 's'} {day.strftime('%A')}."
    m = _FROM_DAY.match(text)
    if m:
        named = m.group("day").lower()
        start = today + timedelta(days=1 if named == "tomorrow" else (_WEEKDAYS.index(named) - today.weekday()) % 7)
        weeks = {"a": 1, "one": 1, "two": 2, "three": 3}.get(m.group("n").lower()) or int(m.group("n"))
        return f"That's {_on(start + timedelta(weeks=weeks), today)}."
    m = _MONTH_EDGE.match(text)
    if m:
        first = today.replace(day=1)
        if m.group("which").lower() == "next":
            first = (first + timedelta(days=32)).replace(day=1)
        day = first if m.group("edge").lower() == "first" else first.replace(day=monthrange(first.year, first.month)[1])
        return f"That's {_on(day, today)}."
    m = _SEASON_START.match(text) or _SEASON_BEGINS.match(text) or _SEASON_AWAY.match(text)
    if m:
        season = m.group("season").lower()
        i = _SEASONS.index("fall" if season == "autumn" else season)
        day = _starts(today.year, tz)[i]
        if day < today:
            day = _starts(today.year + 1, tz)[i]
        unit, away = m.groupdict().get("unit"), (day - today).days
        if unit and away:
            n, rest = divmod(away, 7) if unit.lower() == "weeks" and away >= 7 else (0, away)
            span = [f"{v} {w}{'s' if v != 1 else ''}" for v, w in ((n, "week"), (rest, "day")) if v]
            return f"{' and '.join(span)} until {season}, {_on(day, today)}."
        return f"{season.title()} starts {_on(day, today)}."
    if _SEASON_NOW.match(text):
        begun = sum(day <= today for day in _starts(today.year, tz))
        return f"It's {_SEASONS[begun - 1]}."  # before March none has begun: -1 is winter
    m = _AGE.match(text)
    if m:
        age = today.year - int(m.group("year"))
        if age > 0:
            return f"{age - 1} or {age}, depending on whether the birthday has passed."
    m = _AGO.match(text)
    seconds = parse_duration(m.group("n")) if m else None
    if seconds and not seconds % 86400 and seconds <= 3660 * 86400:
        day = today - timedelta(seconds=seconds)
        year = f", {day.year}" if day.year != today.year else ""
        return f"That was {day.strftime('%A, %B')} {day.day}{year}."
    return None
