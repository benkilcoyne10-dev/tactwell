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
import random
import math
import re
from calendar import isleap
import time
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .. import measure
from ._extra import extra
from ..autonomy.snooze import _KEY as SNOOZE_KEY
from ..autonomy.snooze import MAX_MINUTES
from ..brain.switch import KEYS, setting
from ..brain.governor import status
from ..hal import readback
from ..hal.offline import HouseOffline, NotResponding, not_responding
from ..memory.store import light_action
from . import confirmed
from ..skillpack import unit_convert
from ..tools.reminders import _NUMBER_WORD, MISSED_AFTER_S, NUMBER_WORDS, next_repeat, parse_duration, parse_when
from ..tools.system import system_status
from ..usage import cost
from . import datequestions, holidays, quicksums
from .people import ALIASES, next_birthday, parse_birthday
from .shopping import ShoppingList
from . import morewords

log = logging.getLogger(__name__)

HITS_KEY = "instant.hits"
PARKED_KEY = "instant.parked"
_NAME = r"(?:basil|bazil|bazel|basel|dezil)"  # as the ears spell it ("He Dezil, what time is it?", Dec 2026)
# "he" is only a greeting when the name follows it
_LEAD = (rf"^(?:hey |ok |okay |he (?={_NAME}\b))?(?:{_NAME}[, ]+)?(?:please |can you |could you |would you )?"
         rf"(?:(?:um+|uh+|so|quick question|and(?= {_NAME}\b)|{_NAME}|just(?= (?:set|start|cancel|stop|turn|shut)\b))[, ]+)*")
_TAIL = r"(?: please| basil| thanks| thank you)*[.!?]*$"


_SET_REMINDER = r"^(?:set|create|make|add) (?:a |another )?reminder "


# Plain thanks, and nothing else: answered here instead of 4 s of thinking. Read before _norm, which drops a
# trailing "thank you". A "yes" or "no" in front means it answers something, so those go on to the model.
_THANKS = re.compile(
    rf"(?:(?:hey |ok |okay )?{_NAME} )?(?:(?:that was |that's |that is )?(?:fantastic|awesome|great|amazing|perfect) )?"
    rf"(?:thanks|thank you)(?: so much| very much)?(?: {_NAME})?")


def is_thanks(text: str) -> bool:
    return bool(_THANKS.fullmatch(" ".join(re.sub(r"[^a-z' ]+", " ", str(text or "").lower().replace("’", "'")).split())))


def is_bare_wake(text: str) -> bool:
    """"Hey Basil" and nothing else ("um, basil?"), never "sweet basil" or anything with an ask after it."""
    from ..voice.wakeword import DEFAULT_VARIANTS, FILLERS, PREFIXES

    words = re.findall(r"[a-z']+", str(text or "").lower())
    return (0 < len(words) <= 4 and any(w in DEFAULT_VARIANTS for w in words)
            and all(w in DEFAULT_VARIANTS or w in PREFIXES or w in FILLERS for w in words))


def _norm(text: str) -> str:
    """Whitespace and the "Basil, please …" wrapper gone; the user's capitals kept ("email Dana" stays "Dana")."""
    from ..timewords import normalize_times

    t = normalize_times(" ".join(str(text or "").replace("’", "'").split()))  # "330 pm" is 3:30 PM (Dec 7)
    t = re.sub(_LEAD, "", t, flags=re.I)
    t = re.sub(_TAIL, "", t, flags=re.I).strip(" ,.!?")
    t = re.sub(r"^get me up\b", "wake me up", t, flags=re.I)
    # "don't let me forget to …" and "in an hour remind me …" are "remind me …" said another way
    t = re.sub(r"^(?:don't|do not) let me forget to ", "remind me to ", t, flags=re.I)
    t = re.sub(rf"^(in (?:an?|half an|\d+|{_NUMBER_WORD}) (?:minute|hour)s?),? remind me (.+)$", r"remind me \2 \1", t,
               flags=re.I)
    # what speech-to-text slips on: a dropped plural, and "what time it is" for "what time is it"
    t = re.sub(r"^how many (day|sleep|week|hour|minute|second|cup|ounce|pint|quart|mile)\b(?= (?:are |is )?(?:there )?(?:until|till|til|in|left)\b)",
               r"how many \1s", t, flags=re.I)
    t = re.sub(r"^what (time|day) it is$", r"what \1 is it", t, flags=re.I)
    t = re.sub(r"^how much (?:of the day|time) is (?:there )?left(?: (?:in|of) (?:the day|today)| today)$",
               "how many hours until midnight", t, flags=re.I)
    # "70 degrees in celsius" names one scale: the other one is what it's in
    t = re.sub(r"\b(\d+) degrees (to|in|into) (celsius|fahrenheit)$",
               lambda m: f"{m[1]} {'fahrenheit' if m[3].lower() == 'celsius' else 'celsius'} {m[2]} {m[3]}", t, flags=re.I)
    t = re.sub(r"^spell ([a-z]+) for me$", r"how do you spell \1", t, flags=re.I)
    # "an alarm for 7 tomorrow morning" has said AM. 12 stays unread: noon or midnight
    if re.match(r"(?:set (?:an |the |my )?alarm|wake me)\b", t, re.I):
        t = re.sub(r"\b(at|for) (1[0-2]|[1-9]) ([0-5]\d)\b", r"\1 \2:\3", t)  # "6 30" is how it can be heard
        hour = r"(1[01]|[1-9])((?::[0-5]\d)?)"
        t = re.sub(rf"\btomorrow morning at {hour}$", r"tomorrow at \1\2 am", t, flags=re.I)
        t = re.sub(rf"\b{hour} tomorrow morning$", r"\1\2 am tomorrow", t, flags=re.I)
        t = re.sub(rf"\b{hour} in the morning\b", r"\1\2 am", t, flags=re.I)
    # "remind me every morning at 8" has said AM, "every evening at 7" PM
    if re.match(r"(?:remind me|set (?:a |another )?reminder)\b", t, re.I):
        t = re.sub(r"\b(every morning at (?:1[01]|[1-9])(?::[0-5]\d)?)(?= to | that | about |$)", r"\1 am", t, flags=re.I)
        t = re.sub(r"\b(every (?:evening|night) at (?:1[01]|[5-9])(?::[0-5]\d)?)(?= to | that | about |$)", r"\1 pm", t, flags=re.I)
    # "set a 6 am alarm" and "alarm for 6 am" are "set an alarm for 6 am"
    t = re.sub(rf"^(?:set (?:a |an )?(?=(?:{_CLOCK}) alarm$)|alarm for (?=(?:{_CLOCK})$))(.+?)(?: alarm)?$",
               r"set an alarm for \1", t, flags=re.I)
    # "set a reminder for 5 pm to call Mom" is "remind me at 5 pm to call Mom"
    t = re.sub(_SET_REMINDER + r"for (?=(?:\d{1,2}(?::\d\d)? ?[ap]\.?m|noon|midnight)\b)", "remind me at ", t, flags=re.I)
    return re.sub(_SET_REMINDER + r"(?:for (?=(?:tomorrow|tonight|this|next|on|in|the|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b))?",
                  "remind me ", t, flags=re.I)


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


_DAY_WORD = r"(?:today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_AND_DAY = _rx(rf"^(?:and |what about |how about )+(?:on |for )?(?P<day>{_DAY_WORD}|yesterday|the day after)$")
_ASKING = _rx(r"^(?:what|when|which|who|where|is|are|do i|will|any|how)\b")
FOLLOW_DAY_S = 120


def _hm(moment: Any) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def _day(due: Any, today: Any) -> str:
    """"today", "tomorrow", a weekday inside the week, else the date: a bare "Friday" two weeks out reads as this one."""
    ahead = (due.date() - today).days
    return "today" if ahead <= 0 else "tomorrow" if ahead == 1 else \
        due.strftime("%A") if ahead < 7 else f"{due.strftime('%B')} {due.day}"


# "I parked on level 3" then "where did I park": short, and it must name a place, so a question stays the model's
_PARKED = re.compile(r"^(?:remember (?:that )?)?i parked (?P<where>(?:on|in|at|by|near|next to|behind) "
                     r"(?:[\w'#-]+ ?){1,7})$", re.I)
_FORGET_PARKED = re.compile(r"^(?:forget|clear) (?:where i parked|my parking (?:spot|space))$", re.I)
_WHERE_PARKED = re.compile(r"^(?:where did i park(?: (?:my |the )?(?:car|truck))?|where(?:'s| is| am i) "
                           r"(?:my (?:car|truck) )?parked|where(?:'s| is) my (?:car|truck))$", re.I)


_DATE_NUMBERS = _rx(r"^what(?:'s| is) (?:today's date|the date(?: today)?) in (?:numbers|number form|digits)$")
# "memory" as in RAM: "how much do you remember" is another question
_BATTERY = _rx(r"^(?:what(?:'s| is) (?:my|the) battery(?: (?:at|level|percent(?:age)?))?|how(?:'s| is) (?:my|the) battery"
               r"|how much battery (?:is left|do i have(?: left)?)|battery(?: level| percent(?:age)?)?)$")
_MEMORY_FREE = _rx(r"^how much (?:memory|ram) is (?:free|available|left)(?: on (?:the|this|my) (?:pc|computer|laptop))?$")


_REPEATING = {"daily": "every day", "weekdays": "every weekday", "weekends": "every weekend day", "alternate": "every other day"}


def _repeating(repeat: str, due: Any) -> str:
    """"every weekday", a weekly one by its day, a monthly one by its date."""
    if repeat == "weekly":
        return f"every {due:%A}"
    if repeat == "biweekly":
        return f"every other {due:%A}"
    if repeat == "monthly":  # days 1 to 28 only
        return f"on the {due.day}{ {1: 'st', 2: 'nd', 3: 'rd', 21: 'st', 22: 'nd', 23: 'rd'}.get(due.day, 'th')} of every month"
    return _REPEATING.get(repeat, "")


def _said_day(due: Any, today: Any) -> str:
    """The day as it sits next to a time in a reply: nothing today, "on December 25" past this week."""
    ahead = (due.date() - today).days
    return "" if ahead <= 0 else f" on {_day(due, today)}" if ahead >= 7 else f" {_day(due, today)}"


def _day_after(question: str, today: Any) -> str | None:
    """The day word one past the day the question asked about; None a week or more out, where a name misleads."""
    said = re.search(rf"\b{_DAY_WORD}\b", question, re.I)
    word = said.group(0).lower() if said else "today"
    ahead = 1 + (0 if word == "today" else 1 if word == "tomorrow" else
                 (_WEEKDAYS.index(word) - today.weekday()) % 7 if word in _WEEKDAYS else -1)
    return ("today", "tomorrow")[ahead] if ahead < 2 else \
        _WEEKDAYS[(today.weekday() + ahead) % 7] if ahead < 7 else None


def uptime_instant(started: Any) -> Any:
    """An Instant extra: "how long have you been running", "when did you last restart". ``started`` returns when Basil started (epoch seconds)."""
    async def instant(t: str, person: bool) -> tuple[str, str] | None:
        if not re.fullmatch(r"how long have you been (?:up|running|on|awake)(?: for)?|when did you (?:last )?(?:re)?start(?:ed)?(?: up)?", " ".join(t.split()).strip(" ,.!?"),
                            re.I):
            return None
        return f"I've been running for {_span(time.time() - started())}.", "uptime"
    return instant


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


_TIME = _rx(r"^(?:what(?:'s| is) the time(?: (?:right )?now)?|what time is it(?: now| right now)?|time(?: check)?|got the time|do you (?:have|know) the time|(?:do you know|tell me) what time it is|tell me the time)$")
# one zone each, so a place with several ("Australia") stays the model's, as does any place not listed
_ZONES = {place: zone for zone, places in {
    "America/New_York": "new york|boston|washington dc|atlanta|miami|florida|virginia",
    "America/Chicago": "chicago|minneapolis|minnesota|madison|dallas|texas" + extra("instant.chicago_places", ""),
    "America/Denver": "denver|colorado", "America/Phoenix": "phoenix|arizona",
    "America/Los_Angeles": "los angeles|la|san francisco|seattle|california|las vegas",
    "America/Anchorage": "alaska", "Pacific/Honolulu": "hawaii|honolulu",
    "Europe/London": "london|england", "Europe/Dublin": "dublin|ireland", "Europe/Paris": "paris|france",
    "Europe/Berlin": "berlin|germany", "Europe/Rome": "rome|italy", "Europe/Madrid": "madrid|spain",
    "Asia/Tokyo": "tokyo|japan", "Asia/Seoul": "seoul|korea", "Asia/Shanghai": "beijing|shanghai|china",
    "Asia/Kolkata": "india|delhi|mumbai", "Asia/Dubai": "dubai", "Australia/Sydney": "sydney",
}.items() for place in places.split("|")}
_TIME_IN = _rx(r"^(?:what time is it|what(?:'?s| is) the time) in (?P<place>"
               + "|".join(map(re.escape, _ZONES)) + r")(?: now| right now)?$")
_AND_IN = _rx(r"^(?:and |what about |how about )+in (?P<place>" + "|".join(map(re.escape, _ZONES)) + r")$")
_PLACE = "(?P<place>" + "|".join(map(re.escape, _ZONES)) + ")"
_TIME_DIFF = _rx(r"^(?:what(?:'s| is) the )?time difference (?:to|with|in|from here to|between here and) " + _PLACE + "$"
                 r"|^how (?:far|many hours) (?:ahead|behind) is " + _PLACE.replace("place", "place2") + "$")
# "add 45 minutes to 2:15", "what's 2:15 plus 45 minutes": the clock time needs a colon or am/pm
_AMOUNT = r"(?P<n>\d{1,3}) (?P<unit>minute|hour)s?"
_CLOCK_AT = r"(?P<at>(?:1[0-2]|0?[1-9])(?::[0-5]\d(?: ?[ap]\.?m\.?)?| ?[ap]\.?m\.?))"
_PLUS_TIME = (_rx(rf"^add {_AMOUNT} to {_CLOCK_AT}$"),
              _rx(rf"^what(?:'s| is) {_CLOCK_AT} (?P<sign>plus|minus) {_AMOUNT}$"),
              _rx(rf"^what(?:'s| is) {_AMOUNT} (?P<sign>after|before|from) {_CLOCK_AT}$"))
# short options only: a real decision ("choose between taking the job and staying") is the model's
_OPTION = r"(?!(?:them|those|these|the two)\b)[\w'-]+(?: [\w'-]+)?"
_PICK_ONE = _rx(rf"^(?:pick one(?: for me)?[:,]?|(?:pick|choose) between) (?P<a>{_OPTION}) (?:or|and) (?P<b>{_OPTION})$")
_DATE = _rx(r"^(?:what(?:'s| is) (?:the date|today's date|the day)(?: today)?|what day (?:of the week )?is (?:it(?: today)?|today)"
                   r"|what's today|today's date|what is today|(?:tell|remind) me what (?:day|date) it is(?: today)?"
                   r"|what's today's date again|do you know what (?:(?:day|date) it is|the date is)(?: today)?)$")
_TIME_AND_DATE = _rx(r"^what(?:'s| is) the (?:time and (?:the )?date|date and (?:the )?time)$")
_MONTH_YEAR = _rx(r"^what (?P<part>month|year) is (?:it(?: now| right now)?|this)$")
# "what's the date on Friday": the coming one. "next Tuesday" is two readings, so the model takes it
_DATE_ON = _rx(r"^(?:what date is (?:this )?|what(?:'s| is) (?:the date (?:on |this )?|(?:this )?(?=\w+day's date$)))"
               r"(?P<when>(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?:'s date)?$")
_IS_DAY = _rx(r"^is (?P<day>it|today|tomorrow) (?:a )?(?P<name>(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: today| yet)?$")
# one word only; bare "spell check" is a request, so it needs "how do you spell" or "spell the word"
_SPELL = _rx(r"^(?:how do (?:you|i) spell|spell the word) (?P<word>[a-z]{2,30})$")
# "Sam's birthday is March 3"
_BIRTHDAY_SAID = _rx(r"^(?P<who>(?:my )?[a-z]{2,20})'s birthday is (?P<day>[a-z0-9 /.-]{3,20})$")
_MY_BIRTHDAY = _rx(r"^(?:(?P<when>when is|when's)|how many (?:more )?(?P<unit>days|sleeps)(?: are)?(?: there)?(?: left)? "
                   r"(?:until|till|til)|how long (?:is it )?(?:until|till|til)) my (?:next )?birthday$")
_THEIR_BIRTHDAY = _rx(r"^(?:(?:when(?: is|'s)|how many (?:more )?(?:days|sleeps)(?: are)?(?: there)?(?: left)? (?:until|till|til)"
                      r"|how long (?:is it )?(?:until|till|til)) (?P<who>(?:my )?[a-z]{2,20})'s (?:next )?birthday"
                      r"|(?P<next>(?:whose|who's) birthday is (?:next|coming up)|who has the next birthday))$")
# bare "spell Wednesday"; "spell check", "spell it" and "spell that" are requests about something else
_SPELL_BARE = _rx(r"^spell (?!(?:check|it|that|this|them|everything)$)(?P<word>[a-z]{2,30})$")
_COIN = _rx(r"^(?:flip|toss) (?:a |the )?coin(?: for me)?$|^(?:pick )?heads or tails$")
_DICE = _rx(r"^roll (?:(?P<two>two|2) dice|(?:a |the )?(?:die|dice)|(?:a )?d(?P<sides>4|6|8|10|12|20|100))(?: for me)?$")
_PICK = _rx(r"^(?:pick|give me|choose) (?:a )?(?:random )?number (?:between|from) (?P<a>\d{1,6}) (?:and|to) (?P<b>\d{1,6})$")
_ANY_NUMBER = _rx(r"^(?:(?:pick|give me|choose) a random number|(?:pick|choose) a number|random number)(?: for me)?$")
_LETTER = _rx(r"^(?:(?:pick|give me|choose) )?a random letter(?: for me)?$|^random letter$")
_RPS = _rx(r"^(?:(?:let's )?play )?rock,? paper,? (?:and )?scissors$")
_THERE = _rx(r"^(?:(?:are )?you (?:still )?(?:there|awake|listening)|(?:do you )?hear me)$")  # _norm takes "can you" off
_DATE_AFTER = _rx(r"^what(?: day is|'s| is) (?:it )?(?:the )?day after tomorrow$")
_DATE_TOMORROW = _rx(r"^(?:what(?:'s| is) (?:tomorrow's date|the date tomorrow)|what day is (?:it )?tomorrow|what(?:'s| is) tomorrow)$")
# "how many days until Christmas": a weekday, a date or a holiday parse_when knows; anything else is the model's
_HOLIDAY = r"christmas(?: eve| day)?|new year'?s(?: eve| day)?"
def _holiday(said: str) -> str:
    """"New year's" and "new years day" as parse_when spells it."""
    return re.sub(r"^new year'?s(?= eve$| day$|$)( eve)?(?: day)?$", lambda m: "new year's" + (m.group(1) or " day"), said.lower())


_DAYS_UNTIL = _rx(r"^how (?:many (?:more )?(?P<unit>days|sleeps|weeks)(?: are)?(?: there)?(?: left)?|(?:long(?: is it)?|much time(?: is there| do i have)?(?: left)?)(?= (?:until|till|til) )) "
                  r"(?:until|till|til|between (?:now|today) and) "
                  rf"(?P<when>(?:mon|tues|wednes|thurs|fri|satur|sun)day|{_HOLIDAY}"
                  r"|(?:january|february|march|april|may|june|july|august|september|october|november|december) "
                  r"\d{1,2}(?:st|nd|rd|th)?"
                  r"|january|february|march|april|may|june|july|august|september|october|november|december)$")
# "how many business days until Friday": Monday to Friday after today, the day itself counted
_WEEKDAYS_UNTIL = _rx(r"^how many (?:business|work|week|working) ?days(?: are)?(?: there)?(?: left)? (?:until|till|til) "
                      rf"(?P<when>(?:mon|tues|wednes|thurs|fri|satur|sun)day|{_HOLIDAY}"
                      r"|(?:january|february|march|april|may|june|july|august|september|october|november|december) "
                      r"\d{1,2}(?:st|nd|rd|th)?)$")
# "how many days between March 3rd and April 10th": this year; an earlier second date is next year's
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH_DAY = rf"(?:{'|'.join(_MONTHS)}) \d{{1,2}}(?:st|nd|rd|th)?"
# "how many days since January 1st": the last one that has happened. Month and day only: Thanksgiving moves
_DAYS_SINCE = _rx(r"^how (?:many days (?:(?:has it been |is it )?since|ago was)|long (?:(?:has it been |is it )?since|ago was)) "
                  rf"(?P<month>{'|'.join(_MONTHS)}) (?P<day>\d{{1,2}})(?:st|nd|rd|th)?$")
_DAYS_BETWEEN = _rx(r"^how many days(?: are)?(?: there)? "
                    rf"(?:between (?P<a>{_MONTH_DAY}) and (?P<b>{_MONTH_DAY})|from (?P<c>{_MONTH_DAY}) (?:to|until|till) (?P<d>{_MONTH_DAY}))$")


def _days_between(m: re.Match[str], today: date) -> str | None:
    def read(said: str, year: int) -> date:
        month, day = said.lower().split()
        return date(year, _MONTHS.index(month) + 1, int(day.rstrip("stndrh")))

    first, second = m.group("a") or m.group("c"), m.group("b") or m.group("d")
    try:
        start = read(first, today.year)
        end = read(second, today.year)
        if end < start:
            end = read(second, today.year + 1)
    except ValueError:  # February 30
        return None
    n = (end - start).days
    return f"{n} day{'s' if n != 1 else ''}."


_DATE_YESTERDAY = _rx(r"^(?:what (?:was|is) (?:yesterday's date|the date yesterday)|what(?:'s| is) yesterday's date"
                      r"|what day was (?:it )?yesterday)$")
_WEEK_LEFT = _rx(r"^how many days(?: are)?(?: there)?(?: left (?:in (?:the|this) week|this week)| (?:until|till|til) (?:the )?end of (?:the|this) week)$")
_YEAR_LEFT = _rx(r"^how many days(?: are)?(?: there)?(?: left (?:in (?:the|this) year)| (?:until|till|til) (?:the )?end of (?:the|this) year)$")
_LEAP = _rx(r"^is (?:it|this(?: year)?|(?P<next>next year)|(?P<year>(?:19|20|21)\d\d)) a leap year$")
# "what time will it be in 45 minutes", "what's the date 30 days from now"; parse_duration judges the span
_TIME_LATER = _rx(r"^(?:(?:what time (?:will it be|is it going to be|is it)|what(?:'s| is) the time) (?:in(?P<a> .+?)|(?P<b>.+?) from now)"
                  r"|what(?:'s| is) (?P<c>.+? (?:minute|hour)s?) from now)$")
_DATE_LATER = _rx(r"^what(?:(?:'s| is| will)(?: the)?)? (?:date|day)(?: will it be| will it| is it going to be| is it| is| will be)? "
                  r"(?:in (?P<a>.+?(?:day|week)s?)|(?P<b>.+?(?:day|week)s?) from (?:now|today))$")
_TIME_AGO = _rx(r"^what time was it (?P<span>.+? (?:minute|hour)s?) ago$")
# "what's 30 days from now", "what was the date 90 days ago": the span must be days or weeks
_SPAN_FROM_NOW = _rx(r"^what(?:'s| is) (?P<span>\w+(?: \w+)? (?:day|week)s?) from (?:now|today)$")
# "add 90 days to today", "today plus 3 weeks"
_ADD_TO_TODAY = _rx(r"^(?:add (?=.+ to today$)|today plus )(?P<span>\w+(?: \w+)? (?:day|week)s?)(?: to today)?$")
# "what's 3 weeks from Friday", "what's the date 10 days after tomorrow": the coming weekday, today included
_SPAN_FROM_DAY = _rx(r"^what(?:(?:'s| is)(?: the date)?| date is) (?P<span>\w+(?: \w+)? (?:day|week)s?) (?:from|after) "
                     r"(?P<from>tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)$")
_DATE_AGO = _rx(r"^what (?:was the date|date was it|day was it|was the day) (?P<span>\w+(?: \w+)? (?:day|week)s?) ago$")
# "what day is the 25th": the next one
_DAY_OF = _rx(r"^what day(?: of the week)? is the (?P<day>\d{1,2})(?:st|nd|rd|th)$")
_HOLIDAY_DAY = _rx(rf"^(?:what day is|when is|when's|what day of the week is) (?P<when>{_HOLIDAY})(?: this year| on)?$")
# "how long until 5 pm": a clock time only; "until my flight" is the model's
_TIME_UNTIL = _rx(r"^how (?:long|much time(?: is there| do i have)?|many (?:hours|minutes))(?: is it)?(?: left)? "
                  r"(?:until|till|til) (?P<when>(?:1[0-2]|0?[1-9])(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?|noon|midnight)"
                  r"(?P<tomorrow>(?<=[m.]) tomorrow)?$")  # "9 tomorrow" without am or pm is two readings
# "how long since noon": the last time the clock said it
_TIME_SINCE = _rx(r"^how (?:long|much time|many (?P<unit>hours|minutes))(?: has it been| is it)? since "
                  r"(?P<when>(?:1[0-2]|0?[1-9])(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?|noon|midnight)$")
# "how many hours between 9 am and 5:30 pm": both need am or pm (or noon, midnight), or it's two readings
_CLOCK = r"(?:1[0-2]|0?[1-9])(?::[0-5]\d)? ?[ap]\.?m\.?|noon|midnight"
_BETWEEN = _rx(r"^(?:how (?:long|much time|many (?:hours|minutes))(?: is(?: it| there)?| are(?: there| in)?)?|what(?:'s| is) the time difference) "
               rf"(?:between (?P<a>{_CLOCK}) and (?P<b>{_CLOCK})|from (?P<c>{_CLOCK}) (?:to|until|till) (?P<d>{_CLOCK}))$")


def _minute_of_day(said: str) -> int:
    said = said.lower().replace(".", "").replace(" ", "")
    if said in ("noon", "midnight"):
        return 720 if said == "noon" else 0
    hour, _, minute = said[:-2].partition(":")
    return (int(hour) % 12 + (12 if said.endswith("pm") else 0)) * 60 + int(minute or 0)


def _plus_time(m: re.Match[str]) -> str:
    """A clock time plus or minus an amount. No am or pm said means none in the answer."""
    at = m.group("at").lower().replace(".", "").replace(" ", "")
    half = at[-2:] if at.endswith(("am", "pm")) else ""
    hour, _, minute = at.removesuffix(half).partition(":")
    start = (int(hour) % 12 + (12 if half == "pm" else 0)) * 60 + int(minute or 0)
    amount = int(m.group("n")) * (60 if m.group("unit").lower() == "hour" else 1)
    if m.re in _LEAVE or (m.groupdict().get("sign") or "").lower() in ("minus", "before"):
        amount = -amount
    day, total = divmod(start + amount, 1440)
    h, mins = divmod(total, 60)
    said = f"{h % 12 or 12}:{mins:02d}"
    if not half:
        return f"{said}."
    where = " the next day" if day > 0 else " the day before" if day < 0 else ""
    return f"{said} {'PM' if h >= 12 else 'AM'}{where}."


def _since(said: str, now: Any) -> int | None:
    """Time passed since a clock time. No am or pm said: whichever of the two was more recent."""
    at = said.lower().replace(".", "").replace(" ", "")
    if at in ("noon", "midnight") or at.endswith("m"):
        then, period = _minute_of_day(at), 1440
    else:
        hour, _, minute = at.partition(":")
        then, period = int(hour) % 12 * 60 + int(minute or 0), 720
    return (now.hour * 60 + now.minute - then) % period or None


# "what time should I leave to get there by 5 if it takes 25 minutes": the clock minus the drive
_LEAVE_WHEN = (r"(?:what time (?:should|do|would) i(?: need to| have to)? leave|when (?:should|do) i(?: need to| have to)? leave)"
               r" to (?:get|be|arrive) (?:there|home) (?:by|at)")
_DRIVE = r"(?:it takes|the drive (?:is|takes)|it's) (?P<n>\d{1,3}) (?P<unit>minute|hour)s?(?: to get there)?"
_LEAVE_AT = r"(?P<at>(?:1[0-2]|0?[1-9])(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?)"
_LEAVE = (_rx(rf"^{_LEAVE_WHEN} {_LEAVE_AT},? (?:if|and) {_DRIVE}$"),
          _rx(rf"^if {_DRIVE},? {_LEAVE_WHEN} {_LEAVE_AT}$"))
# "if I save 20 dollars a week how much is that in a year": only the multiplication, no advice
_SAVE = _rx(r"^if i (?:save|put away|set aside) \$?(?P<n>\d{1,6}(?:\.\d\d)?)(?: dollars| bucks)? (?:a|per|every|each) "
            r"(?P<per>day|week|month),? (?:how much (?:is that|will i have|would i have|is it)? ?"
            r"(?:in|after|over) (?:(?P<k>\d{1,2}|a|one) )?(?P<span>year)s?|what(?:'s| is) that (?:in )?a year)$")


def _saved(m: re.Match[str]) -> str:
    years = m.group("k") or "1"
    years = 1 if years.lower() in ("a", "one") else int(years)
    total = float(m.group("n")) * {"day": 365, "week": 52, "month": 12}[m.group("per").lower()] * years
    return f"${total:,.2f}.".replace(".00.", ".")


def _between(m: re.Match[str]) -> str | None:
    start, end = (_minute_of_day(m.group(x) or m.group(y)) for x, y in ("ac", "bd"))
    minutes = (end - start) % 1440  # an earlier end is the next day: 10 pm to 6 am
    return f"{_asked_span(m.string, minutes)}." if minutes else None


def _asked_span(said: str, minutes: int) -> str:
    """"How many minutes" is answered in minutes: 90 minutes, not 1 hour 30."""
    if said.lower().startswith("how many minutes"):
        return f"{minutes:,} minute{'s' if minutes != 1 else ''}"
    return _span(minutes * 60)
# one sum with digits: "what's 15 percent of 80", "12 times 8". No "/" or "-": "what is 9/11" isn't a division
_N = r"(?:\d{1,3}(?:,\d{3}){1,3}|\d{1,12})(?:\.\d{1,6})?"
# without "what's", only a sum said in words: "2 x 4" is lumber
_MATH = _rx(rf"^(?:(?:what(?:'s| is)|how much is|calculate) |(?={_N} ?(?:percent of|% of|plus|minus|times|multiplied by|divided by) ))(?P<a>{_N}) ?(?P<op>percent of|% of|plus|\+|minus|times"
            rf"|multiplied by|x|\*|divided by) ?(?P<money>\$)?(?P<b>{_N})(?P<bucks> (?:dollars|bucks))?$")


# the same sum said as an order; the whole utterance, so "add 5 and 7 to my list" stays a list item
_ORDERS = [(_rx(p), r) for p, r in (
    (rf"^add ({_N}) (?:and|to|plus) ({_N})$", r"calculate \1 plus \2"),
    (rf"^subtract ({_N}) from ({_N})$", r"calculate \2 minus \1"),
    (rf"^multiply ({_N}) (?:by|and|times) ({_N})$", r"calculate \1 times \2"),
    (rf"^divide ({_N}) by ({_N})$", r"calculate \1 divided by \2"),
    (rf"^(?:(?:what(?:'s| is)|calculate) )?the square of ({_N})$", r"calculate \1 times \1"),
    (rf"^(?:(?:what(?:'s| is)|calculate) )?double ({_N})$", r"calculate \1 times 2"),
    (rf"^(?:(?:what(?:'s| is)|calculate) )?triple ({_N})$", r"calculate \1 times 3"))]


def _math(m: re.Match[str]) -> str:
    a, b = (float(m.group(g).replace(",", "")) for g in ("a", "b"))
    op = m.group("op").lower()
    if op == "divided by" and not b:
        return "You can't divide by zero."
    v = a * b / 100 if "of" in op else a + b if op in ("plus", "+") else a - b if op == "minus" \
        else a / b if op == "divided by" else a * b
    if m.group("money") or m.group("bucks"):
        return f"That's ${v:,.2f}."
    return _number(v)


def _number(v: float) -> str:
    shown = f"{v:,.4f}".rstrip("0").rstrip(".")
    exact = abs(float(shown.replace(",", "")) - v) <= 1e-9 * max(1.0, abs(v))
    return f"That's {shown}." if exact else f"About {shown}."


_ASK = r"^(?:what(?:'s| is)|how much is|calculate) "
# "what's 7 times 8 plus 3": two or more signs, times and divided by first. Needs "what's", like the lumber rule
_OP = r"(?:plus|\+|minus|times|multiplied by|divided by|x|\*)"
_CHAIN = _rx(rf"{_ASK}(?P<sum>{_N}(?: ?{_OP} ?{_N}){{2,6}})$")


def _chain(m: re.Match[str]) -> str:
    parts = re.findall(rf"{_N}|{_OP}", m.group("sum"), re.I)
    terms = [float(parts[0].replace(",", ""))]  # added up at the end; times and divide work on the last one
    for op, said in zip(parts[1::2], parts[2::2]):
        op, n = op.lower(), float(said.replace(",", ""))
        if op in ("plus", "+", "minus"):
            terms.append(-n if op == "minus" else n)
        elif op == "divided by":
            if not n:
                return "You can't divide by zero."
            terms[-1] /= n
        else:
            terms[-1] *= n
    return _number(sum(terms))


_ONE_NUMBER = _rx(rf"^(?:(?:what(?:'s| is)|how much is|calculate) )?(?:(?P<frac>(?:a )?half|(?:a|one) (?:third|quarter|fourth)|(?:two|2) thirds|(?:three|3) (?:quarters|fourths)) of (?P<h>{_N})|(?:the )?square root of (?P<root>{_N})|(?P<sq>{_N}) squared|(?P<cube>{_N}) cubed|(?P<base>{_N}) to the (?:power of (?P<exp>\d{{1,2}})|(?P<nth>\d{{1,2}})(?:st|nd|rd|th)(?: power)?))$")
_TIP = _rx(rf"^(?:(?:what(?:'s| is)|how much is|calculate|add) )?(?:an? )?(?P<pct>\d{{1,3}}) ?(?:percent|%) tip (?:on|for|to) \$?(?P<bill>{_N})(?: dollars| bucks)?$")
_WAYS = {w: n for n, w in enumerate("two three four five six seven eight nine ten".split(), 2)}
_COUNT = r"(?P<n>[2-9]|[1-9]\d|" + "|".join(_WAYS) + r")"
# money only ("$84" or "84 dollars"): "split 84 three ways" could be anything
_SPLIT = _rx(rf"^split (?:\$(?P<a>{_N})|(?P<b>{_N}) (?:dollars|bucks)) "
             rf"(?:{_COUNT} ways|(?:between|among) (?:{_COUNT.replace('<n>', '<p>')}) (?:people|of us))$")


# a score: "what percent is 42 out of 50", "12 is what percent of 80"
_PERCENT = _rx(rf"^(?:(?:what(?:'s| is) )?(?P<a>{_N}) (?:out )?of (?P<b>{_N}) (?:as a percent(?:age)?|in percent)"
               rf"|what percent(?:age)? is (?P<c>{_N}) (?:out )?of (?P<d>{_N})"
               rf"|(?:what(?:'s| is) )?(?P<e>{_N}) is what percent(?:age)? of (?P<f>{_N})"
               rf"|what grade is (?P<g>{_N}) out of (?P<h>{_N}))$")


def _percent(m: re.Match[str]) -> str:
    part, whole = (float((m.group(x) or m.group(y) or m.group(z) or m.group(w)).replace(",", "")) for x, y, z, w in ("aceg", "bdfh"))
    if not whole:
        return "You can't divide by zero."
    v = part / whole * 100
    shown = f"{v:,.1f}".removesuffix(".0")
    return f"{'' if abs(float(shown.replace(',', '')) - v) < 1e-9 else 'About '}{shown}%."


_FRACTIONS = {"half": 1 / 2, "third": 1 / 3, "quarter": 1 / 4, "fourth": 1 / 4, "thirds": 2 / 3, "quarters": 3 / 4,
              "fourths": 3 / 4}


def _one_number(m: re.Match[str]) -> str | None:
    if m.group("base"):
        base, exp = float(m.group("base").replace(",", "")), int(m.group("exp") or m.group("nth"))
        # past 15 digits a float stops being exact, so the model takes it
        return _number(base ** exp) if exp * math.log10(max(base, 1)) <= 15 else None
    v = float((m.group("h") or m.group("root") or m.group("sq") or m.group("cube")).replace(",", ""))
    return _number(v * _FRACTIONS[m.group("frac").split()[-1].lower()] if m.group("frac") else v ** 0.5 if m.group("root") else v ** 3 if m.group("cube") else v * v)


def _tip(m: re.Match[str]) -> str:
    pct, bill = int(m.group("pct")), float(m.group("bill").replace(",", ""))
    tip = round(bill * pct / 100, 2)
    article = "An" if str(pct).startswith("8") or pct in (11, 18) else "A"
    return f"{article} {pct}% tip is ${tip:,.2f}, ${bill + tip:,.2f} total."


# a sale price: "what's 30% off $80". Says dollars only when he did
_OFF = _rx(_ASK + rf"(?P<pct>\d{{1,3}}) ?(?:percent|%) off (?:of )?(?P<sign>\$)?(?P<price>{_N})(?P<word> dollars| bucks)?$")


def _off(m: re.Match[str]) -> str | None:
    pct, price = int(m.group("pct")), float(m.group("price").replace(",", ""))
    if pct > 100:
        return None
    saved = round(price * pct / 100, 2)
    if m.group("sign") or m.group("word"):
        return f"${price - saved:,.2f}, you save ${saved:,.2f}."
    return _number(round(price - saved, 2))


# "what's the sales tax on $50 at 8 percent": he names the rate, Basil never assumes one
_TAX = _rx(rf"^(?:(?:what(?:'s| is)|how much is|calculate) )?(?:the )?(?:sales )?tax on \$?(?P<price>{_N})(?: dollars| bucks)? at (?P<pct>\d{{1,2}}(?:\.\d{{1,3}})?) ?(?:percent|%)$")


def _tax(m: re.Match[str]) -> str:
    price = float(m.group("price").replace(",", ""))
    tax = round(price * float(m.group("pct")) / 100, 2)
    return f"${tax:,.2f} tax, ${price + tax:,.2f} total."


# "what's the average of 80, 90 and 95". A list needs ", " or " and ", so "1,000" stays one number
_SEP = r"(?:, (?:and )?| and )"
_AVERAGE = _rx(_ASK + rf"the (?:average|mean) of (?P<list>{_N}(?:{_SEP}{_N}){{1,19}})$")


# "add up 12, 19 and 7", "what's the total of 4 and 9"
_ADD_UP = _rx(rf"^(?:add up|(?:what(?:'s| is)|calculate) the (?:sum|total) of) (?P<list>{_N}(?:{_SEP}{_N}){{1,19}})$")


def _add_up(m: re.Match[str]) -> str:
    return _number(sum(float(v.replace(",", "")) for v in re.split(_SEP, m.group("list"), flags=re.I)))


def _average(m: re.Match[str]) -> str:
    values = [float(v.replace(",", "")) for v in re.split(_SEP, m.group("list"), flags=re.I)]
    return _number(sum(values) / len(values))


# "7 squared plus 1": the power is worked first, then the sum reads as usual. A lone "7 squared" is _ONE_NUMBER's
_POWERED = _rx(rf"({_N}) (squared|cubed)")


def _powered(m: re.Match[str]) -> str:
    v = float(m.group(1).replace(",", "")) ** (2 if m.group(2).lower() == "squared" else 3)
    return f"{v:.6f}".rstrip("0").rstrip(".")


# "the sum of 4 5 and 6", "the product of 6 and 7", "the difference between 90 and 34"
_NAMED = _rx(_ASK + rf"the (?:sum of (?P<list>{_N}(?:(?:, (?:and )?| and | ){_N}){{1,19}})"
             rf"|product of (?P<a>{_N}) and (?P<b>{_N})|difference between (?P<c>{_N}) and (?P<d>{_N}))$")


def _named(m: re.Match[str]) -> str:
    if m.group("list"):
        return _number(sum(float(v.replace(",", "")) for v in re.findall(_N, m.group("list"))))
    a, b, c, d = (float(v.replace(",", "")) if v else 0.0 for v in m.group("a", "b", "c", "d"))
    return _number(a * b if m.group("a") else abs(c - d))


def _split(m: re.Match[str]) -> str:
    total = float((m.group("a") or m.group("b")).replace(",", ""))
    said = (m.group("n") or m.group("p")).lower()
    n = _WAYS.get(said) or int(said)
    each = round(total / n, 2)
    return f"{'' if abs(each * n - total) < 0.001 else 'About '}${each:,.2f} each."


# "convert 100 kilos to pounds", "how many cups in a gallon". Spoken word -> (converter code, one, many)
_UNITS = {w: (code, one, many) for code, one, many in (
    ("kg", "kilo", "kilos"), ("kg", "kilogram", "kilograms"), ("g", "gram", "grams"), ("lb", "pound", "pounds"),
    ("oz", "ounce", "ounces"), ("mi", "mile", "miles"), ("km", "kilometer", "kilometers"), ("m", "meter", "meters"),
    ("cm", "centimeter", "centimeters"), ("ft", "foot", "feet"), ("in", "inch", "inches"), ("yd", "yard", "yards"),
    ("l", "liter", "liters"), ("ml", "milliliter", "milliliters"), ("gal", "gallon", "gallons"),
    ("qt", "quart", "quarts"), ("pt", "pint", "pints"), ("cup", "cup", "cups"), ("tbsp", "tablespoon", "tablespoons"), ("tsp", "teaspoon", "teaspoons"), ("f", "degree Fahrenheit", "degrees Fahrenheit"),
    ("c", "degree Celsius", "degrees Celsius"),
) for w in (one.split()[-1].lower(), many.split()[-1].lower())}
# short names as typed ("5 km", "72 f to c"); not "in", which is also the word between the units
_UNITS.update({short: _UNITS[word] for short, word in (
    ("km", "kilometers"), ("kg", "kilos"), ("kgs", "kilos"), ("lb", "pounds"), ("lbs", "pounds"), ("oz", "ounces"),
    ("mi", "miles"), ("ft", "feet"), ("cm", "centimeters"), ("ml", "milliliters"), ("f", "fahrenheit"), ("c", "celsius"))})
_MPH, _KPH = ("mph", "mile per hour", "miles per hour"), ("kph", "kilometer per hour", "kilometers per hour")
_UNITS.update({"mph": _MPH, "miles per hour": _MPH, "miles an hour": _MPH,
               "kph": _KPH, "kilometers per hour": _KPH, "kilometers an hour": _KPH,
               "km per hour": _KPH, "km an hour": _KPH})
_U = r"(?:degrees? )?(?:" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")\b"
_PART_OF = r"half an?|a half|(?:a )?quarter(?: of an?)?"  # "half a cup", "a quarter of a mile"
_CONVERT = [
    _rx(rf"^(?:(?:convert|what(?:'s| is)|how (?:much|tall|far|fast) is) )?(?P<n>-?{_N}|{_PART_OF}) (?P<a>{_U}) (?:to|in|into) (?P<b>{_U})$"),
    _rx(rf"^how many (?P<b>{_U}) (?:is|are|(?:are )?in) (?P<n>-?{_N}|{_PART_OF}|an?|one) (?P<a>{_U})$"),
]


# "how many hours is 200 minutes": lengths of time, which the unit converter doesn't hold
_SECONDS = {"minute": 60, "hour": 3600, "day": 86400, "week": 604800}
_TU = r"(?:minute|hour|day|week)"
_TIME_UNITS = _rx(rf"^how many (?P<b>{_TU})s? (?:is|are|(?:are )?in) (?P<n>{_N}) (?P<a>{_TU})s?$")


def _time_units(m: re.Match[str]) -> str:
    n = float(m.group("n").replace(",", ""))
    a, b = m.group("a").lower(), m.group("b").lower()

    def said(v: float, unit: str) -> str:
        shown = f"{v:,.2f}".rstrip("0").rstrip(".")
        return f"{shown} {unit}{'' if shown == '1' else 's'}"

    value = n * _SECONDS[a] / _SECONDS[b]
    about = "about " if abs(value - round(value, 2)) > 1e-9 else ""
    return f"{said(n, a)} is {about}{said(value, b)}."


# running and height: "a marathon in miles", "6 foot 2 in cm"; "5k" is read as 5 km
_RACE = _rx(r"^(?:what(?:'s| is)|how (?:many (?P<many>miles|kilometers) is|long is)) (?:a )?(?P<half>half )?marathon"
            r"(?: in (?P<unit>miles|kilometers|km))?$")
_HEIGHT = _rx(r"^(?:what(?:'s| is)|how tall is|convert) (?P<ft>[3-8]) ?(?:foot|feet|ft|') ?(?P<in>1[01]|\d)(?: ?inches| ?\")? "
              r"(?:in|into|to) (?:centimeters|cm)$")


_ROAD = _rx(r"^(?:(?:what(?:'s| is)|how long is) a (?P<k>5|10) ?k(?: in miles)?|how many miles (?:is|in) a (?P<k2>5|10) ?k)$")


def _run_or_height(t: str) -> str | None:
    m = _ROAD.match(t)
    if m:
        k = m.group("k") or m.group("k2")
        return f"A {k}K is {int(k) / 1.609344:.1f} miles."
    m = _HEIGHT.match(t)
    if m:
        cm = (int(m.group("ft")) * 12 + int(m.group("in"))) * 2.54
        return f"{m.group('ft')} foot {m.group('in')} is {cm:.0f} centimeters."
    m = _RACE.match(t)
    unit = (m.group("unit") or m.group("many") or "").lower() if m else ""
    if not unit:
        return None
    half = bool(m.group("half"))
    value = ("13.1" if half else "26.2") if unit == "miles" else ("21.1" if half else "42.2")
    return f"A {'half ' if half else ''}marathon is {value} {'miles' if unit == 'miles' else 'kilometers'}."


def _convert(m: re.Match[str]) -> str | None:
    a, b = (_UNITS[re.sub(r"^degrees? ", "", m.group(g).lower())] for g in ("a", "b"))
    n = m.group("n").lower()
    part = 0.5 if "half" in n else 0.25 if "quarter" in n else None
    value = part or (1.0 if n in ("a", "an", "one") else float(n.replace(",", "")))
    codes = [a[0], b[0]]
    if codes == ["kph", "mi"]:  # "100 km per hour in miles" means miles an hour
        codes[1], b = "mph", _MPH
    if {"l", "ml", "gal", "qt", "pt", "cup", "tbsp", "tsp"} & set(codes):  # ounces next to a volume are fluid ounces
        codes = ["floz" if c == "oz" else c for c in codes]
    done = unit_convert.run({"value": value, "from_unit": codes[0], "to_unit": codes[1]}, None)
    if not done["ok"]:
        return None  # pounds into miles: let the model ask what he meant

    def said(v: float, unit: tuple[str, str, str]) -> str:
        shown = f"{v:,.2f}".rstrip("0").rstrip(".")
        return f"{shown} {unit[1] if shown == '1' else unit[2]}"

    asked = f"{n.capitalize()} {a[1]}" if part else said(value, a)
    return f"{asked} is {said(done['value'], b)}."


# "20", "twenty-five", "a couple of": the ears write numbers either way
_NUM = rf"(?:\d+(?:\.\d+)?|(?:{_NUMBER_WORD})\b|a couple(?: of)?|half an?|an?)"
_DUR = rf"(?P<dur>(?:a )?half[\s-]hour|(?:a )?quarter of an hour|three quarters of an hour|{_NUM}(?:\s+and a half)?[\s-]*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)(?:\s+and a half)?" \
       rf"(?:\s*(?:and\s*)?{_NUM}[\s-]*(?:seconds?|secs?|minutes?|mins?)" \
       rf"|(?<=hour)s?\s+(?:and\s+)?(?:\d{{1,2}}\b|(?:{_NUMBER_WORD})\b))?)"  # "an hour thirty"
# "what's seven times five" or "no, I meant 7 times 5": rewritten to the digit sum
def _said_sum(t: str) -> str:
    m = _SAID_SUM.match(t)
    if not m:
        return t
    a, b = (str(NUMBER_WORDS.get(n.lower(), n)) for n in (m.group("a"), m.group("b")))
    return f"what's {a} {m.group('op')} {b}"


def _worded(t: str) -> str:
    """"fifteen percent of 80" in digits, kept only when that makes it a sum: other wordings stay as said."""
    digits = re.sub(rf"\b(?:(?P<hundred>(?:one|a) hundred)|{_NUMBER_WORD})\b(?!\s+(?:thirds?|quarters?|fourths?)\b)",
                    lambda m: "100" if m["hundred"] else str(NUMBER_WORDS[m[0].lower()]), t, flags=re.I)
    return digits if any(rx.match(digits) for rx in (_MATH, _ONE_NUMBER, _TIP, _OFF, _TAX)) else t


_SAID_SUM = _rx(r"^(?:(?:no,? )?(?:i meant|i said|what about|how about) |what(?:'s| is) |calculate )"
               rf"(?P<a>\d+(?:\.\d+)?|(?:{_NUMBER_WORD})) (?P<op>times|plus|minus|divided by|multiplied by) "
               rf"(?P<b>\d+(?:\.\d+)?|(?:{_NUMBER_WORD}))$")
_TIMER_SET = [
    _rx(r"^(?:start (?:a )?)?count ?down (?:from |for |of )?" + _DUR + r"$"),
    # "rest for 90 seconds", "start a 2 minute rest" between sets; "a timer for the chicken for 25 minutes"
    _rx(r"^(?:start|set|give me) (?:a |an )?" + _DUR + r" (?P<label>rest)$"),
    _rx(r"^(?P<label>rest) (?:for )?" + _DUR + r"$"),
    _rx(r"^(?:(?:set|start) )?(?:a )?timer for (?:the |my )(?P<label>[a-z][\w' -]{0,30}?) for " + _DUR + r"$"),
    _rx(r"^(?:set|start) (?:a |an |the )?timer (?:(?:for|to) )?(?:about )?" + _DUR + r"(?: for (?:me|us))?(?: (?:for|called|named) (?:the )?(?P<label>[\w' -]{1,40}))?$"),
    _rx(r"^(?:set |start |give me )?(?:a |an )?" + _DUR + r" (?:(?P<label>[\w'-]{1,20}) )?(?:timer|countdown)$"),
    _rx(r"^(?:i need (?:a )?)?timer (?:for )?(?:about )?" + _DUR + r"$"),
    # "set a five minute timer for pasta"; the name starts with a letter, so "for 6 pm" stays the model's
    _rx(r"^(?:set |start |give me )?(?:a |an )?" + _DUR + r" (?:timer|countdown) (?:for|called|named) (?:the |my )?"
        r"(?!(?:me|us)$)(?P<label>[a-z][\w' -]{0,39})$"),
    _rx(r"^(?:set|start) (?:a |an |the )?(?P<label>[a-z'-]{1,20}) timer (?:for )?" + _DUR + r"$"),
]
_TIMER_LEFT = _rx(r"^(?:how (?:much (?:time|longer)|long) (?:is )?(?:(?:left|remaining)(?: on (?:the |my )(?:(?P<name>[\w'-]{1,20}) )?timers?)?"
                         r"|on (?:the |my )(?:(?P<name2>[\w'-]{1,20}) )?timer)"
                         r"|how (?:long|much (?:time|longer)) (?:is )?(?:left )?on the (?P<name3>[\w'-]{1,20})"
                         r"|how's (?:the|my) timer(?: doing)?|how long (?:have i got|do i have)(?: left)? on (?:the|my) timer|what timers (?:do i have|are (?:running|set|going))"
                         r"|(?:do i have (?:a|any)|how many) timers?(?: do i have)?(?: (?:are )?(?:running|set|going))?"
                         r"|is there a timer(?: (?:running|set|going|on))?|is (?:my|the) timer (?:still )?(?:running|going|on)"
                         r"|did i set a timer|timer status|what(?:'s| is) (?:my|the) timer (?:at|on)|what(?:'s| is) left on (?:my|the) timer|(?:(?:what's|what is) )?(?:the )?time left(?: on (?:the|my) timer)?)$")
_TIMER_PAUSE = _rx(r"^(?P<verb>pause|hold|freeze|resume|unpause|restart|continue) (?:the |my |that )?"
                   r"(?:(?P<name>[\w'-]{1,20}) )?timer$")
# "pause it" right after setting a timer: later it more likely means the music
_TIMER_IT = _rx(r"^(?P<verb>pause|resume|unpause) (?:it|that)$")
_TIMER_CANCEL = _rx(r"^(?:cancel|stop|delete|remove|kill|clear|end|turn off|shut off) (?:the |my |that )?(?:(?P<all>all (?:the |my )?)|(?P<name>[\w'-]{1,20}) )?timer(?P<plural>s)?$")
# "add 5 minutes to the timer", "put two more minutes on the pasta timer"
# "one more minute on the timer" needs no verb
_TIMER_ADD = _rx(rf"^(?:(?:add|put|give (?:me|it)) )?(?:another )?(?P<num>{_NUM})[\s-]*(?:more )?(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
                 r" (?:to|on) (?:the |my |that )?(?:(?P<name>[\w'-]{1,20}) )?timer$")
# "add one more minute", "add 5 minutes to it": no timer named, so only while one is running
_TIMER_MORE = _rx(rf"^(?:add|put|give it) (?=another |.* more |.* (?:to|on) (?:it|that)$)(?:another )?(?P<num>{_NUM})[\s-]*(?:more )?"
                  r"(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)(?: (?:to|on) (?:it|that))?$")
# "take 2 minutes off the timer", "shave thirty seconds off my pasta timer"
_TIMER_TAKE = _rx(rf"^(?:take|knock|shave|cut|remove|subtract) (?P<num>{_NUM})[\s-]*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
                  r" (?:off(?: of)?|from) (?:(?P<it>it|that)|(?:the |my |that )?(?:(?P<name>[\w'-]{1,20}) )?timer)$")
# "change the timer to 10 minutes": that much left from now. Not "set", which starts a new one
_TIMER_CHANGE = _rx(rf"^(?:change|make|reset) (?:the |my |that )(?:(?P<name>[\w'-]{{1,20}}) )?timer (?:to |for )?"
                    rf"(?P<num>{_NUM})[\s-]*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)$")
_TIMER_AGAIN = _rx(r"^(?:(?:set|start) (?:the |that )?same timer(?: again)?|(?:set|start|repeat|redo) (?:that|the last|my last) timer(?: again)?"
                   r"|(?:set |start )?another timer (?:like that|the same length)|same timer again)$")
_TIMER_LENGTH = _rx(r"^how long (?:was|is) (?:that|the last|my last) timer(?: (?:for|set for))?$")
# "call the timer pasta", "rename the egg timer to pasta"
_TIMER_NAME = _rx(r"^(?:(?:call|name) (?:the |my |that )(?:(?P<old>[\w'-]{1,20}) )?timer (?:to )?"
                  r"|(?:rename|change the name of) (?:the |my |that )(?:(?P<old2>[\w'-]{1,20}) )?timer to )"
                  r"(?:the )?(?P<new>[a-z][\w' -]{0,30}?)(?: timer)?$")
_TIMER_RANG = _rx(r"^(?:did (?:my |the |that )(?:(?P<name>[\w'-]{1,20}) )?timer (?:go off|ring|finish|end)"
                  r"|has (?:my |the |that )(?:(?P<name2>[\w'-]{1,20}) )?timer (?:gone off|rung|finished|ended)"
                  r"|is (?:my |the |that )(?:(?P<name3>[\w'-]{1,20}) )?timer (?:done|finished|up))(?: already| yet)?$")
_STOPWATCH_KEY = "instant.stopwatch"  # when it started, as a timestamp
_STOPWATCH = _rx(r"^(?:(?P<start>(?:start|set|begin|restart|reset) (?:a |the |my )?stop ?watch)"
                 r"|(?P<stop>(?:stop|end|cancel) (?:the |my )?stop ?watch)"
                 r"|(?:check (?:the |my )?stop ?watch|how (?:long|much time)(?: is it| has it been)? on (?:the |my )?stop ?watch"
                 r"|what(?:'s| is)(?: the time)? on (?:the |my )?stop ?watch|stop ?watch(?: time)?"
                 r"|how long has (?:the |my )?stop ?watch been (?:running|going)))$")
_REMINDERS = _rx(r"^(?:(?:what|which|how many) reminders (?:do i have|are (?:set|coming up))|what(?:'s| are| is) my reminders"
                 r"|(?:list|read|show)(?: me)? my reminders|do i have (?:any )?reminders|any reminders|what(?:'s| is) left on my reminders|what did i (?:ask|tell) you to remind me (?:about|of))(?: left)?"
                 r"(?: (?:for |on )?(?P<day>today|tomorrow|this week|(?:mon|tues|wednes|thurs|fri|satur|sun)day))?$")
_NEXT_REMINDER = _rx(r"^(?:(?:(?:what|when|what time)(?:'s| is)|how long (?:until|till|til)) my next reminder|next reminder)$")
# "when is my reminder to pay rent", "when is the dentist reminder", "did I set a reminder for trash"
_REMIND_WHEN = _rx(r"^(?:(?:when(?:'s| is)|what time(?:'s| is)) (?:the |my |that )?"
                   r"|(?:did (?:i|you) (?:set|make|add)|do i have) (?:a |the |my |that )?)"
                   r"(?:reminder (?:to |about |for )(?P<what>.{2,100})|(?P<name>[\w' -]{2,40}?) reminder)$"
                   r"|^(?:when|what time) do i (?:need|have) to (?P<task>.{2,100})$")
# "what time is my reminder": answered only when exactly one is set, else the model asks
_ONLY_REMINDER = _rx(r"^(?:what time|when)(?:'s| is) (?:my|the) reminder$")
# "what's my latest reminder": the one set last, not the one due next
_REMIND_NEWEST = _rx(r"^(?:what|when)(?:'s| is) (?:my |the )(?:last|latest|newest) reminder"
                    r"(?: i (?:set|made|added))?$")
# "when is that reminder": the one set in the last ten minutes, else the model's
_REMIND_THAT = _rx(r"^when(?:'s| is) that reminder$")
_MY_NAME = _rx(r"^(?:what(?:'s| is) my name|who am i|do you know (?:my name|who i am))$")
# "what did you remind me about", "what was that reminder"
_REMIND_LAST = _rx(r"^(?:what did you (?:just )?remind me (?:about|of|to do)"
                   r"|what was (?:that|the last|my last) reminder(?: for| about)?)$")
# "cancel my reminder to call Mom", "delete the dentist reminder"
_REMIND_CANCEL = _rx(r"^(?:cancel|delete|remove|clear|never ?mind|forget(?: about)?) (?:the |my |that )?(?:reminder (?:to |about |for )(?P<what>.{2,100})"
                     r"|(?P<name>[\w' -]{2,40}?) reminder)$")
_REMIND_CANCEL_ALL = _rx(r"^(?:cancel|delete|remove|clear) (?:all (?:of )?(?:my |the )?|my )reminders$")
# "cancel my last reminder": the newest one. "that reminder" stays with the model
_REMIND_CANCEL_LAST = _rx(r"^(?:cancel|delete|remove) (?:the |my )?(?:last|latest|newest) reminder"
                          r"(?: i (?:just )?(?:set|made|added))?$")
# "mark the last task done", "delete my last task": the newest open one
_TASK_LAST = _rx(r"^(?:(?P<drop>delete|remove|cancel) (?:the |my )?(?:last|latest|newest) (?:task|to[- ]?do)"
                 r"|(?:mark|check|cross|tick) (?:off )?(?:the |my )?(?:last|latest|newest) (?:task|to[- ]?do)"
                 r"(?: (?:off|(?:as )?(?:done|complete|finished)))?)(?: i (?:just )?(?:set|made|added))?$")
# "rename the last task to call the bank": the newest open one
_TASK_RENAME = _rx(r"^rename (?:the |my )?(?:last|latest|newest) (?:task|to[- ]?do) (?:to|as) (?P<new>.{2,160})$")
# "push wash the truck to tomorrow": only a task whose whole title was said, so a meeting or reminder stays the model's
_TASK_PUSH = _rx(r"^(?:push|move|bump|change|make) (?:the |my )?(?P<what>.{2,100}?)(?P<task> task| to[- ]?do)? (?:back )?(?:to|until|till|due(?: on)?) "
                 r"(?P<day>today|tomorrow|next week|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)$")
# "I'm done with call the bank", "I finished calling the bank", "finish the bank task"
_TASK_FINISH = _rx(r"^(?:(?:i'm|i am) (?:all )?done with|i(?:'ve| have)? (?:just )?finished|finish|complete) (?P<what>.{2,100}?)$")
# "I called the bank": only a task with exactly that title, said in the present
_TASK_DID = _rx(r"^i (?:just )?(?P<verb>[a-z]{3,}?)ed (?P<rest>.{2,100}?)$")
_TASK_DROP = _rx(r"^(?:delete|remove|cancel) (?:the |my )?(?P<what>.{2,100}?) (?:task|to[- ]?do)$")
_TASK_WHEN = _rx(r"^when(?:'s| is) (?:the |my )?(?P<what>.{2,100}?) (?:task|to[- ]?do) due$")
# words that point at a reminder or timer without naming it
_VAGUE = {"the", "my", "that", "this", "a", "an", "all", "all my", "all the", "next", "last", "first", "other",
          "new", "another", "quick", "second"}
_REMIND_IN = (rf"in (?=(?:(?:about|around|roughly) )?(?:{_NUM}|half)\s*"
              r"(?:s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?|weeks?|months?|fortnight)(?![a-z]))")
# "turn in my essay", "look at the budget" hold no time
_REMIND_AT = (r"at (?=\d|noon|midnight|midday|(?:a )?(?:half past|quarter past|quarter to) "
              r"(?:\d|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b)")
_LATER_DAY = r"(?:the )?day after tomorrow(?: at [\w:. ]+"
_PART = r"(?: (?:morning|afternoon|evening|night))?"
# a day or date counts only right after "remind me": at the end it can belong to the task ("2 essays on Friday")
_MONTH_DAY = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december) "
              r"\d{1,2}(?:st|nd|rd|th)?")
_DAY_FIRST = (r"(?:on )?(?:(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|the (?:first|\d{1,2}(?:st|nd|rd|th))(?: of [a-z]+)?"
              r"|" + _MONTH_DAY + r"|" + _HOLIDAY + r")(?: (?:morning|afternoon|evening))?(?: at [\w:. ]+?)?")
_REMIND = [
    _rx(r"^remind me (?P<when>" + _DAY_FIRST + r"|" + _REMIND_IN + r"[\w .]+?|" + _REMIND_AT + r"[\w:. ]+?"
               r"|" + _LATER_DAY + r"?)?|tomorrow" + _PART + r"(?: at [\w:. ]+?)?|tonight(?: at [\w:. ]+?)?"
               r"|this (?:morning|afternoon|evening)(?: at [\w:. ]+?)?) (?:to |that |about )(?P<what>(?!(?:this|that|it)$).{2,160})$"),
    # "... to return the ladder Friday at 5 pm": a day with a clock time is the time, not part of the task
    _rx(r"^remind me (?:to |that |about )(?P<what>.{2,160}?) (?:this )?(?P<when>(?:on )?(?:next )?"
        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day(?: (?:morning|afternoon|evening))? " + _REMIND_AT + r"[\w:. ]+)$"),
    # "... to file the taxes on April 10 at 9 am": so is a date with a clock time
    _rx(r"^remind me (?:to |that |about )(?P<what>.{2,160}?) (?P<when>(?:on )?(?:" + _MONTH_DAY + r"|the (?:first|\d{1,2}(?:st|nd|rd|th))"
        r"(?: of [a-z]+)?|(?:1[0-2]|0?[1-9])/\d{1,2}|" + _HOLIDAY + r") " + _REMIND_AT + r"[\w:. ]+)$"),
    _rx(r"^remind me (?:to |that |about )(?P<what>(?!(?:this|that|it) (?:in|at|tomorrow|tonight|the day|day after)\b).{2,160}?) (?P<when>" + _REMIND_IN + r"[\w .]+|"
               + _REMIND_AT + r"[\w:. ]+|" + _LATER_DAY + r")?|tomorrow" + _PART + r"(?: at [\w:. ]+)?"
               r"|tonight(?: at [\w:. ]+)?)$"),
]
# a repeating reminder needs am, pm, noon or midnight: "every day at 9" is a coin toss, so the model asks
_NTH = r"(?:the )?(?:first|(?:2[0-8]|1\d|[1-9])(?:st|nd|rd|th))"  # past the 28th the model asks
_EVERY = (r"(?P<every>every (?:single )?day|every (?:morning|evening|night)|daily|every weekday|on weekdays|every weekend|on (?:the )?weekends"
          r"|every (?:mon|tues|wednes|thurs|fri|satur|sun)day"
          r"|every (?:other|two) (?:days?|weeks?|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
          rf"|(?:on )?{_NTH} of (?:every|each) month|(?:every|each) month on {_NTH}|monthly on {_NTH})")
_AT_CLOCK = r"at (?P<time>(?:1[0-2]|[1-9])(?::[0-5]\d)? ?[ap]\.?m\.?|noon|midnight)"
_REPEAT = [
    _rx(rf"^remind me {_EVERY} {_AT_CLOCK} (?:to |that |about )(?P<what>.{{2,160}})$"),
    _rx(rf"^remind me (?:to |that |about )(?P<what>.{{2,160}}?) {_EVERY} {_AT_CLOCK}$"),
    _rx(rf"^remind me (?:to |that |about )(?P<what>.{{2,160}}?) {_AT_CLOCK} {_EVERY}$"),
    _rx(rf"^remind me {_EVERY} (?:to |that |about )(?P<what>.{{2,160}}?) {_AT_CLOCK}$"),
]
# "take out the bins every Monday" at 8: a repeat with no am or pm, so the model asks
_EVERY_LEFT = re.compile(r"(?:\b(?:every|each)(?: \w+){0,2}|" + _EVERY + ")$", re.I)
# "call the dentist next week" at 10 am: a day this can't read, said just before the time. Only the clock would be
# kept, and it would ring today
_DAY_LEFT = re.compile(r"\b(?:(?:this|next|the following|this coming) (?:week|weekend|month|year|spring|summer|fall|autumn|winter)"
                       r"|(?:week|month)s? from \w+|on (?:mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)"
                       r"|on (?:my|our|his|her|their|the|\w+'s) (?:\w+ )?(?:birthday|anniversary)"
                       r"|(?:for|by|before|until|till|from|after)"
                       r"|(?:for|by|before|until|till|from|after|on) (?:(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|the \d{1,2}(?:st|nd|rd|th))"
                       r"|" + _MONTH_DAY + r"(?:,? \d{4})?|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{4}-\d\d-\d\d)$", re.I)


def _reminder_in(t: str) -> re.Match[str] | None:
    """A one-time reminder this can set for the day it was asked for."""
    for rx in _REMIND:
        m = rx.match(t)
        if m and not _EVERY_LEFT.search(m["what"]) and (m.start("what") > m.start("when") or not _DAY_LEFT.search(m["what"])):
            return m
    return None


# a clock alarm (a reminder named "Alarm"), never the house security alarm. Like repeats, it needs am, pm or noon
_CLOCK = r"(?:(?:1[0-2]|[1-9])(?::[0-5]\d)? ?[ap]\.?m\.?|noon|midnight)"
_ALARM_SET = _rx(r"^(?:set (?:an |the |my )?alarm (?:for |at |(?=in ))|wake me (?:up )?(?:at )?)(?P<when>in (?:\d{1,2}|an) (?:minutes?|hours?)|(?:tomorrow (?:at )?)?" + _CLOCK +
                 r"(?: tomorrow| tonight)?)$")
# "wake me at 7 every weekday", "set a daily alarm for 9 pm". A bare hour means morning only after "wake me"
_ALARM_REPEAT = _rx(r"^(?:(?:set (?:an |the |my |a )?(?:(?P<kind>daily|weekday) )?alarm (?:for |at )(?P<at>" + _CLOCK + r"))"
                    r"|(?:wake me (?:up )?(?:at )?(?P<wake>" + _CLOCK + r"|(?:1[0-2]|[1-9])(?::[0-5]\d)?)))"
                    r"(?: (?P<every>every (?:single )?(?:day|morning|night|weekday)|daily|(?:on )?weekdays"
                    r"|every (?:mon|tues|wednes|thurs|fri|satur|sun)day))?$")
# "wake me at 7 tomorrow" is the morning; "wake me at 7 am saturday" is that one day, not every week
_ALARM_WAKE = _rx(r"^wake me (?:up )?(?:at )?(?P<hour>(?:[4-9]|1[01])(?::[0-5]\d)?)(?P<tomorrow> tomorrow(?: morning)?)?$")
_ALARM_ON = _rx(r"^(?:set (?:an |the |my )?alarm (?:for |at )|wake me (?:up )?(?:at )?)(?P<at>" + _CLOCK +
                r") (?:on |this )?(?P<day>(?:mon|tues|wednes|thurs|fri|satur|sun)day)$")
_ALARMS = _rx(r"^(?:what alarms (?:do i have|are set)|(?:when|what time)(?:'s| is) my alarm(?: set(?: for)?)?"
              r"|do i have (?:an|any) alarms?(?: set)?|is my alarm (?:on|set)|did i set (?:an|my) alarm"
              r"|is there an alarm set|any alarms(?: set)?|how many alarms (?:are set|do i have(?: set)?))$")
# "cancel my alarm", "turn off the 6 am alarm"
_ALARM_CANCEL = _rx(r"^(?:cancel|delete|remove|clear|turn off|shut off|kill) (?:(?P<all>all (?:of )?(?:(?:my|the) )?alarms|(?:my|the) alarms)"
                    r"|(?:my |the )?(?:(?P<at>" + _CLOCK + r") )?alarm)$")
# "skip tomorrow's alarm", "don't wake me tomorrow": this once; a repeating alarm keeps its schedule
_ALARM_SKIP = _rx(r"^(?:(?:skip|turn off|cancel) (?:(?P<next>(?:my |the )?next alarm)"
                  r"|(?:my |the )?(?P<day>tomorrow)(?:'s)? alarm(?P<many>s)?"
                  r"|(?:my |the )?alarm(?P<many2>s)? (?:for )?tomorrow)"
                  r"|(?P<wake>don'?t wake me(?: up)? tomorrow(?: morning)?))$")
_ALARM_LEFT = _rx(r"^(?:how (?:long|much (?:time|longer))(?: do i have)? (?:until|till|til|before) my (?:next )?alarm(?: goes off)?"
                 r"|what(?:'s| is) my next alarm|(?:when|what time)(?:(?:'s| is) my next alarm| (?:does|will) my (?:next )?alarm go off))$")
_TIMER_END = _rx(r"^(?:(?:(?:when|what time) (?:does|will)|how long (?:until|till|til)) (?:the |my |that )?(?:next )?"
                 r"(?:(?P<name>[\w'-]{1,20}) )?timer (?:go(?:es)? off|finish(?:es)?|ends?|(?:be|is) (?:done|up))"
                 r"|(?:when|what time) (?:is|'s) (?:the |my )next timer(?: (?:going off|done|up|due))?)$")
# "... until I say done": the reminder repeats; "done" stops it once it has rung
# "how long until I call Nia", "how much time until my Nia reminder"
_REMIND_LEFT = _rx(r"^how (?:long|much time) (?:is it |do i have )?(?:until|till|til|before) "
                   r"(?:(?:i (?:(?:need|have|got) to |should |gotta )?|(?:my |the )reminder to )(?P<task>.{3,100})|(?:my |the )(?P<name>[\w' -]{2,40}?) reminder)$")
_UNTIL = _rx(r",? until i(?: say|'ve said| tell you)(?: that)?(?: i'?m| it'?s)? done$")
_SAID_DONE = _rx(r"^(?:(?:okay |ok )?(?:i'?m |all )?done|i did it|done with that|stop reminding me)$")
# right after one goes off: "snooze", "snooze that for 20 minutes", "remind me again in an hour"
_SNOOZE = _rx(r"^(?:snooze(?: (?:it|that|the alarm|my alarm|the reminder))?(?: for)?|remind me again in)"
              r"(?: (?P<num>\d{1,3}|an?) (?P<unit>minutes?|hours?))?$")
# house alerts, never a clock alarm: "snooze garage alerts for an hour", "turn all alerts back on"
_ALERTS_QUIET = _rx(r"^(?:snooze|quiet|mute|silence) (?:the |my )?(?P<area>[a-z ]{3,30}?) alerts"
                    r"(?: for (?P<num>\d{1,3}|an?) (?P<unit>minutes?|hours?))?$")
_ALERTS_BACK = _rx(r"^(?:turn (?:the |my )?(?P<area>[a-z ]{3,30}?) alerts back on|unsnooze (?:the |my )?(?P<area2>[a-z ]{3,30}?) alerts)$")
_ALERTS_LIST = _rx(r"^(?:what(?:'s| is) snoozed|(?:what|which) alerts (?:are|did i) snoozed?)$")
# about the reminder just set: "push that back an hour", "move it up 10 minutes"
_REMIND_THAT_CHANGE = _rx(r"^(?P<verb>push back|push up|push|delay|move up) (?:it|that)(?: (?P<way>back|up))? (?:by )?"
                          rf"(?P<by>{_NUM}[\s-]*(?:minutes?|mins?|hours?|hrs?|days?))(?: (?P<end>earlier|sooner|later))?$")
# "move my dentist reminder to 5 pm", "push the reminder to call Mom to Friday at 9 am". The new time needs am, pm,
# noon, "tomorrow" or "in …": "move it to 5" is a coin toss, so the model asks
_MOVE_DAY = r"(?:tomorrow|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_REMIND_MOVE = _rx(r"^(?:move|push|change|reschedule) (?:the |my |that )?"
                   r"(?:reminder (?:to |about |for )(?P<what>.{2,100}?)|(?P<name>[\w' -]{2,40}?) reminder|(?P<alarm>alarm))"
                   r" (?:back |up )?(?:to|until|till) (?P<when>(?:" + _MOVE_DAY + r" (?:at )?)?" + _CLOCK +
                   r"|" + _CLOCK + r" " + _MOVE_DAY + r"|tomorrow|" + _REMIND_IN + r"[\w .]+)$")
# "change my alarm to 6:30": a bare hour, read as the half of the day nearest the alarm it moves
_ALARM_MOVE_BARE = _rx(r"^(?:move|push|change|reschedule) (?:the |my |that )?alarm (?:back |up )?to "
                       r"(?P<h>1[0-2]|[1-9])(?::(?P<m>[0-5]\d))?$")
# "how much is left": only about a timer, and only while one is running
_LEFT_BARE = _rx(r"^how much (?:time )?is left$")
# "move my last reminder to tomorrow": the newest one
_REMIND_MOVE_LAST = _rx(r"^(?:move|push|change|reschedule) (?:(?:(?:the |my )?(?:last|latest|newest))|that|this) reminder"
                        r" (?:back |up )?(?:to|until|till) (?P<when>(?:" + _MOVE_DAY + r" (?:at )?)?" + _CLOCK +
                        r"|" + _CLOCK + r" " + _MOVE_DAY + r"|tomorrow|" + _REMIND_IN + r"[\w .]+)$")
# "push my last reminder back an hour", "move the Nia reminder up 30 minutes", "make my last reminder 15 minutes
# earlier". A direction must be said: a bare "move"/"make" with no back, up, earlier or later goes to the model
_REMIND_SHIFT = _rx(r"^(?P<verb>push back|push up|push|delay|postpone|move up|move|make) (?:the |my )?"
                    r"(?:(?P<last>last|latest|newest) reminder|reminder (?:to |about |for )(?P<what>.{2,100}?)|"
                    r"(?P<name>[\w' -]{2,40}?) reminder) (?:(?P<way>back|up) )?(?:by )?"
                    rf"(?P<by>{_NUM}[\s-]*(?:minutes?|mins?|hours?|hrs?|days?))(?: (?P<end>earlier|sooner|later|back))?$")
_TASK = [
    _rx(r"^(?:add|put) (?P<what>.{2,140}?) (?:to|on) (?:my |the )?(?:task list|tasks|to[- ]?do(?: list)?|todo list|task board|list)$"),
    # "task manager is frozen" adds nothing: it takes "add/new/make a" or a colon
    _rx(r"^(?:(?:add (?:a )?|new |make a )(?:task|to[- ]?do)[:,]? (?:to )?|(?:task|to[- ]?do)\s*[:,] ?)(?P<what>.{2,140})$"),
]
_PLATE = _rx(r"^what(?:'s| is) on my plate(?: this week)?$")
_DONE = _rx(r"^(?:what (?:did i (?:get done|finish|complete)|have i (?:done|finished|completed|gotten done))"
            r"|how many (?:tasks|things) (?:are done|(?:did|have) i (?:finish(?:ed)?|complete(?:d)?|get done|gotten done)))"
            r" (?P<when>today|yesterday|this week)$")
# "what did I add to my task list today", "what tasks did I add this week"
_TASKS_ADDED = _rx(r"^(?:what did i add to (?:(?:my |the )?(?:task list|tasks|to[- ]?do(?: list)?)|my list)"
                   r"|what (?:tasks|to[- ]?dos) did i add) (?P<when>today|yesterday|this week)$")
# "when is the call the bank task due", "when's my task to mow due"
_TASK_DUE = _rx(r"^when(?:'s| is) (?:the |my )?(?:task (?:to )?(?P<after>.{2,100}?)|(?P<before>[\w' -]{2,60}?) task) due$")
# "how old is my oldest task", "how long has call the landlord been on my list"
_TASK_AGE = _rx(r"^(?:how old is (?:the |my )?oldest (?:task|to[- ]?do)(?: on (?:the|my)(?: task| to[- ]?do)? list)?"
                r"|how long has (?:the |my )?(?P<words>.{2,100}?)(?: task)? been on (?:the|my)(?: task| to[- ]?do)? list)$")
_BOTH_LISTS = _rx(r"^(?:what(?:'s| is) on|read me|read) (?:my |the )?(?:(?:shopping|grocery) list and (?:my |the )?"
                  r"(?:task|to[- ]?do) list|(?:task|to[- ]?do) list and (?:my |the )?(?:shopping|grocery) list)$")
_COST = _rx(r"^(?:what (?:are you|have you been) costing me|what (?:do|did|have) you cost(?: me)?"
            r"|how much(?: money)? (?:do|did|have|are) you (?:cost(?:ing)?|spent)(?: me)?|how much (?:have|did) i (?:spent|spend) on you)(?: so far)?(?: (?:this month|(?P<today>today)|(?P<week>this week)))?(?: so far)?$")
_UNDO_LIST = _rx(r"^what can (?:i|you) undo$")
_PUSH_TODAY = _rx(r"^(?:move|push) (?:everything(?: from today)?|(?:all (?:of )?)?(?:today's|my) reminders(?: (?:from|for) today)?"
                  r"|all (?:of )?today's reminders) (?:to|until) tomorrow$")
def _iso(text: object) -> date | None:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


_PROMISED = _rx(r"^(?:what did i promise|what have i promised)(?: (?:people|anyone|everyone))?$")
_PROMISE_COUNT = _rx(r"^how many (?:open )?promises (?:(?:do i have)(?: open)?|are (?:still )?open)$")
_PAST_DUE = _rx(r"^(?:what(?:'s| is) (?:overdue|past due)|(?:is )?anything (?:overdue|past due))$")
_DUE = _rx(r"^(?:(?:what(?:'s| is)|(?:is (?:there )?|do i have )?anything|what (?:tasks|to[- ]?dos) are) due (?:on )?"
           r"|what(?:'s| is) on my (?:task |to[- ]?do )?list for |what(?:'s| is) left (?:to do )?(?=today))"
           r"(?P<when>today|tomorrow|this week|(?:mon|tues|wednes|thurs|fri|satur|sun)day)$")
_NEXT_TASK = _rx(r"^(?:what(?:'s| is) my (?:next|top) (?:task|to[- ]?do)|what should i do next)$")
# "what was the last task I added", "what's my oldest task", "what did I finish last"
_TASK_ADDED = _rx(r"^what(?:'s| is| was) (?:the |my )?(?:(?P<old>oldest)|last|latest|newest) (?:task|to[- ]?do)(?: i (?:added|set|made))?$")
_TASK_FINISHED = _rx(r"^what (?:did i (?:last (?:finish|check off)|(?:finish|check off) last)"
                     r"|(?:was|is) the last (?:task|thing) i (?:finished|checked off))$")
_TASKS = _rx(r"^(?:count (?:my |the )(?:open )?(?:tasks|to[- ]?dos)|(?:what|which) (?:tasks|to[- ]?dos) do i have|how many (?:open )?(?:tasks|to[- ]?dos) (?:do i have(?: open| left)?|are (?:still )?(?:open|left))"
             r"|what(?:'s| is) (?:(?:still |left )?)on my (?:task list|to[- ]?do(?: list)?|todo list|task board|list)"
             r"|what do i (?:still )?have (?:left )?on my (?:task list|to[- ]?do(?: list)?|todo list|task board)"
             r"|what(?:'s| are| is) my (?:tasks|to[- ]?dos|todos|(?:task |to[- ]?do |todo )list)|(?:list|read|show)(?: me)? my (?:tasks|to[- ]?dos|todos|"
             r"(?:task |to[- ]?do |todo )?list))$")
# "cross milk off my list" needs the list named: "check the stove is off" is a question
_TASK_DONE = _rx(r"^(?:(?:check|cross|tick) off (?P<what>.{2,100}?)"
                 r"|(?:check|cross|tick|mark|take) (?P<what3>.{2,100}?) off(?= (?:of )?(?:my|the) (?:task |to[- ]?do |todo )?(?:list|tasks)$)"
                 r"|mark (?P<what2>.{2,100}?) (?:as )?(?:done|complete|completed|finished))"
                 r"(?: (?:(?:on|from|off) my|(?:of )?(?:my|the)) (?:task |to[- ]?do |todo )?(?:list|tasks))?$")
_PLUG = _rx(r"^(?:turn|switch|shut) (?:(?P<on>on|off) (?:the )?(?P<name>[a-z ]{2,30})"
            r"|(?:the )?(?P<name2>[a-z ]{2,30}?) (?P<on2>on|off))$")
# "shut off the kitchen lights", "put the bedroom lights on"; a room never starts with one of these words, so
# "put the bedroom lights on" is not a room called "put the bedroom"
_SWITCH_VERB = r"(?:turn|switch|flip|shut|put)"
_NOT_A_ROOM = r"(?!(?:turn|switch|flip|shut|put|set|dim|leave|keep|get|kill|make|brighten)\b)"
_LIGHTS = [
    _rx(rf"^{_SWITCH_VERB} (?P<on>on|off) (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{{2,30}}?) )?lights?"
               r"(?: in (?:the )?(?P<room2>[a-z ]{2,30}))?$"),
    _rx(rf"^{_SWITCH_VERB} (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{{2,30}}?) )?lights? (?P<on>on|off)"
               r"(?: in (?:the )?(?P<room2>[a-z ]{2,30}))?$"),
    _rx(rf"^(?:{_NOT_A_ROOM}(?P<room1>[a-z ]{{2,30}}?) )?lights? (?P<on>on|off)(?: in (?:the )?(?P<room2>[a-z ]{{2,30}}))?$"),
    _rx(r"^(?:dim|set|turn) (?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{2,30}?) )?lights?(?: in (?:the )?"
               r"(?P<room2>[a-z ]{2,30}?))? (?:to |down to |up to )?(?P<pct>\d{1,3}) ?(?:%|percent)$"),
]
# "are the lights on", "kitchen lights on?" and "lights off in ten minutes" are not commands to switch now
_ASKING = _rx(r"^(?:are|is|am|was|were|did|do|does|have|has|any|which|what|how|why|when|who)\b")
_COMMAND = _rx(r"^(?:turn|switch|flip|dim|set|shut|put)\b")
_LATER = _rx(r"\b(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|a bit|a while|a moment)\b")
_THERMO = _rx(r"^(?:set|turn|put) (?:the )?(?:heat|heating|thermostat|temperature|temp|ac|air)(?: up| down)?"
                     r" (?:to )?(?P<deg>\d{2})(?: degrees)?$")
# read-only: "is the front door open", "are the doors closed", "any doors open"
_DOORS = _rx(r"^(?:(?:is|are) (?:the |any |all (?:of )?(?:the )?)?(?:(?P<name>[a-z ]{2,30}?) )?doors? (?:still )?(?:open|closed|shut)"
             r"|(?:any|which) doors? (?:are )?open|(?P<broad>is anything (?:still )?open|is everything (?:closed|shut)))$")
# read-only: "is the front door locked", "are the doors locked", "is the garage closed", "what's the thermostat set to"
_LOCKED = _rx(r"^(?:is|are) (?:the |all (?:of )?(?:the )?)?(?:(?P<name>[a-z ]{2,30}?) )?doors? (?:still )?(?P<ask>locked|unlocked)$")
_GARAGE = _rx(r"^is (?:the )?garage(?: door)? (?:still )?(?P<ask>open|closed|shut)$")
_THERMO_READ = _rx(r"^what(?:'s| is) (?:the )?thermostat (?:set (?:to|at)|at)$")
# read-only: "what's the temperature in the office", "how warm is it inside". Outside and bare asks are weather.
_ROOM_TEMP = _rx(r"^(?:what(?:'s| is) the (?:temperature|temp)|what temperature is it|how (?:warm|hot|cold) is(?: it)?)"
                 r"(?: (?P<inside>inside|indoors)| (?:(?:in|inside) )?the (?P<room>[a-z ]{2,30}?))(?: right now)?$")
# read-only: "which lights are on", "did I leave any lights on", "is the office light off"
_WHICH_LIGHTS = _rx(r"^(?:(?:which|what) lights are (?:still )?on|are (?:any |there any )?(?:of )?(?:the )?lights (?:still )?on"
                    r"|did i leave (?:any |a )?(?:of the )?lights? on)$")
# read-only: which signal says he's home or away
_WHY_HOME = _rx(r"^(?:why (?:do you (?:think|say)|does it (?:say|think))|what makes you (?:think|say)) (?:that )?"
                r"(?:i'm|i am) (?:not )?(?:at )?(?:home|away|out)$")
# read-only: when Basil saw him come or go
_WHEN_HOME = _rx(r"^(?:what time|when) did i (?:(?P<got>get|come|arrive)(?: back)?(?: home| to the house)?|leave(?: home| the house)?)"
                 r"(?P<today> today| this (?:morning|afternoon|evening))?$")
_IS_LIGHT = _rx(r"^(?:is|are) (?:the )?(?P<room>[a-z ]{2,30}?) lights? (?:still )?(?P<ask>on|off)$")
# read-only: "when was there last motion in the kitchen", "when did the front door last open"
_LAST_MOTION = _rx(r"^when (?:was (?:there )?(?:the )?last (?:motion|movement)|was (?:there )?(?:motion|movement) last"
                   r"|did (?:something|anything) last move) in (?:the )?(?P<room>[a-z ]{2,30}?)$")
_LAST_DOOR = _rx(r"^when (?:did (?:the )?(?P<name>[a-z ]{2,30}?) door (?:last (?:open|close)|(?:open|close) last)"
                 r"|was (?:the )?(?P<name2>[a-z ]{2,30}?) door last (?:opened|closed|open))$")
_EVERYWHERE = {"", "all", "all the", "every", "house", "whole house", "the house", "everywhere"}
# "in there" and "in here" are not room names (D27-7: "turn the light on in there" said "I don't know a room called there.")
_SAID_THERE = {"there", "in there", "over there", "that room", "the same room", "same room"}
_SAID_HERE = {"here", "in here", "this room", "right here"}


# "are you working offline": which model is set to answer, said in code so it works with the internet down
_BRAIN = _rx(r"^(?:(?:which|what) brain are you (?:using|on|running(?: on)?)|are you (?:using|on|running on) "
             r"(?:claude|the local brain|the local model)|are you (?:working )?offline)(?: right now)?$")


class Instant:
    def __init__(self, clock: Any, db: Any = None, reminders: Any = None, board: Any = None, home: Any = None,
                 undo: Any = None, mode_fn: Any = None) -> None:
        """``mode_fn`` returns the house mode: "off" (no house yet), "simulator" or "live"."""
        self.clock, self.db, self.reminders, self.board, self.home, self.undo = clock, db, reminders, board, home, undo
        self.mode_fn = mode_fn
        self.user_name = "friend"  # the app sets the display name
        self.memory: Any = None  # set by the app; the house action log
        self.loops: Any = None  # set by the app; open loops
        self.snoozes: Any = None  # set by the app; quieted house alerts
        self.presence: Any = None  # set by the app; phone home/away, for "why do you think I'm home?"
        self.still_rooms: Any = None  # set by the app; () -> rooms whose motion sensor fires with nobody there
        self.last_ms = 0.0
        self._asked: tuple[str, Any] | None = None  # the last question answered here, for "and tomorrow?"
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
        if person and is_thanks(text):
            self.last_ms = (time.perf_counter() - t0) * 1000
            self._hit("thanks")
            measure.note_instant("thanks")
            return "Anytime."
        if person and is_bare_wake(text):  # just his name: no model, online or off
            self.last_ms = (time.perf_counter() - t0) * 1000
            self._hit("wake")
            measure.note_instant("wake")
            return "Yes?"
        t = _norm(text)
        if not t or len(t) > 200:
            return None
        asked, self._asked = self._asked, None  # anything else in between ends the follow-up
        if not (person and asked and (self.clock.now() - asked[1]).total_seconds() <= FOLLOW_DAY_S):
            asked = None
        city = _AND_IN.match(t) if asked else None
        if city and _TIME_IN.match(asked[0]):  # "and in London?" after a time somewhere else
            t = f"what time is it in {city.group('place')}"
        follow = _AND_DAY.match(t) if asked else None
        day = follow.group("day") if follow else None
        if day and day.lower() == "the day after":  # "the day after tomorrow", "... after yesterday"
            day = _day_after(asked[0], self.clock.now())
        if day:
            t, n = re.subn(rf"\b{_DAY_WORD}\b(?!'s)", day, asked[0], count=1, flags=re.I)
            t = t if n else f"{t} {day}"
        try:
            said = await self._route(t, person, asked=str(text).rstrip().endswith("?"))
        except HouseOffline as exc:  # Home Assistant away: say so; a house note's first sentence is the plain part
            measure.note("house", "failure")
            said = (str(exc).split(". There are no ")[0].rstrip(".") + ".", "error")
        except ValueError as exc:  # a time we couldn't read: say so instead of guessing
            measure.note("reminders", "failure")
            said = (f"I couldn't pin down when that is ({exc}). Try \"in 20 minutes\" or \"at 6 PM\".", "error")
        if said is None:
            return None
        reply, name = said
        if name != "error" and _ASKING.match(t):  # questions only: "and Friday?" never repeats an action
            self._asked = (t, self.clock.now())
        self.last_ms = (time.perf_counter() - t0) * 1000
        self._hit(name)
        measure.note_instant(name)
        return reply

    async def _route(self, t: str, person: bool, asked: bool = False) -> tuple[str, str] | None:
        now = self.clock.now()
        t = _worded(_said_sum(t))
        if person and self.db is not None:
            m = _PARKED.match(t)
            if m:
                where = m.group("where").strip()
                old = self.db.get_setting(PARKED_KEY)
                self.db.set_setting(PARKED_KEY, json.dumps([where, now.isoformat()]))
                if self.undo is not None:
                    await self.undo.record_setting(PARKED_KEY, old, "parking spot")
                return f"Got it: you parked {where}.", "parked"
            if _FORGET_PARKED.match(t) and (old := self.db.get_setting(PARKED_KEY, "")):
                self.db.set_setting(PARKED_KEY, "")
                if self.undo is not None:
                    await self.undo.record_setting(PARKED_KEY, old, "forgetting your parking spot")
                return "Forgot where you parked.", "parked"
            if _WHERE_PARKED.match(t) and (saved := self.db.get_setting(PARKED_KEY, "")):
                where, at = json.loads(saved)
                when = datetime.fromisoformat(at)
                day = "today" if when.date() == now.date() else f"on {when:%A, %B} {when.day}"
                return f"You said you parked {where}, {day} at {_hm(when)}.", "parked_where"
        if person and self.db is not None and _BRAIN.match(t):
            chat, back = ("the model on this PC" if setting(self.db, key, now) == "local" else "Claude"
                          for key in (KEYS["chat"], KEYS["background"]))
            return (f"What you ask me goes to {chat} and background jobs go to {back}. "
                    "Quick ones like this I answer in code on this PC.", "brain")
        if person and _THERE.match(t):  # a sound check: no model, online or off
            return "I'm here.", "there"
        if _TIME_AND_DATE.match(t):
            return f"It's {_hm(now)}, {now.strftime('%A, %B')} {now.day}.", "time"
        if _TIME.match(t):
            return f"It's {_hm(now)}.", "time"
        if _DATE_NUMBERS.match(t):
            return f"{now.month}/{now.day}/{now.year}.", "date"
        if _MEMORY_FREE.match(t) and (mem := system_status(0).get("memory")):
            free = mem["total_gb"] - mem["used_gb"]
            return f"{free:.1f} of {mem['total_gb']:.0f} GB of memory is free on this PC.", "system"
        if _BATTERY.match(t) and (power := system_status(0).get("battery")):
            plugged = "plugged in" if power["plugged_in"] else "not plugged in"
            return f"This PC's battery is at {power['percent']}%, {plugged}.", "system"
        said = datequestions.clock_answer(t, now, getattr(self.clock, "tz", None))
        if said:
            return said, "time"
        m = _TIME_IN.match(t)
        if m:
            place = m.group("place").lower()
            there = now.astimezone(ZoneInfo(_ZONES[place]))
            ahead = (there.date() - now.date()).days
            day = " tomorrow" if ahead > 0 else " yesterday" if ahead < 0 else ""
            name = "LA" if place == "la" else "Washington DC" if place == "washington dc" else place.title()
            return f"It's {_hm(there)}{day} in {name}.", "time"
        m = _TIME_DIFF.match(t)
        if m:
            place = (m.group("place") or m.group("place2")).lower()
            gap = (now.astimezone(ZoneInfo(_ZONES[place])).utcoffset() - now.utcoffset()).total_seconds()
            name = "LA" if place == "la" else "Washington DC" if place == "washington dc" else place.title()
            if not gap:
                return f"{name} is on the same time as here.", "time"
            return f"{name} is {_span(abs(gap))} {'ahead' if gap > 0 else 'behind'}.", "time"
        m = next((found for rx in _PLUS_TIME if (found := rx.match(t))), None)
        if m:
            return _plus_time(m), "math"
        m = _PICK_ONE.match(t)
        if m:
            picked = random.choice((m.group("a"), m.group("b")))
            return f"{picked[0].upper()}{picked[1:]}.", "chance"
        if person and _MY_NAME.match(t):
            return f"You're {self.user_name}.", "name"
        m = _MY_BIRTHDAY.match(t)
        if m and self.db is not None:
            row = self.db.one("SELECT birthday FROM people WHERE name=? COLLATE NOCASE", (self.user_name,))
            day = next_birthday((row or {}).get("birthday") or "", now.date())
            if day:  # none saved: the model, which may remember it
                away = (day - now.date()).days
                when = f"{day.strftime('%A, %B')} {day.day}"
                if not away:
                    return "Your birthday is today.", "birthday"
                if m.group("when"):
                    return f"Your birthday is {when}.", "birthday"
                word = "sleep" if (m.group("unit") or "").lower() == "sleeps" else "day"
                return f"{away} {word}{'s' if away != 1 else ''} until your birthday, {when}.", "birthday"
        m = _BIRTHDAY_SAID.match(t) if person and self.db is not None else None
        if m and (said := await self._save_birthday(m.group("who"), m.group("day"))):
            return said, "birthday"
        m = _THEIR_BIRTHDAY.match(t) if person and self.db is not None else None
        if m:
            said = self._their_birthday(m.group("who"), now.date())
            if said:  # none saved: the model, which may remember it
                return said, "birthday"
        m = _SPELL.match(t) or _SPELL_BARE.match(t)
        if m:
            word = m.group("word")
            return f"{word.capitalize()}: {', '.join(word.upper())}.", "spell"
        if _COIN.match(t):
            return f"{random.choice(('Heads', 'Tails'))}.", "chance"
        m = _DICE.match(t)
        if m:
            if m.group("two"):
                a, b = random.randint(1, 6), random.randint(1, 6)
                return f"{a} and {b}, {a + b}.", "chance"
            return f"{random.randint(1, int(m.group('sides') or 6))}.", "chance"
        if _ANY_NUMBER.match(t):
            return f"{random.randint(1, 100)}, from 1 to 100.", "chance"
        m = _PICK.match(t)
        if m:
            low, high = sorted((int(m.group("a")), int(m.group("b"))))
            return f"{random.randint(low, high)}.", "chance"
        if _LETTER.match(t):
            return f"{random.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ')}.", "chance"
        if _RPS.match(t):
            return f"{random.choice(('Rock', 'Paper', 'Scissors'))}.", "chance"
        if _DATE.match(t):
            return f"{now.strftime('%A, %B')} {now.day}.", "date"
        m = _MONTH_YEAR.match(t)
        if m:
            return f"It's {now.strftime('%B' if m.group('part').lower() == 'month' else '%Y')}.", "date"
        m = _DATE_ON.match(t)
        if m:
            day = parse_when(_holiday(m.group("when")), now)
            return f"{day.strftime('%A')} is {day.strftime('%B')} {day.day}.", "date"
        m = _DAYS_BETWEEN.match(t)
        said = _days_between(m, now.date()) if m else None
        if said:
            return said, "date"
        if _DATE_YESTERDAY.match(t):
            day = now - timedelta(days=1)
            return f"Yesterday was {day.strftime('%A, %B')} {day.day}.", "date"
        if _WEEK_LEFT.match(t):
            n = 6 - now.weekday()
            return (f"{n} day{'s' if n != 1 else ''} left this week after today." if n else
                    "Today is the last day of the week."), "date"
        if _YEAR_LEFT.match(t):
            n = (now.date().replace(month=12, day=31) - now.date()).days
            return f"{n} day{'s' if n != 1 else ''} left in {now.year} after today.", "date"
        m = _LEAP.match(t)
        if m:
            year = int(m.group("year") or now.year + bool(m.group("next")))
            if isleap(year):
                return f"Yes, {year} is a leap year.", "date"
            after = next(y for y in range(year + 1, year + 9) if isleap(y))
            return f"No, {year} isn't. The next leap year is {after}.", "date"
        if _DATE_TOMORROW.match(t):
            day = now + timedelta(days=1)
            return f"Tomorrow is {day.strftime('%A, %B')} {day.day}.", "date"
        m = _IS_DAY.match(t)
        if m:
            ahead = m.group("day").lower() == "tomorrow"
            actual = (now + timedelta(days=ahead)).strftime("%A")
            yes = "Yes" if actual.lower() == m.group("name").lower() else "No"
            return f"{yes}, {'tomorrow' if ahead else 'today'} is {actual}.", "date"
        if _DATE_AFTER.match(t):
            day = now + timedelta(days=2)
            return f"The day after tomorrow is {day.strftime('%A, %B')} {day.day}.", "date"
        m = _TIME_LATER.match(t)
        secs = parse_duration(m.group("a") or m.group("b") or m.group("c")) if m else None
        if secs and secs <= 7 * 86400:
            # through the timestamp, so a clock change in between is counted
            later = type(now).fromtimestamp(now.timestamp() + secs, now.tzinfo)
            return f"It'll be {_hm(later)}{_said_day(later, now.date())}.", "time"
        m = _TIME_AGO.match(t)
        secs = parse_duration(m.group("span")) if m else None
        if secs and secs <= 7 * 86400:
            earlier = type(now).fromtimestamp(now.timestamp() - secs, now.tzinfo)
            days = (now.date() - earlier.date()).days
            day = "" if not days else " yesterday" if days == 1 else f" on {earlier:%A}"
            return f"It was {_hm(earlier)}{day}.", "time"
        m = _DATE_AGO.match(t)
        secs = parse_duration(m.group("span")) if m else None
        if secs and not secs % 86400 and secs <= 3660 * 86400:
            day = now - timedelta(seconds=secs)
            year = f", {day.year}" if day.year != now.year else ""
            return f"That was {day.strftime('%A, %B')} {day.day}{year}.", "date"
        m = _SPAN_FROM_DAY.match(t)
        secs = parse_duration(m.group("span")) if m else None
        if secs and not secs % 86400 and secs <= 3660 * 86400:
            start = m.group("from").lower()
            ahead = 1 if start == "tomorrow" else \
                ("monday tuesday wednesday thursday friday saturday sunday".split().index(start) - now.weekday()) % 7
            day = now + timedelta(days=ahead, seconds=secs)
            year = f", {day.year}" if day.year != now.year else ""
            return f"That's {day.strftime('%A, %B')} {day.day}{year}.", "date"
        m = _SPAN_FROM_NOW.match(t) or _ADD_TO_TODAY.match(t) or _DATE_LATER.match(t)
        secs = parse_duration(m.groupdict().get("span") or m.group("a") or m.group("b")) if m else None
        if secs and not secs % 86400 and secs <= 3660 * 86400:
            day = now + timedelta(seconds=secs)
            year = f", {day.year}" if day.year != now.year else ""
            return f"That's {day.strftime('%A, %B')} {day.day}{year}.", "date"
        summed = next((rx.sub(r, t) for rx, r in _ORDERS if rx.match(t)), t)
        summed = _POWERED.sub(_powered, summed)
        m = _MATH.match(summed)
        if m and (not m.group("money") or "of" in m.group("op")):
            return _math(m), "math"
        m = _CHAIN.match(summed)
        if m:
            return _chain(m), "math"
        for rx, say in ((_ONE_NUMBER, _one_number), (_TIP, _tip), (_SPLIT, _split), (_PERCENT, _percent), (_OFF, _off), (_TAX, _tax),
                        (_AVERAGE, _average), (_ADD_UP, _add_up), (_NAMED, _named)):
            m = rx.match(t)
            reply = say(m) if m else None
            if reply:  # _off leaves "150% off" to the model
                return reply, "math"
        said = quicksums.answer(t)
        if said:
            return said, "math"
        said = _run_or_height(t)
        if said:
            return said, "convert"
        km = re.sub(r"\b(\d{1,3})k\b", r"\1 km", t)
        m = _CONVERT[0].match(km) or _CONVERT[1].match(km)
        said = _convert(m) if m else None
        if said:
            return said, "convert"
        m = _TIME_UNITS.match(t)
        if m:
            return _time_units(m), "convert"
        said = holidays.answer(t, now.date()) or datequestions.answer(t, now.date(), now.tzinfo)
        if said:
            return said, "date"
        m = _HOLIDAY_DAY.match(t)
        if m:
            day = parse_when(_holiday(m.group("when")), now)
            name = m.group("when").title().replace("'S", "'s")
            return f"{name} is {day.strftime('%A, %B')} {day.day}.", "date"
        m = next((found for rx in _LEAVE if (found := rx.match(t))), None)
        if m:
            return f"Leave by {_plus_time(m)}", "time"
        m = _SAVE.match(t)
        if m:
            return _saved(m), "math"
        m = _BETWEEN.match(t)
        said = _between(m) if m else None
        if said:
            return said, "time"
        m = _TIME_UNTIL.match(t)
        if m:
            when = m.group("when").lower()
            due = parse_when(f"tomorrow at {when}" if m.group("tomorrow") else when, now)
            minutes = -int(-(due - now).total_seconds() // 60)  # rounded up: never "0 seconds"
            return f"{_asked_span(t, minutes)} until {_hm(due)}{_said_day(due, now.date())}.", "time_until"
        m = _TIME_SINCE.match(t)
        minutes = _since(m.group("when"), now) if m else None
        if m and minutes:
            at = m.group("when").lower()
            return f"{_asked_span(t, minutes)} since {at.replace('.', '').upper() if at[0].isdigit() else at}.", "time_since"
        m = _DAYS_SINCE.match(t)
        if m:
            month, number, today = _MONTHS.index(m.group("month").lower()) + 1, int(m.group("day")), now.date()
            try:
                then = date(today.year - ((month, number) > (today.month, today.day)), month, number)
            except ValueError:
                return None  # February 30th, or a 29th in a short year: the model can ask
            n = (today - then).days
            when = f"{then.strftime('%A, %B')} {then.day}"
            said = f"That's today, {when}." if n == 0 else f"{n} day{'s' if n != 1 else ''} since {when}."
            return said, "days_since"
        m = _DAY_OF.match(t)
        if m:
            n, day = int(m.group("day")), now.date()
            if not 1 <= n <= 31:
                return None
            while day.day != n:  # the next month that has it
                day += timedelta(days=1)
            return f"{day.strftime('%A, %B')} {day.day}.", "date"
        m = _WEEKDAYS_UNTIL.match(t)
        if m:
            day = parse_when(_holiday(m.group("when")), now)
            n = sum((now.date() + timedelta(days=i)).weekday() < 5 for i in range(1, (day.date() - now.date()).days + 1))
            return f"{n} weekday{'' if n == 1 else 's'} through {day.strftime('%A, %B')} {day.day}.", "days_until"
        m = _DAYS_UNTIL.match(t)
        if m:
            said, bare = m.group("when"), m.group("when").lower() in _MONTHS
            if bare and said.lower() == _MONTHS[now.month - 1]:
                return None  # this month's own name could mean now or a year off
            day = parse_when(f"{said} 1" if bare else _holiday(said), now)
            n = (day.date() - now.date()).days
            when = f"{day.strftime('%A, %B')} {day.day}"
            count = f"{n} day{'s' if n != 1 else ''}"
            if (m.group("unit") or "").lower() == "weeks" and n >= 7:
                weeks, rest = divmod(n, 7)
                count = f"{weeks} week{'s' if weeks != 1 else ''}" + (f" and {rest} day{'s' if rest != 1 else ''}" if rest else "")
            said = f"That's today, {when}." if n == 0 else f"{count} until {when}."
            return said, "days_until"
        if self.snoozes is not None and person:
            if _ALERTS_LIST.match(t):
                return self._alerts_list(), "alert_snooze_list"
            said = await self._alerts(t)
            if said:
                return said, "alert_snooze"
        m = _STOPWATCH.match(t) if self.db is not None and person else None
        if m:
            began = float(self.db.get_setting(_STOPWATCH_KEY) or 0)
            if m.group("start"):
                await self._set_stopwatch(str(now.timestamp()), "stopwatch start")
                return "Stopwatch started.", "stopwatch_start"
            if not began:
                return "No stopwatch running.", "stopwatch_read"
            run = _span(now.timestamp() - began)
            if m.group("stop"):
                await self._set_stopwatch("", "stopwatch stop")
                return f"Stopped at {run}.", "stopwatch_stop"
            return f"{run} on the stopwatch.", "stopwatch_read"
        if self.reminders is not None:
            m = _TIMER_END.match(t)
            if m and person:
                return self._timers_left(m.group("name"), ends=True), "timer_left"
            m = _TIMER_NAME.match(t)
            if m and person and m.group("new").lower() not in _VAGUE:
                said = await self._name_timer(m.group("old") or m.group("old2"), m.group("new"))
                if said:
                    return said, "timer_name"
            if person and _TIMER_AGAIN.match(t):
                last = self.reminders.last_timer()
                return (await self._start_timer(*last) if last else "No earlier timer to repeat."), "timer_again"
            if person and _TIMER_LENGTH.match(t):
                last = self.reminders.last_timer()
                return (f"{last[0]} was set for {_span(last[1])}." if last else "No timer has been set yet."), "timer_length"
            m = _TIMER_RANG.match(t)
            if m:
                said = self._timer_rang(m.group("name") or m.group("name2") or m.group("name3"))
                if said:
                    return said, "timer_rang"
            m = _TIMER_LEFT.match(t)
            if m:
                name = m.group("name") or m.group("name2") or m.group("name3")
                if not name or self._timers(name):
                    return self._timers_left(name), "timer_left"
            m = _TIMER_PAUSE.match(t)
            if m and person and (not m.group("name") or self._timers(m.group("name"))):
                resume = m.group("verb").lower() not in ("pause", "hold", "freeze")
                return await self._pause_timer(resume, m.group("name")), "timer_pause"
            m = _TIMER_IT.match(t)
            if m and person and (timers := self._timers()):
                resume = m.group("verb").lower() != "pause"
                if any(r["status"] == "paused" for r in timers) if resume else \
                        self.clock.now().timestamp() - max(r["created_at"] for r in timers) < 120:
                    return await self._pause_timer(resume, None), "timer_pause"
            m = _TIMER_CANCEL.match(t)
            # a name no running timer has goes to the model rather than cancelling the wrong one
            if m and person and (not m.group("name") or self._timers(m.group("name"))):
                every = bool(m.group("all") or m.group("plural"))  # "cancel my timers" means each of them
                return await self._cancel_timers(every, m.group("name")), "timer_cancel"
            m = _TIMER_ADD.match(t)
            if m and person and (not m.group("name") or self._timers(m.group("name"))):
                return await self._add_time(f"{m.group('num')} {m.group('unit')}".lower(), m.group("name")), "timer_add"
            m = _TIMER_CHANGE.match(t)
            if m and person and self._timers(m.group("name")):
                return await self._add_time(f"{m.group('num')} {m.group('unit')}".lower(), m.group("name"),
                                            change=True), "timer_change"
            m = _TIMER_MORE.match(t)
            if m and person and self._timers():
                return await self._add_time(f"{m.group('num')} {m.group('unit')}".lower(), None), "timer_add"
            m = _TIMER_TAKE.match(t)
            if m and person and ((not m.group("name") and not m.group("it")) or self._timers(m.group("name"))):
                return await self._add_time(f"{m.group('num')} {m.group('unit')}".lower(), m.group("name"),
                                            take=True), "timer_take"
            if person and _PUSH_TODAY.match(t):
                return await self._push_today(), "reminder_push_today"
            m = _REMINDERS.match(t)
            if m and person:
                return self._reminder_list((m.group("day") or "").lower()), "reminder_list"
            if person and _NEXT_REMINDER.match(t):
                return self._reminder_list("", first=True), "reminder_next"
            if person and _ONLY_REMINDER.match(t) and (row := self._only_reminder()):
                due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
                every = _repeating(row.get("repeat") or "", due)
                return (f"{row['text']}: {_day(due, self.clock.now().date())} at {_hm(due)}"
                        f"{', ' + every if every else ''}."), "reminder_when"
            m = _REMIND_WHEN.match(t)
            if m and person:
                said = self._reminder_when(m.group("what") or m.group("name") or m.group("task"))
                if said:
                    return said, "reminder_when"
            m = _REMIND_LEFT.match(t)
            if m and person and (said := self._reminder_left(m.group("task") or m.group("name"))):
                return said, "reminder_when"
            if person and _REMIND_THAT.match(t) and (row := self._newest_reminder()) \
                    and self.clock.now().timestamp() - row["created_at"] < 600:
                due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
                return f"{row['text']}, {_day(due, self.clock.now().date())} at {_hm(due)}.", "reminder_when"
            if person and _REMIND_NEWEST.match(t):
                if not (newest := self._newest_reminder()):
                    return "No reminders set.", "reminder_when"
                due = datetime.fromtimestamp(newest["due_at"], self.clock.now().tzinfo)
                return (f"The last one you set: {newest['text']}, {_day(due, self.clock.now().date())}"
                        f" at {_hm(due)}."), "reminder_when"
            if person and _REMIND_LAST.match(t):
                said = self._last_reminder()
                if said:
                    return said, "reminder_last"
            if person:
                m = _ALARM_REPEAT.match(t)
                if m and (m.group("kind") or m.group("every")):
                    at = m.group("at") or m.group("wake")
                    if at[-1].isdigit():
                        at += " am"
                    weekdays = "weekday" in f"{m.group('kind')} {m.group('every')}".lower()
                    day = re.fullmatch(r"every (\w+day)", (m.group("every") or "").lower())
                    if day and day[1] != "day" and not weekdays:
                        return await self._set_alarm(f"{day[1]} {at}", "weekly"), "alarm"
                    return await self._set_alarm(at, "weekdays" if weekdays else "daily"), "alarm"
                m = _ALARM_SET.match(t)
                if m:
                    return await self._set_alarm(m.group("when")), "alarm"
                m = _ALARM_WAKE.match(t)
                if m:
                    when = f"{m.group('hour')} am"
                    return await self._set_alarm(f"tomorrow at {when}" if m.group("tomorrow") else when), "alarm"
                m = _ALARM_ON.match(t)
                if m:
                    return await self._set_alarm(f"{m.group('day')} {m.group('at')}".lower()), "alarm"
                if _ALARMS.match(t):
                    return self._alarm_list(), "alarm_list"
                if _ALARM_LEFT.match(t):
                    return self._alarm_left(), "alarm_left"
                m = _ALARM_SKIP.match(t)
                if m:
                    said = await self._skip_alarm(not m.group("next"), bool(m.group("many") or m.group("many2") or m.group("wake")))
                    if said:
                        return said, "alarm_skip"
                m = _ALARM_CANCEL.match(t)
                if m:
                    said = await self._cancel_alarm(m.group("at"), bool(m.group("all")))
                    if said:
                        return said, "alarm_cancel"
            if person and _SAID_DONE.match(t):
                said = await self._stop_repeating()
                if said:
                    return said, "reminder_done"
            m = _UNTIL.search(t)
            if m and person:
                asked_for = _reminder_in(t[:m.start()])
                if asked_for:
                    return await self._remind(asked_for.group("what"), asked_for.group("when"), True), "reminder"
            m = _REMIND_THAT_CHANGE.match(t)
            if m and person and (row := self._newest_reminder()) \
                    and self.clock.now().timestamp() - row["created_at"] < 600 \
                    and not any(r["created_at"] > row["created_at"] for r in self._timers()):
                way = {w.lower() for w in (m.group("way"), m.group("end")) if w}
                way |= {"up"} if m.group("verb").lower().endswith(" up") else set()
                if said := await self._shift_reminder(row, m.group("by").lower(), bool(way & {"up", "earlier", "sooner"})):
                    return said, "reminder_move"
            m = _SNOOZE.match(t)
            if m and person:
                said = await self._snooze(m.group("num"), m.group("unit"))
                if said:
                    return said, "snooze"
            if person and _REMIND_CANCEL_ALL.match(t):
                return await self._cancel_all_reminders(), "reminder_cancel"
            m = _REMIND_CANCEL_LAST.match(t)
            if m and person:
                said = await self._cancel_newest()
                if said:
                    return said, "reminder_cancel"
            if person and _LEFT_BARE.match(t) and self._timers():
                return self._timers_left(), "timer_left"
            m = _ALARM_MOVE_BARE.match(t)
            if m and person and len(alarms := self._alarms()) == 1:
                old = datetime.fromtimestamp(alarms[0]["due_at"], self.clock.now().tzinfo)
                asked_min = int(m.group("h")) % 12 * 60 + int(m.group("m") or 0)
                half = min(("am", "pm"), key=lambda ap: abs(
                    (asked_min + (720 if ap == "pm" else 0) - old.hour * 60 - old.minute + 720) % 1440 - 720))
                when = f"{m.group('h')}:{m.group('m') or '00'} {half}"
                if said := await self._move_reminder(None, when):
                    return said, "reminder_move"
            m = _REMIND_CANCEL.match(t)
            if m and person:
                said = await self._cancel_reminder(m.group("what") or m.group("name"))
                if said:
                    return said, "reminder_cancel"
            m = _REMIND_MOVE_LAST.match(t)
            if m and person and (newest := self._newest_reminder()):
                said = await self._move_reminder(None, m.group("when").lower(), newest)
                if said:
                    return said, "reminder_move"
            m = _REMIND_SHIFT.match(t)
            if m and person:
                verb = m.group("verb").lower()
                said_way = {w.lower() for w in (m.group("way"), m.group("end")) if w}
                said_way |= {"up"} if verb.endswith(" up") else set()
                said_way |= {"back"} if verb in ("push back", "delay", "postpone") else set()
                sooner = bool(said_way & {"up", "earlier", "sooner"})
                clear = not (sooner and said_way & {"back", "later"}) and (said_way or verb == "push")
                row = None
                if clear:
                    row = self._newest_reminder() if m.group("last") else \
                        self._one_reminder(m.group("what") or m.group("name"))
                if row and (said := await self._shift_reminder(row, m.group("by").lower(), sooner)):
                    return said, "reminder_move"
            m = _REMIND_MOVE.match(t)
            if m and person:
                words = m.group("what") or m.group("name")
                said = await self._move_reminder(words, m.group("when").lower())
                if said:
                    return said, "reminder_move"
            for rx in _TIMER_SET:
                m = rx.match(t)
                if m and person:
                    return await self._set_timer(m.group("dur").lower(),
                                                 (m.groupdict().get("label") or "").strip()), "timer"
            for rx in _REPEAT:
                m = rx.match(t)
                if m and person:
                    return await self._remind_every(m.group("what"), m.group("every").lower(), m.group("time")), \
                        "reminder_repeat"
            m = _reminder_in(t)
            if m and person:
                return await self._remind(m.group("what"), m.group("when")), "reminder"
        if self.db is not None and person and (m := _COST.match(t)):
            today = self.clock.now().date()
            if m.group("today") or m.group("week"):
                days = today.weekday() + 1 if m.group("week") else 1  # a week starts Monday
                spent = sum(cost(model, row) for back in range(days) for model, row in json.loads(
                    self.db.get_setting(f"usage:{(today - timedelta(days=back)).isoformat()}", "") or "{}").items())
                span = "this week" if m.group("week") else "today"
                return f"About ${spent:.2f} so far {span}, estimated at list prices.", "cost"
            return f"About {status(self.db, today)['line']}, estimated at list prices.", "cost"
        if self.board is not None and person:
            if self.reminders is not None and _PLATE.match(t):
                return self._plate(), "plate"
            if self.undo is not None and _UNDO_LIST.match(t):
                return self._undo_list(), "undo_list"
            m = _TASKS_ADDED.match(t)
            if m:
                return self._added(m.group("when").lower()), "task_list"
            m = _TASK_DUE.match(t)
            if m and (said := self._task_due(m.group("after") or m.group("before"))):
                return said, "task_list"
            m = _DONE.match(t)
            if m:
                return self._done(m.group("when").lower()), "done_today"
            if _TASKS.match(t):
                return self._task_list(), "task_list"
            if _BOTH_LISTS.match(t):
                return f"{ShoppingList(self.db).read()} {self._task_list()}", "task_list"
            m = _TASK_AGE.match(t)
            if m and (said := self._task_age(m.group("words"))):
                return said, "task_list"
            if self.loops is not None and _PROMISED.match(t):
                return self._promised(), "promised"
            if self.loops is not None and _PROMISE_COUNT.match(t):
                n = sum(x["direction"] == "i_owe" for x in self.loops.list())
                return f"{n} open promise{'' if n == 1 else 's'}.", "promised"
            if _PAST_DUE.match(t):
                return self._past_due(), "past_due"
            m = _TASK_ADDED.match(t)
            if m:
                return self._task_edge(oldest=bool(m.group("old"))), "task_list"
            if _TASK_FINISHED.match(t):
                return self._task_edge(finished=True), "done_today"
            if _NEXT_TASK.match(t):
                return self._next_task(), "next_task"
            m = _DUE.match(t)
            if m:
                return self._due(m.group("when").lower()), "due_soon"
            m = _TASK_PUSH.match(t)
            if m and person and (said := await self._push_task(m.group("what"), m.group("day").lower(), bool(m.group("task")))):
                return said, "task_due"
            m = _TASK_RENAME.match(t)
            if m:
                said = await self._rename_last_task(m.group("new"))
                if said:
                    return said, "task_rename"
            m = _TASK_LAST.match(t)
            if m:
                said = await self._last_task(bool(m.group("drop")))
                if said:
                    return said, "task_done"
            m = _TASK_WHEN.match(t)
            if m and (said := self._task_due_when(m.group("what"))):
                return said, "task_when"
            m = _TASK_DROP.match(t)
            if m and person and (said := await self._drop_task(m.group("what"))):
                return said, "task_done"
            m = _TASK_FINISH.match(t)
            if m and person and (said := await self._finish_task(m.group("what"))):
                return said, "task_done"
            m = _TASK_DID.match(t)
            if m and person and (said := await self._finish_task(f"{m.group('verb')} {m.group('rest')}", exact=True)):
                return said, "task_done"
            m = _TASK_DONE.match(t)
            if m:
                said = await self._task_done(m.group("what") or m.group("what2") or m.group("what3"))
                if said:
                    return said, "task_done"
            for rx in _TASK:
                m = rx.match(t)
                if m:
                    return await self._task(m.group("what")), "task"
        if person and self.presence is not None and _WHY_HOME.match(t):
            return await self._why_home(), "why_home"
        m = _WHEN_HOME.match(t) if person and self.presence is not None else None
        # a bare "when did I get/come/arrive" is not about home
        if m and (not m.group("got") or re.search(r"\b(?:home|back|house)\b", t, re.I)):
            return self._when_home(bool(m.group("got")), bool(m.group("today"))), "when_home"
        if self.home is not None:
            m = _ROOM_TEMP.match(t)
            said = await self._room_temp((m.group("room") or "").strip().lower()) if m else None
            if said:
                return said, "temperature"
            which = _WHICH_LIGHTS.match(t)
            m = None if which else _IS_LIGHT.match(t)  # "are the lights on" is not a room called "the"
            if m or which:
                said = await self._lights_read(m.group("room").strip().lower() if m else "",
                                               m.group("ask").lower() if m else "")
                if said:
                    return said, "lights_read"
            m = _LAST_MOTION.match(t)
            said = await self._last_motion(m.group("room").strip().lower()) if m else None
            if said:
                return said, "last_motion"
            m = _LAST_DOOR.match(t)
            said = await self._last_door((m.group("name") or m.group("name2")).strip().lower()) if m else None
            if said:
                return said, "last_door"
            m = _DOORS.match(t)
            said = await self._doors((m.group("name") or "").strip(), bool(m.group("broad"))) if m else None
            if said:
                return said, "doors"
            m = _LOCKED.match(t)
            said = await self._locks((m.group("name") or "").strip().lower()) if m else None
            if said:
                return said, "locks"
            if _GARAGE.match(t):
                said = await self._garage()
                if said:
                    return said, "garage"
            said = await self._thermostat_read() if _THERMO_READ.match(t) else None
            if said:
                return said, "thermostat_read"
        if self.home is not None and person:
            said = await morewords.answer(self, t, asked and not _COMMAND.match(t))  # "shut off the kitchen light"
            if said:
                return said
            for rx in _LIGHTS:
                m = rx.match(t)
                if m:
                    room = (m.groupdict().get("room1") or m.groupdict().get("room2") or "").strip().lower()
                    if room in _SAID_THERE:
                        return None  # the room said a turn ago: the model has the conversation
                    if room in _SAID_HERE:
                        room = ""  # the room of the screen or station that heard it, else ask
                    pct = m.groupdict().get("pct")
                    on = (m.groupdict().get("on") or "on").lower() == "on"
                    if _ASKING.match(t) or (asked and not _COMMAND.match(t)) \
                            or _LATER.search(f"{m.group('room1') or ''} {m.group('room2') or ''}"):
                        return None  # the model answers the question or sets up the delay
                    return await self._lights(room, on if pct is None else int(pct) > 0,
                                              None if pct is None else min(100, int(pct)), t), "lights"
            m = _PLUG.match(t)
            if m:
                said = await self._plug(m.group("name") or m.group("name2"),
                                        (m.group("on") or m.group("on2")).lower() == "on")
                if said:
                    return said, "plug"
            m = _THERMO.match(t)
            if m:
                return await self._thermostat(int(m.group("deg"))), "thermostat"
        for extra in self.extras:
            try:
                said = await extra(t, person)
            except Exception:  # noqa: BLE001 - one module's trouble never blocks the brain
                log.debug("instant extra failed", exc_info=True)
                continue
            if said:  # (reply, name); a bare reply (0.1.6's briefing and name-growth answers) is named by its module
                return said if isinstance(said, tuple) else (said, type(getattr(extra, "__self__", extra)).__module__.rsplit(".", 1)[-1])
        return None

    # ------------------------------------------------------------------ timers and reminders
    async def _set_timer(self, dur: str, label: str) -> str:
        d = " ".join(re.sub(r"\band a half\b", "", dur.replace("-", " ")).split())  # "a 20-minute timer"
        seconds = parse_duration(d)
        if seconds is not None and "and a half" in dur:
            unit = 3600 if re.search(r"hours?|hrs?", dur) else 60
            seconds += unit / 2
        if not seconds or seconds <= 0 or seconds > 24 * 3600:
            raise ValueError(f"'{dur}' isn't a timer length")
        label = "" if label.lower() in _VAGUE else label  # "set another timer for 5 minutes"
        return await self._start_timer(label[:1].upper() + label[1:] + " timer" if label else "Timer", seconds)

    async def _start_timer(self, name: str, seconds: float) -> str:
        row =self.reminders.add(name, timedelta(seconds=seconds), kind="timer")
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"timer: {row['text']}", {"id": row["id"], "what": "timer"},
                                   source="voice")
        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        return f"{name}: {_span(seconds)}, done at {_hm(due)}."

    def _timers(self, name: str | None = None) -> list[dict[str, Any]]:
        wanted = f"{name} timer".lower() if name else ""
        return [r for r in self.reminders.list() + self.reminders.paused()
                if r.get("kind") == "timer" and (not wanted or r["text"].lower() == wanted)]

    async def _name_timer(self, old: str | None, new: str) -> str | None:
        """None: a current name no timer has, so the model takes it."""
        timers = self._timers(old)
        if not timers:
            return None if old else "No timers running."
        if len(timers) > 1:
            return f"Which one? You have {' and '.join(r['text'] for r in timers[:3])}."
        timer, name = timers[0], new[:1].upper() + new[1:] + " timer"
        self.reminders.rename(timer["id"], name)
        if self.undo is not None:
            await self.undo.record("reminder_rename", f"rename timer: {timer['text']} to {name}",
                                   {"id": timer["id"], "text": timer["text"]}, source="voice")
        return f"{timer['text']} is now {name}."

    async def _pause_timer(self, resume: bool, name: str | None) -> str:
        timers = self._timers(name)
        if not timers:
            return "No timers running."
        could = [r for r in timers if (r["status"] == "paused") == resume]
        if not could:
            return "That timer isn't paused." if resume else "That timer is already paused."
        timer = max(could, key=lambda r: (r["created_at"], r["id"]))
        if (self.reminders.resume if resume else self.reminders.pause)(timer["id"]) and self.undo is not None:
            await self.undo.record("reminder_pause", f"{'resume' if resume else 'pause'} timer: {timer['text']}",
                                   {"id": timer["id"], "paused": not resume}, source="voice")
        now = self.clock.now().timestamp()
        row = self.reminders.get(timer["id"])
        left = row["due_at"] - now if resume else next(r["left"] for r in self.reminders.paused() if r["id"] == timer["id"])
        return f"{'Resumed' if resume else 'Paused'} {timer['text']}: {_span(left)} left."

    def _timers_left(self, name: str | None = None, ends: bool = False) -> str:
        timers = self._timers(name)
        if not timers:
            return "No timers running."
        now = self.clock.now().timestamp()
        parts = [f"{r['text']}: paused, {_span(r['left'])} left" if r["status"] == "paused"
                 else f"{r['text']}: {_span(r['due_at'] - now)} left" + (f", done at {self._at(r['due_at'])}" if ends else "")
                 for r in timers[:3]]
        return "; ".join(parts) + "."

    def _timer_rang(self, name: str | None) -> str | None:
        """A running one answers "not yet"; else the last one that fired in the past day. None: a name never set."""
        if self._timers(name):
            return "Not yet. " + self._timers_left(name)
        now, wanted = self.clock.now().timestamp(), f"{name} timer".lower() if name else ""
        rang = [r for r in self.reminders.list(include_done=True)
                if r.get("kind") == "timer" and r["status"] == "fired" and now - r["fired_at"] < 86400
                and (not wanted or r["text"].lower() == wanted)]
        if not rang:
            return None if name else "No timer has gone off in the last day."
        last = max(rang, key=lambda r: r["fired_at"])
        if last["fired_at"] - last["due_at"] > MISSED_AFTER_S:  # Basil was off then: it never rang
            return f"{last['text']} was due at {self._at(last['due_at'])} but didn't ring."
        ago = now - last["fired_at"]
        when = f"{_span(ago)} ago" if ago >= 60 else "just now"
        return f"Yes. {last['text']} went off {when}, at {self._at(last['fired_at'])}."

    async def _cancel_timers(self, every: bool, name: str | None = None) -> str:
        timers = self._timers()
        if not timers:
            return "No timers running."
        matching = self._timers(name)
        chosen = matching if every else [max(matching, key=lambda r: r["created_at"])]
        for r in chosen:
            if self.reminders.cancel(r["id"]) and self.undo is not None:
                await self.undo.record("reminder_restore", f"cancel timer: {r['text']}", {"id": r["id"]},
                                       source="voice")
        left = len(timers) - len(chosen)
        what = f"{len(chosen)} timers" if len(chosen) > 1 else chosen[0]["text"]
        return f"Cancelled {what}." + (f" {left} still running." if left else "")

    async def _add_time(self, amount: str, name: str | None, take: bool = False, change: bool = False) -> str:
        seconds = parse_duration(amount)
        if not seconds or seconds <= 0 or seconds > 24 * 3600:
            raise ValueError(f"'{amount}' isn't a timer length")
        timers = self._timers(name)
        if not timers:
            return "No timers running."
        timer = max(timers, key=lambda r: (r["created_at"], r["id"]))
        paused = timer["status"] == "paused"
        remaining = timer["left"] if paused else timer["due_at"] - self.clock.now().timestamp()
        if take and seconds >= remaining:  # never make a timer go off, or vanish, by subtracting
            return f"{timer['text']} only has {_span(max(remaining, 0))} left, so I left it alone."
        done = f"{'Took off' if take else 'Added'} {_span(seconds)}."
        if take:
            seconds = -seconds
        if change:  # the new length, counted from now
            done, seconds = "Changed.", seconds - remaining
        if paused:
            self.reminders.set_left(timer["id"], timer["left"] + seconds)
            return f"{done} {timer['text']}: paused, {_span(timer['left'] + seconds)} left."
        due = timer["due_at"] + seconds
        if self.reminders.move(timer["id"], due) and self.undo is not None:
            await self.undo.record("reminder_move", f"{'change' if change else 'take' if take else 'add'} time: {timer['text']}",
                                   {"id": timer["id"], "due_at": timer["due_at"]}, source="voice")
        left = due - self.clock.now().timestamp()
        return f"{done} {timer['text']}: {_span(left)} left."

    def _reminder_list(self, day: str, first: bool = False) -> str:
        from datetime import datetime

        now = self.clock.now()
        today = now.date()
        rows = [(datetime.fromtimestamp(r["due_at"], now.tzinfo), r["text"], r.get("repeat"))
                for r in self.reminders.list() if r.get("kind") != "timer"]
        if first:
            rows = sorted(rows, key=lambda r: r[0])[:1]
        said = day if day in ("", "today", "tomorrow") else day.title()
        if day == "this week":  # through Sunday, each with its own day
            rows = sorted((r for r in rows if (r[0].date() - today).days <= 6 - today.weekday()), key=lambda r: r[0])
            if not rows:
                return "No reminders this week."
        elif day:
            ahead = ["today", "tomorrow"].index(day) if day in ("today", "tomorrow") else \
                ("monday tuesday wednesday thursday friday saturday sunday".split().index(day) - today.weekday()) % 7
            wanted = today + timedelta(days=ahead)
            # a repeating reminder only stores its next time, so one due earlier still happens on the day asked about
            on_day = []
            for due, text, repeat in rows:
                again = due.date() < wanted and (
                    repeat == "daily" or (repeat == "weekdays" and wanted.weekday() < 5)
                    or (repeat == "weekends" and wanted.weekday() >= 5)
                    or (repeat == "weekly" and due.weekday() == wanted.weekday())
                    or (repeat == "alternate" and (wanted - due.date()).days % 2 == 0)
                    or (repeat == "biweekly" and (wanted - due.date()).days % 14 == 0)
                    or (repeat == "monthly" and due.day == wanted.day))
                if due.date() == wanted or again:
                    on_day.append((due.replace(year=wanted.year, month=wanted.month, day=wanted.day), text, repeat))
            rows = sorted(on_day, key=lambda r: r[0])
        if not rows:
            if not day:
                return "No reminders set."
            return f"No reminders {'on ' if said != day else ''}{said}."
        parts = []
        for due, text, repeat in rows[:3]:
            # asked about one day, the day is what matters; asked for all of them, so is the fact that it repeats
            every = _repeating(repeat or "", due)
            parts.append(f"{text}, {(not day and every) or _day(due, today)} at {_hm(due)}")
        more = f"; and {len(rows) - 3} more" if len(rows) > 3 else ""
        return "; ".join(parts) + more + "."

    async def _push_today(self) -> str:
        """Today's remaining one-off reminders, same time tomorrow. Alarms, timers and repeats stay put."""
        from datetime import datetime

        now = self.clock.now()
        moves = []
        for r in self.reminders.list():
            due = datetime.fromtimestamp(r["due_at"], now.tzinfo)
            if r.get("kind") == "reminder" and not r.get("repeat") and due.date() == now.date() and due > now:
                if self.reminders.move(r["id"], (due + timedelta(days=1)).timestamp()):
                    moves.append([r["id"], r["due_at"]])
        if not moves:
            return "No one-off reminders left today."
        what = f"{len(moves)} reminder{'s' if len(moves) != 1 else ''}"
        if self.undo is not None:
            await self.undo.record("reminder_move_many", f"moved {what} to tomorrow", {"moves": moves}, source="voice")
        return f"Moved {what} to the same time tomorrow."

    def _one_reminder(self, words: str) -> dict[str, Any] | None:
        """The reminder holding those words, only when exactly one does."""
        if words.strip(" .").lower() in _VAGUE:
            return None
        wanted = re.compile(rf"\b{re.escape(words.strip(' .'))}\b", re.I)
        found = [r for r in self.reminders.list() if r.get("kind") != "timer" and wanted.search(r["text"])]
        return found[0] if len(found) == 1 else None

    def _reminder_when(self, words: str) -> str | None:
        """Only when exactly one reminder holds those words; anything else goes to the model."""
        from datetime import datetime

        row = self._one_reminder(words)
        if row is None:
            return None
        now = self.clock.now()
        due = datetime.fromtimestamp(row["due_at"], now.tzinfo)
        every = _repeating(row.get("repeat") or "", due)
        return f"{row['text']}: {_day(due, now.date())} at {_hm(due)}{', ' + every if every else ''}."

    def _reminder_left(self, words: str) -> str | None:
        """Time left on the one reminder holding those words; over a day away, its day and time instead."""
        from datetime import datetime

        row = self._one_reminder(words)
        if row is None:
            return None
        now = self.clock.now()
        left = row["due_at"] - now.timestamp()
        if not 0 < left < 86400:
            return self._reminder_when(words)
        due = datetime.fromtimestamp(row["due_at"], now.tzinfo)
        return f"{_span(left)} until {row['text']}, at {_hm(due)}."

    def _last_reminder(self) -> str | None:
        """The last one that rang in the past day; one that came due while Basil was off never rang."""
        now = self.clock.now().timestamp()
        rang = [r for r in self.reminders.list(include_done=True)
                if r.get("kind") != "timer" and r["text"] != "Alarm" and r.get("fired_at")
                and now - r["fired_at"] < 86400 and r["fired_at"] - r["due_at"] <= MISSED_AFTER_S]
        if not rang:
            return None
        last = max(rang, key=lambda r: r["fired_at"])
        ago = now - last["fired_at"]
        when = f"{_span(ago)} ago" if ago >= 60 else "just now"
        return f"{last['text']}, {when}."

    async def _move_reminder(self, words: str | None, when: str,
                             row: dict[str, Any] | None = None) -> str | None:
        """``words`` None without a ``row`` means the alarm, when exactly one is set."""
        # a time alone keeps the reminder's day, "tomorrow" alone keeps its time; a repeating one, or a new time
        # already past, goes to the model
        from datetime import datetime

        alarm = words is None and row is None
        if row is None:
            alarms = self._alarms() if alarm else []
            row = self._one_reminder(words) if words is not None else alarms[0] if len(alarms) == 1 else None
        if row is None or row.get("repeat"):
            return None
        now = self.clock.now()
        old = datetime.fromtimestamp(row["due_at"], now.tzinfo)
        if when == "tomorrow":
            tomorrow = now.date() + timedelta(days=1)
            new = old.replace(year=tomorrow.year, month=tomorrow.month, day=tomorrow.day)
        elif re.fullmatch(_CLOCK, when, re.I):
            clock = parse_when(f"at {when}", now)
            new = old.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
        else:
            m = re.fullmatch(rf"(?:({_MOVE_DAY}) (?:at )?({_CLOCK})|({_CLOCK}) ({_MOVE_DAY}))", when, re.I)
            new = parse_when(f"{m.group(1) or m.group(4)} at {m.group(2) or m.group(3)}" if m else when, now)
        if new <= now:
            return None
        return await self._moved(row, new, alarm)

    async def _shift_reminder(self, row: dict[str, Any], by: str, sooner: bool = False) -> str | None:
        """Later (or sooner) by that much; a repeating one, or a result still in the past, goes to the model."""
        from datetime import datetime

        days = re.fullmatch(rf"({_NUM})[\s-]*days?", by)
        seconds = parse_duration(f"{days.group(1)} hours") if days else parse_duration(by)
        if row.get("repeat") or not seconds or seconds <= 0:
            return None
        now = self.clock.now()
        new = datetime.fromtimestamp(row["due_at"], now.tzinfo) + timedelta(seconds=seconds * (24 if days else 1) * (-1 if sooner else 1))
        return None if new <= now else await self._moved(row, new)

    async def _moved(self, row: dict[str, Any], new: Any, alarm: bool = False) -> str | None:
        now = self.clock.now()
        if not self.reminders.move(row["id"], new.timestamp()):
            return None
        if self.undo is not None:
            await self.undo.record("reminder_move", f"move reminder: {row['text']}",
                                   {"id": row["id"], "due_at": row["due_at"]}, source="voice")
        if alarm:
            return f"Alarm moved to {_hm(new)} {_day(new, now.date())}."
        return f"Moved. I'll remind you{_said_day(new, now.date())} at {_hm(new)}: {row['text']}."

    async def _cancel_reminder(self, words: str) -> str | None:
        """Cancels only when exactly one reminder holds those words; anything else goes to the model."""
        row = self._one_reminder(words)
        return None if row is None else await self._drop_reminder(row)

    def _only_reminder(self) -> dict[str, Any] | None:
        """The one reminder set, never an alarm or timer; none or several is None."""
        rows = [r for r in self.reminders.list() if r.get("kind") == "reminder" and r["text"] != "Alarm"]
        return rows[0] if len(rows) == 1 else None

    def _newest_reminder(self) -> dict[str, Any] | None:
        """The reminder set last, never an alarm or timer."""
        rows = [r for r in self.reminders.list() if r.get("kind") == "reminder" and r["text"] != "Alarm"]
        return max(rows, key=lambda r: r["id"], default=None)

    async def _cancel_newest(self) -> str | None:
        row = self._newest_reminder()
        if row is None:
            return None
        return await self._drop_reminder(row)

    async def _cancel_all_reminders(self) -> str:
        """Alarms and timers stay: they have their own words."""
        done = [r["id"] for r in self.reminders.list()
                if r.get("kind") == "reminder" and r["text"] != "Alarm" and self.reminders.cancel(r["id"])]
        if not done:
            return "No reminders set."
        if self.undo is not None:
            await self.undo.record("reminder_restore", "cancel all reminders", {"ids": done}, source="voice")
        many = "1 reminder" if len(done) == 1 else f"{len(done)} reminders"
        return f"Cancelled {many}." + (" Say undo to bring them back." if self.undo is not None else "")

    async def _drop_reminder(self, row: dict[str, Any]) -> str | None:
        if not self.reminders.cancel(row["id"]):
            return None
        text = row["text"]
        if self.undo is not None:
            await self.undo.record("reminder_restore", f"cancel reminder: {text}", {"id": row["id"]},
                                   source="voice")
        return f"Cancelled your reminder: {text}."

    async def _remind(self, what: str, when: str, until: bool = False) -> str:
        what = re.sub(r"^(?:to|that|about) ", "", what.strip()).rstrip(" .")
        row = self.reminders.add(what[:1].upper() + what[1:], when.strip())
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"reminder: {row['text']}", {"id": row["id"], "what": "reminder"},
                                   source="voice")
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        day = _said_day(due, self.clock.now().date())
        if until:
            self.reminders.until_done(row["id"])
        tail = " I'll repeat it every 10 minutes until you say done, 3 times at most." if until else ""
        return f"I'll remind you{day} at {_hm(due)}: {row['text']}.{tail}"

    async def _stop_repeating(self) -> str | None:
        stopped = self.reminders.done()
        for row in stopped if self.undo is not None else []:
            await self.undo.record("reminder_restore", f"reminder done: {row['text']}", {"id": row["id"]},
                                   source="voice")
        return f"Okay, I'll stop reminding you: {'; '.join(r['text'] for r in stopped)}." if stopped else None

    async def _remind_every(self, what: str, every: str, time: str) -> str:
        what = what.strip().rstrip(" .")
        named = re.search(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day", every)
        day = named[0] if named else ""
        other = "every other" in every or "every two" in every
        when: Any = f"{day or 'at'} {time}"
        if "month" in every:
            repeat = "monthly"
            number = re.search(r"\d+", every)
            now = self.clock.now()
            when = parse_when(f"today at {time}", now).replace(day=int(number[0]) if number else 1)
            if when <= now:
                when = next_repeat(when, repeat)
        elif other:
            repeat = "biweekly" if day or "week" in every else "alternate"
        else:
            repeat = "weekly" if day else "weekdays" if "weekday" in every else "weekends" if "weekend" in every else "daily"
        row = self.reminders.add(what[:1].upper() + what[1:], when, repeat=repeat)
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"reminder: {row['text']}", {"id": row["id"], "what": "reminder"},
                                   source="voice")
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        start = f", starting {due:%A, %B} {due.day}" if repeat in ("alternate", "biweekly", "monthly") else ""
        return f"I'll remind you {_repeating(repeat, due)} at {_hm(due)}{start}: {row['text']}."

    async def alarm(self, when: str) -> str:
        """A bare time said out of the blue ("330 pm"): an alarm, set at once, that "undo" takes back (Dec 7)."""
        try:
            said = await self._set_alarm(when)
        except ValueError as exc:
            return f"I couldn't set an alarm for {when} ({exc})."
        self._hit("alarm")
        return said

    async def _set_alarm(self, when: str, repeat: str = "") -> str:
        row = self.reminders.add("Alarm", when.strip(), repeat=repeat)
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        day = _said_day(due, self.clock.now().date())
        entry = None
        if self.undo is not None:  # the HUD's toast gets an Undo button for it ("Done: alarm for 3:30 PM")
            entry = await self.undo.record("reminder_cancel", f"alarm for {_hm(due)}{day}",
                                           {"id": row["id"], "what": "alarm"}, source="voice")
        self.last_alarm = {"id": row["id"], "undo_id": (entry or {}).get("id"), "said": f"{_hm(due)}{day}"}
        if repeat:
            return f"Alarm set for {_hm(due)} {_repeating(repeat, due)}, starting{day or ' today'}. Say undo to take it back."
        return f"Alarm set for {_hm(due)}{day}. Say undo to take it back."

    async def take_back_alarm(self) -> str:
        """"Never mind" right after a bare-time alarm: that alarm goes (Dec 8), whatever else was done since."""
        last = getattr(self, "last_alarm", None)
        if not last:
            return ""
        self.last_alarm = None
        if self.undo is not None and last.get("undo_id") is not None:
            done = await self.undo.undo(int(last["undo_id"]))  # its undo row is used up with it
            if not done.get("undone"):
                return "That alarm was already gone."
        elif not self.reminders.cancel(int(last["id"])):
            return "That alarm was already gone."
        return f"Okay, no alarm at {last['said']}."

    def _alerts_list(self) -> str:
        left = self.snoozes.minutes_left()
        if not left:
            return "No alerts are snoozed."
        return " ".join(f"{a.capitalize()} alerts are quiet for another {_span(n * 60)}." for a, n in left.items())

    async def _alerts(self, t: str) -> str | None:
        """Quiet one area's house alerts or bring them back, with undo. Away alerts always come through."""
        old = self.db.get_setting(SNOOZE_KEY, None)

        async def keep(label: str) -> None:
            if self.undo is not None:
                await self.undo.record_setting(SNOOZE_KEY, old, label)

        m = _ALERTS_QUIET.match(t)
        if m:
            area, num = m.group("area").lower(), m.group("num")
            n = 1 if num is None or num.startswith("a") else int(num)
            minutes = min(n * (1 if (m.group("unit") or "").startswith("minute") else 60), MAX_MINUTES)
            if area in ("all", "all the", "every", "house") or minutes <= 0:
                return None  # one area at a time; the model asks which
            try:
                area = self.snoozes.set(area, minutes)
            except ValueError:
                return None
            await keep(f"snoozed {area} alerts")
            return f"{area.capitalize()} alerts are quiet for {_span(minutes * 60)}. Away alerts still come through."
        m = _ALERTS_BACK.match(t)
        if m:
            area = (m.group("area") or m.group("area2")).lower()
            if area in ("all", "all the", "all of the", "all my"):
                self.snoozes.clear()
                await keep("all alerts back on")
                return "All alerts are back on."
            try:
                area = self.snoozes.set(area, 0)
            except ValueError:
                return None
            await keep(f"{area} alerts back on")
            return f"{area.capitalize()} alerts are back on."
        return None

    async def _snooze(self, num: str | None, unit: str | None) -> str | None:
        """Bring back whatever went off in the last 15 minutes; with nothing that recent, the model answers."""
        since = self.clock.now().timestamp() - 15 * 60
        rang = [r for r in self.reminders.list(include_done=True)
                if r["status"] != "cancelled" and (r.get("fired_at") or 0) >= since]
        if not rang:
            return None
        last = max(rang, key=lambda r: r["fired_at"])
        n = 10 if num is None else 1 if num.startswith("a") else int(num)
        row = self.reminders.snooze(last["id"], n * 60 if unit and unit.startswith("hour") else n)
        if self.undo is not None:
            await self.undo.record("reminder_cancel", f"snooze: {last['text']}",
                                   {"id": row["id"], "what": "reminder"}, source="voice")
        from datetime import datetime

        due = datetime.fromtimestamp(row["due_at"], self.clock.now().tzinfo)
        return f"Snoozed until {_hm(due)}."

    def _alarms(self) -> list[dict[str, Any]]:
        return [r for r in self.reminders.list() if r.get("kind") != "timer" and r["text"] == "Alarm"]

    def _alarm_list(self) -> str:
        from datetime import datetime

        now = self.clock.now()
        said = []
        found = self._alarms()
        for r in sorted(found, key=lambda r: r["due_at"])[:3]:
            due = datetime.fromtimestamp(r["due_at"], now.tzinfo)
            said.append(f"{_hm(due)} {_repeating(r.get('repeat') or '', due) or _day(due, now.date())}")
        head = f"{len(found)} alarms, the next three" if len(found) > 3 else f"Alarm{'s' if len(said) > 1 else ''}"
        return f"{head}: {'; '.join(said)}." if said else "No alarms set."

    def _at(self, stamp: float) -> str:
        from datetime import datetime

        return _hm(datetime.fromtimestamp(stamp, self.clock.now().tzinfo))

    def _alarm_left(self) -> str:
        from datetime import datetime

        now = self.clock.now()
        found = self._alarms()
        if not found:
            return "No alarms set."
        at = min(r["due_at"] for r in found)
        due = datetime.fromtimestamp(at, now.tzinfo)
        left = at - now.timestamp()
        span = _span(max(60, round(left / 60) * 60))  # whole minutes
        return f"Your alarm goes off in {span}, at {_hm(due)}{_said_day(due, now.date())}."

    async def _set_stopwatch(self, value: str, label: str) -> None:
        old = self.db.get_setting(_STOPWATCH_KEY)
        self.db.set_setting(_STOPWATCH_KEY, value)
        if self.undo is not None:
            await self.undo.record_setting(_STOPWATCH_KEY, old, label)

    async def _skip_alarm(self, tomorrow: bool, every: bool) -> str | None:
        """The next ring, or tomorrow's, doesn't happen. None hands it to the model: nothing fits, or it's unclear."""
        from datetime import datetime

        now = self.clock.now()
        found = sorted(self._alarms(), key=lambda r: r["due_at"])
        dates = {r["id"]: datetime.fromtimestamp(r["due_at"], now.tzinfo).date() for r in found}
        if tomorrow:
            # after midnight "tomorrow" can mean the alarm a few hours off: don't guess at who oversleeps
            if now.hour < 4 and now.date() in dates.values():
                return None
            found = [r for r in found if dates[r["id"]] == now.date() + timedelta(days=1)]
        else:
            found = found[:1]
        if not found or (len(found) > 1 and not every):
            return None
        said = []
        for r in found:
            due = datetime.fromtimestamp(r["due_at"], now.tzinfo)
            after = next_repeat(due, r.get("repeat") or "")
            if after is None:
                if not self.reminders.cancel(r["id"]):
                    continue
                kind, args, tail = "reminder_restore", {"id": r["id"]}, ""
            else:
                if not self.reminders.move(r["id"], after.timestamp()):
                    continue
                kind, args = "reminder_move", {"id": r["id"], "due_at": r["due_at"]}
                tail = f" It rings next {_day(after, now.date())}."
            if self.undo is not None:
                await self.undo.record(kind, f"skip {_hm(due)} alarm", args, source="voice")
            said.append(f"Skipping the {_hm(due)} alarm {_day(due, now.date())}.{tail}")
        return f"{' '.join(said)} Say undo to take it back." if said else None

    async def _cancel_alarm(self, at: str | None = None, every: bool = False) -> str | None:
        """Every one when asked for all; else only when exactly one fits, and the model sorts out which was meant."""
        found = self._alarms()
        if at:
            from datetime import datetime

            now = self.clock.now()
            want = parse_when(at, now)
            found = [r for r in found
                     if (d := datetime.fromtimestamp(r["due_at"], now.tzinfo)).hour == want.hour
                     and d.minute == want.minute]
        if not found or (len(found) > 1 and not every):
            return None
        # "turn off the alarm" while a repeating one is ringing means this ring, not every morning from now on
        last = found[0]
        if not at and not every and last.get("repeat") and (last.get("fired_at") or 0) >= self.clock.now().timestamp() - 15 * 60:
            from datetime import datetime

            due = datetime.fromtimestamp(last["due_at"], self.clock.now().tzinfo)
            return f"Okay. Your {_hm(due)} {_repeating(last['repeat'], due)} alarm stays for next time."
        done = 0
        for r in found:
            if self.reminders.cancel(r["id"]):
                done += 1
                if self.undo is not None:
                    await self.undo.record("reminder_restore", "cancel alarm", {"id": r["id"]}, source="voice")
        if not done:
            return None
        return "Alarm cancelled." if done == 1 else f"Cancelled {done} alarms."

    # ------------------------------------------------------------------ tasks
    async def _task(self, what: str) -> str:
        title = what.strip().rstrip(" .")
        title = title[:1].upper() + title[1:]
        task = await self.board.add(title)
        if self.undo is not None:
            await self.undo.record("task_park", f"new task: {title}", {"id": task["id"]}, source="voice")
        return f"Added to your tasks: {title}."

    def _named_task(self, words: str, exact: bool = False) -> dict[str, Any] | None:
        """The one open task holding those words (or titled exactly so); none or several is the model's to sort out."""
        words = re.sub(r"^(?:the |my )|(?: task| to[- ]?do| one)$", "", words.strip(" ."), flags=re.I).lower()
        if not words or words in _VAGUE | {"it", "task", "everything"}:
            return None
        if exact:
            found = [r for r in self.board.list()
                     if re.sub(r"^(?:the |my )", "", str(r["title"]).strip(" .").lower()) == words]
        else:
            wanted = re.compile(rf"\b{re.escape(words)}\b", re.I)
            found = [r for r in self.board.list() if wanted.search(str(r["title"]))]
        return found[0] if len(found) == 1 else None

    async def _task_done(self, words: str) -> str | None:
        task = self._named_task(words)
        return None if task is None else await self._close_task(task)

    async def _finish_task(self, words: str, exact: bool = False) -> str | None:
        """"Done with work" must not close "Work on taxes": part of a title counts only when he says "task"."""
        words = words.strip(" .")
        said_task = not exact and bool(re.search(r" (?:task|to[- ]?do|one)$", words, re.I))
        task = self._named_task(words, exact=not said_task)
        if task is None and re.match(r"\w{3,}ing ", words):
            task = self._named_task(re.sub(r"^(\w{3,}?)ing ", r"\1 ", words), exact=True)
        return None if task is None else await self._close_task(task)

    async def _drop_task(self, words: str) -> str | None:
        task = self._named_task(words)
        return None if task is None else await self._close_task(task, drop=True)

    def _task_due_when(self, words: str) -> str | None:
        task = self._named_task(words)
        if task is None:
            return None
        title = str(task["title"]).rstrip(" .")
        if not task.get("due"):
            return f"{title} has no due date."
        from datetime import date

        day = date.fromisoformat(str(task["due"])[:10])
        return f"{title} is due {day:%A, %B} {day.day}."

    async def _last_task(self, drop: bool) -> str | None:
        """The open task added last; "delete" sets it aside, so undo brings it back."""
        task = max(self.board.list(), key=lambda r: r["id"], default=None)
        return None if task is None else await self._close_task(task, drop)

    async def _push_task(self, words: str, day: str, said_task: bool = False) -> str | None:
        """Part of a title counts only when he said "task"; a bare "move the meeting" stays the model's."""
        task, now = self._named_task(words, exact=not said_task), self.clock.now()
        if task is None:
            return None
        new = now.date() if day == "today" else now.date() + timedelta(days=1) if day == "tomorrow" \
            else now.date() + timedelta(days=7) if day == "next week" else parse_when(f"{day} at 11pm", now).date()
        await self.board.update(task["id"], due=new.isoformat())
        if self.undo is not None:
            await self.undo.record("task_due", f"due date of task: {task['title']}",
                                   {"id": task["id"], "old": task.get("due") or "", "new": new.isoformat()}, source="voice")
        said = day if day in ("today", "tomorrow") else f"{new:%A, %B} {new.day}"
        return f"{str(task['title']).rstrip(' .')} is now due {said}."

    async def _rename_last_task(self, new: str) -> str | None:
        task = max(self.board.list(), key=lambda r: r["id"], default=None)
        if task is None:
            return None
        new = new[:1].upper() + new[1:]
        await self.board.update(task["id"], title=new)
        if self.undo is not None:
            await self.undo.record("task_rename", f"rename of task: {task['title']}",
                                   {"id": task["id"], "old": task["title"], "new": new}, source="voice")
        return f"Renamed to {new.rstrip(' .')}."

    async def _close_task(self, task: dict[str, Any], drop: bool = False) -> str:
        before = {k: task[k] for k in ("id", "state", "question", "default_answer", "blocked_reason")}
        await self.board.update(task["id"], state="parked" if drop else "done")
        if self.undo is not None:
            label = f"task {'removed' if drop else 'done'}: {task['title']}"
            await self.undo.record("task_reopen", label, before, source="voice")
        return f"{'Took off your list' if drop else 'Marked done'}: {str(task['title']).rstrip(' .')}."

    def _plate(self) -> str:
        """Reminders, tasks and open loops dated within a week, soonest first (past-due ones lead)."""
        from datetime import date, datetime

        now = self.clock.now()
        today = now.date()
        last = today + timedelta(days=6)
        items: list[tuple[Any, float, str]] = []  # (day, time of day for ordering, words)
        for r in self.reminders.list():
            due = datetime.fromtimestamp(r["due_at"], now.tzinfo)
            if r.get("kind") != "timer" and due.date() <= last:
                items.append((due.date(), r["due_at"], f"{r['text']}, {_day(due, today)} at {_hm(due)}"))
        dated = [(t["title"], t["due"]) for t in self.board.list()]
        if self.loops is not None:
            dated += [(x["what"], x["due"]) for x in self.loops.list()]
        for title, text in dated:
            try:
                day = date.fromisoformat(str(text)[:10])
            except ValueError:
                continue  # no date: it's on the task list, not on this week
            if day > last:
                continue
            when = f"was due {day:%B} {day.day}" if day < today else \
                f"due {_day(datetime.combine(day, datetime.min.time()), today)}"
            items.append((day, float("inf"), f"{str(title).rstrip(' .')}, {when}"))
        if not items:
            return "Nothing dated in the next week."
        items.sort(key=lambda i: i[:2])
        more = f"; and {len(items) - 5} more" if len(items) > 5 else ""
        return "; ".join(i[2] for i in items[:5]) + more + "."

    async def _save_birthday(self, who: str, said: str) -> str | None:
        """Only for someone on his people list with no birthday yet. Anyone new, or a change, is the model's."""
        name = ALIASES.get(who.lower(), who.removeprefix("my "))
        rows = self.db.query("SELECT id, name, birthday FROM people WHERE name=? COLLATE NOCASE OR relation=? COLLATE NOCASE",
                             (name, name))  # "my mom" is a relation, as _their_birthday reads it
        try:
            day = parse_birthday(said)
        except ValueError:
            return None
        if len(rows) != 1 or rows[0]["birthday"] or self.undo is None:
            return None
        self.db.execute("UPDATE people SET birthday=? WHERE id=?", (day, rows[0]["id"]))
        await self.undo.record("birthday", f"birthday for {rows[0]['name']}", {"id": rows[0]["id"], "day": day},
                               source="voice")
        when = date(2000, int(day[:2]), int(day[3:]))
        return f"Saved: {rows[0]['name']}'s birthday is {when:%B} {when.day}."

    def _their_birthday(self, who: str | None, today: date) -> str | None:
        rows = self.db.query("SELECT name, relation, birthday FROM people WHERE birthday != '' AND name != ? "
                             "COLLATE NOCASE", (self.user_name,))
        if who:
            wanted = ALIASES.get(who.lower(), who.removeprefix("my ")).lower()
            rows = [r for r in rows if wanted in (r["name"].lower(), r["relation"].lower())]
        dated = sorted((day, r["name"]) for r in rows if (day := next_birthday(r["birthday"], today)))
        if not dated:
            return None
        day = dated[0][0]
        names = " and ".join(name for d, name in dated if d == day)
        away = (day - today).days
        whose = f"{names}'s birthday" if " and " not in names else f"the birthdays of {names}"
        if not away:
            return f"Today is {whose}."
        return f"{whose[0].upper()}{whose[1:]}: {day:%A, %B} {day.day}, in {away} day{'s' if away != 1 else ''}."

    def _undo_list(self) -> str:
        rows = self.undo.recent()
        if not rows:
            return "Nothing recent to undo."
        said = [f"{label}, {_span(mins * 60) + ' ago' if mins else 'just now'}" for label, mins in rows]
        return "Newest first: " + "; ".join(said) + '. "Undo" takes back the first.'

    def _task_due(self, words: str) -> str | None:
        """Only when exactly one open task holds those words; anything else goes to the model."""
        if words.lower() in ("next", "last", "first", "latest", "newest", "oldest"):
            return None
        wanted = re.compile(rf"\b{re.escape(words.strip(' .'))}\b", re.I)
        found = [t for t in self.board.list() if wanted.search(t["title"])]
        if len(found) != 1:
            return None
        title, day = found[0]["title"].rstrip(" ."), _iso(found[0]["due"])
        return f"{title} is due {day:%A, %B} {day.day}." if day else f"{title} has no due date."

    def _task_age(self, words: str | None) -> str | None:
        """The day the oldest open task, or the one open task holding those words, was added. Else the model."""
        rows = self.board.list()
        if words:
            wanted = re.compile(rf"\b{re.escape(words.strip(' .'))}\b", re.I)
            rows = [t for t in rows if wanted.search(t["title"])]
            if len(rows) != 1:
                return None
        elif not rows:
            return "No open tasks."
        row = min(rows, key=lambda r: r["id"])
        now = self.clock.now()
        day = datetime.fromtimestamp(row["created_at"], now.tzinfo).date()
        ago = (now.date() - day).days
        said = "today" if not ago else "yesterday" if ago == 1 else f"{day:%A, %B} {day.day}, {ago} days ago"
        return f"{str(row['title']).rstrip(' .')}: added {said}."

    def _window(self, when: str) -> tuple[float, float]:
        midnight = self.clock.now().replace(hour=0, minute=0, second=0, microsecond=0)
        back = {"today": 0, "yesterday": 1, "this week": midnight.weekday()}[when]  # the week starts Monday
        start = (midnight - timedelta(days=back)).timestamp()
        return start, midnight.timestamp() if when == "yesterday" else float("inf")

    def _added(self, when: str) -> str:
        start, end = self._window(when)  # parked ones (an undone add) don't count
        titles = [t["title"] for t in self.board.list(include_done=True) if start <= t["created_at"] < end]
        if not titles:
            return f"No tasks added {when}."
        more = f"; and {len(titles) - 5} more" if len(titles) > 5 else ""
        return f"{len(titles)} added {when}: " + "; ".join(str(t).rstrip(" .") for t in titles[:5]) + more + "."

    def _done(self, when: str) -> str:
        start, end = self._window(when)
        titles = [t["title"] for t in self.board.list("done") if start <= t["updated_at"] < end]
        if self.loops is not None:
            titles += [x["what"] for x in self.loops.list("closed") if start <= (x["closed_at"] or 0) < end]
        if not titles:
            return f"Nothing checked off {when}."
        more = f"; and {len(titles) - 5} more" if len(titles) > 5 else ""
        return f"{len(titles)} done {when}: " + "; ".join(str(t).rstrip(" .") for t in titles[:5]) + more + "."

    def _promised(self) -> str:
        held = [x for x in self.loops.list() if x["direction"] == "i_owe"]
        if not held:
            return "No open promises on your list."
        lines = []
        for x in held[:5]:
            day = _iso(x["due"])
            to = f" to {x['who']}" if x["who"] and x["who"].lower() not in x["what"].lower() else ""
            lines.append(f"{x['what'].rstrip(' .')}{to}" + (f", due {day:%B} {day.day}" if day else ""))
        more = f"; and {len(held) - 5} more" if len(held) > 5 else ""
        return "; ".join(lines) + more + "."

    def _past_due(self) -> str:
        today = self.clock.now().date()
        dated = [(t["title"], t["due"]) for t in self.board.list()]
        if self.loops is not None:
            dated += [(x["what"], x["due"]) for x in self.loops.list()]
        past = sorted((day, str(title).rstrip(" .")) for title, due in dated if (day := _iso(due)) and day < today)
        if not past:
            return "Nothing on your tasks or promises is past its date."
        more = f"; and {len(past) - 5} more" if len(past) > 5 else ""
        return "; ".join(f"{title}, was due {day:%B} {day.day}" for day, title in past[:5]) + more + "."

    def _due(self, when: str) -> str:
        today = self.clock.now().date()
        if when in _WEEKDAYS:  # the next one, today included
            ahead = (_WEEKDAYS.index(when) - today.weekday()) % 7
            first, last, when = ahead, ahead, when.title()
        else:
            first, last = {"today": (0, 0), "tomorrow": (1, 1), "this week": (0, 6)}[when]  # the week: seven days on
        dated = [(t["title"], t["due"]) for t in self.board.list()]
        if self.loops is not None:
            dated += [(x["what"], x["due"]) for x in self.loops.list()]
        found = sorted((day, str(title).rstrip(" .")) for title, due in dated
                       if (day := _iso(due)) and first <= (day - today).days <= last)
        if not found:
            return f"Nothing on your tasks or promises is due {when}."
        more = f"; and {len(found) - 5} more" if len(found) > 5 else ""
        say = (f"{title}, {day:%A}" if when == "this week" else title for day, title in found[:5])
        return f"Due {when}: " + "; ".join(say) + more + "."

    def _next_task(self) -> str:
        rows = self.board.list()  # what needs the user comes first: the pick when nothing is dated
        if not rows:
            return "No open tasks."
        dated = sorted((day, i) for i, r in enumerate(rows) if (day := _iso(r["due"])))
        row = rows[dated[0][1] if dated else 0]
        due = f", due {dated[0][0]:%A, %B} {dated[0][0].day}" if dated else ""
        return f"{str(row['title']).rstrip(' .')}{due}."

    def _task_edge(self, finished: bool = False, oldest: bool = False) -> str:
        """The open task added last or first, or the one finished last."""
        if finished:
            rows = self.board.list("done")
            if not rows:
                return "No finished tasks yet."
            return f"{str(max(rows, key=lambda r: r['updated_at'])['title']).rstrip(' .')}."
        rows = self.board.list()
        if not rows:
            return "No open tasks."
        return f"{str((min if oldest else max)(rows, key=lambda r: r['id'])['title']).rstrip(' .')}."

    def _task_list(self) -> str:
        titles = [str(r["title"]).rstrip(" .") for r in self.board.list()]  # what needs the user comes first
        if not titles:
            return "Nothing on your task list."
        more = f"; and {len(titles) - 3} more" if len(titles) > 3 else ""
        count = f"{len(titles)} task{'s' if len(titles) != 1 else ''}"
        return f"{count}: " + "; ".join(titles[:3]) + more + "."

    # ------------------------------------------------------------------ the house
    async def _lights(self, room: str, on: bool, pct: int | None, text: str = "") -> str:
        if self._mode() == "off":
            return "The house isn't connected yet, so there are no lights to switch."
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        if readback.is_on(self.home):  # Settings: check devices after a command
            return await confirmed.lights(self, room, on, pct, text, state)
        rooms: dict[str, Any] = state.get("rooms") or {}
        bare = re.sub(r"^(?:(?:can|could|would) (?:i|you) )?(?:please )?(?:(?:get|put|have|turn|switch|shut|flip) )?(?:(?:the|my) )?", "", room)
        if bare.replace(" ", "_") in rooms:  # "can I get the hallway light on", "put my bedroom light on"
            room = bare
        key = room.replace(" ", "_")
        if not room.strip() and text and not readback.said_all(text):
            # No room named is never every room, whatever Settings → "Check devices after a command" says: the one
            # room with a light, the room of the screen or station that heard it, else the question "Which room: ...?"
            lit_now = [r for r in await self.home.light_ids() if r in rooms]
            if lit_now:
                pick = readback.pick_light_room(self.home, "", text, rooms, lit_now, confirmed._asked_room())
                if pick.ask:
                    measure.note("house", "unknown")
                    return pick.ask
                room = key = pick.rooms[0]
        if room in _EVERYWHERE or key in ("all", "all_the"):
            targets = list(rooms)
        else:
            targets = [r for r in rooms if r == key or str(rooms[r].get("name", "")).lower() == room
                       or r.replace("_", " ") == room]
            if not targets:
                one = self._room_by_short_name(room, rooms) or self._room_by_light_name(room, rooms)
                if one is None:
                    lit = [r for r in await self.home.light_ids() if r in rooms]
                    if not lit:
                        return f"I don't know a room called {room}."
                    # a room it doesn't know asks back, so the answer is one word (D27-7: "the attic light" ended there)
                    measure.note("house", "unknown")
                    return f"I don't know a room called {room}. Which room: {readback._list(lit)}?"
                targets = [one]
        lit = await self.home.light_ids()
        targets = [r for r in targets if r in lit]
        if not targets:
            every = room in _EVERYWHERE or key in ("all", "all_the")
            return "No lights are set up yet." if every else f"There's no light set up for {room}."
        before = await self.undo.snapshot() if self.undo is not None else None
        silent: list[str] = []
        def as_asked(light: dict[str, Any]) -> bool:
            if not on:
                return light.get("on") is False
            return light.get("on") is True and not light.get("partly") and (
                pct is None or abs(int(light.get("brightness") or 0) - pct) <= 1)
        # read before the command: still sent either way, only the words change
        same = {r for r in targets if as_asked(rooms[r].get("light") or {})}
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
            measure.note("house", "failure")
            return not_responding(silent).strip()
        where = (", ".join(t.replace("_", " ") for t in targets) if len(targets) <= 3 else
                 f"{len(targets)} rooms" if silent else f"all {len(targets)} rooms")
        how = f"at {pct}%" if pct and on else ("on" if on else "off")
        measure.note(outcome="success")
        lead = "Already" if same.issuperset(targets) else "Lights"  # "Already on:" is spoken, not the done tone
        return f"{lead} {how}: {where}.{not_responding(silent)}{self._tail()}"

    async def _doors(self, name: str, broad: bool = False) -> str | None:
        """What the door sensors read. None (the model answers) for a door without a sensor, like the big garage door."""
        doors = (await self.home.get_state()).get("doors") or {}
        if name:
            doors = {k: d for k, d in doors.items()
                     if name in (k.replace("_", " "), str(d.get("name") or "").lower().removesuffix(" door"))}
        if not doors:
            return None
        names = {state: [str(d.get("name") or k) for k, d in doors.items() if d.get("open") is state]
                 for state in (True, False, None)}
        parts = []
        if names[True]:
            parts.append(f"{' and '.join(names[True])} {'is' if len(names[True]) == 1 else 'are'} open.")
        elif names[False] and broad:  # "anything" reaches past the doors, so say which ones were read
            closed = " and ".join(names[False])
            parts.append(f"{closed} {'is' if len(names[False]) == 1 else 'are'} closed; that's all I have a door sensor on.")
        elif names[False]:
            parts.append(f"{names[False][0]} is closed." if len(doors) == 1 else
                         "The doors are closed." if not names[None] else f"{' and '.join(names[False])} closed.")
        if names[None]:
            parts.append(f"I can't read the {' or '.join(n.lower() for n in names[None])} sensor right now.")
        return " ".join(parts)

    async def _locks(self, name: str) -> str | None:
        """What the locks read, by name; never locks or unlocks. None (the model answers) for a door with no lock."""
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        locks = state.get("locks") or {}
        if name:
            locks = {k: d for k, d in locks.items()
                     if name in (k.replace("_", " "), str(d.get("name") or "").lower().removesuffix(" door"))}
        if not locks:
            return None
        parts = []
        for key, lock in locks.items():
            label = str(lock.get("name") or key).lower()
            read = {True: "is locked", False: "is unlocked"}.get(lock.get("locked"))
            parts.append(f"The {label} {read}." if read else f"I can't read the {label} lock right now.")
        return " ".join(parts) + self._tail()

    async def _garage(self) -> str | None:
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        garage = state.get("garage") or {}
        if not garage or garage.get("available") is False:
            return None  # no sensor on it at all
        read = {True: "open", False: "closed"}.get(garage.get("open"))
        return f"The garage door is {read}.{self._tail()}" if read else "I can't read the garage door right now."

    async def _thermostat_read(self) -> str | None:
        """None (the model answers) for no thermostat, or a mode with two set points."""
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        t = state.get("thermostat") or {}
        if not t:
            return None
        if t.get("current_f") is None and t.get("target_f") is None:  # offline reads as no numbers, whatever the mode says
            return "I can't read the thermostat right now."
        if t.get("mode") == "off":
            return f"The thermostat is off.{self._tail()}"
        target = t.get("target_f")
        return f"The thermostat is set to {target:.0f}°.{self._tail()}" if isinstance(target, (int, float)) else None

    def _since_when(self, stamp: Any) -> str | None:
        """"3:12 PM", "3:12 PM yesterday" from Home Assistant's ISO time or the simulator's epoch."""
        if not stamp:
            return None
        now = self.clock.now()
        try:
            moment = (datetime.fromisoformat(stamp) if isinstance(stamp, str)
                      else datetime.fromtimestamp(stamp).astimezone())
        except (ValueError, OSError, OverflowError):
            return None
        moment = moment.astimezone(now.tzinfo)
        ago = (now.date() - moment.date()).days
        day = "" if ago <= 0 else " yesterday" if ago == 1 else f" on {moment:%B} {moment.day}"
        return f"{_hm(moment)}{day}"

    def _when_home(self, arrived: bool, today: bool) -> str:
        state, verb = ("home", "get home") if arrived else ("away", "leave")
        now = self.clock.now()
        for c in reversed(self.presence.changes()):
            if c["state"] != state:
                continue
            if today and datetime.fromtimestamp(c["at"]).astimezone(now.tzinfo).date() != now.date():
                break
            when = self._since_when(c["at"])
            if c["restarted"]:
                return (f"I didn't see you {verb}: it happened while I was off. "
                        f"I first saw you {'home' if arrived else 'gone'} at {when}.")
            return f"I saw you {verb} at {when}."
        return f"I haven't seen you {verb}{' today' if today else ''}."

    async def _why_home(self) -> str:
        """The phone and the house's sensors told apart, then which one decided. An offline sensor is named as offline."""
        p = self.presence
        parts = [f"I have you as {p.state} since {self._since_when(p.since)}." if p.state != "unknown"
                 else "I don't know whether you're home right now."]
        parts.append("I can't see your phone right now." if p.phone == "unknown" else
                     f"Your phone has read {p.phone} since {self._since_when(p.phone_since)}.")
        state = await self.home.get_state() if self.home is not None else {"connected": False}
        if state.get("connected") is False:
            parts.append("The house isn't connected, so I have no motion or door readings.")
        else:
            skip = set(self.still_rooms()) if self.still_rooms is not None else set()
            rooms = {str(r.get("name") or k).lower(): r for k, r in (state.get("rooms") or {}).items() if k not in skip}
            blind = [n for n, r in rooms.items() if r.get("motion_unreadable")]
            read = {n: r for n, r in rooms.items() if n not in blind}
            now = [n for n, r in read.items() if r.get("motion")]
            last = max(((r["last_motion"], n) for n, r in read.items() if r.get("last_motion")), default=None)
            if now:
                parts.append(f"There's motion in the {' and '.join(now)} now.")
            elif last and self._since_when(last[0]):
                parts.append(f"The last motion change was in the {last[1]} at {self._since_when(last[0])}.")
            doors = {str(d.get("name") or k).lower(): d for k, d in (state.get("doors") or {}).items()}
            blind += [n for n, d in doors.items() if d.get("open") is None]
            moved = max(((d["changed_at"], n) for n, d in doors.items()
                         if d.get("open") is not None and d.get("changed_at")), default=None)
            if moved and self._since_when(moved[0]):
                word = "opened" if doors[moved[1]]["open"] else "closed"
                parts.append(f"The last door change: the {moved[1]} {word} at {self._since_when(moved[0])}.")
            parts += [f"The {n} sensor is offline." for n in blind]
        decided = {"bluetooth": "The Bluetooth link to your phone decided it.",
                   "tailscale": "Your phone's network connection decided it.",
                   "house": "The house's sensors decided it, not your phone."}.get(p.via)
        if decided and p.state != "unknown":
            parts.append(decided)
        return " ".join(parts) + self._tail()

    async def _last_motion(self, name: str) -> str | None:
        """What the sensor reads and since when: never "nobody's been there" from a sensor that's offline."""
        found = self._room(await self._rooms(), name)
        if not found or not ("last_motion" in found[1] or "motion" in found[1]):
            return None
        label, room = found
        if room.get("motion_unreadable"):
            return f"I can't read the {label} motion sensor right now."
        since = self._since_when(room.get("last_motion"))
        if not since:
            return None
        state = "seen motion" if room.get("motion") else "read clear"
        return f"The {label} sensor has {state} since {since}.{self._tail()}"

    async def _last_door(self, name: str) -> str | None:
        """None (the model answers) for a door without a sensor."""
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        for key, door in (state.get("doors") or {}).items():
            label = str(door.get("name") or key).lower()
            if name in (key.replace("_", " "), label.removesuffix(" door")):
                since = self._since_when(door.get("changed_at"))
                if door.get("open") is None or not since:
                    return f"I can't read the {label} sensor right now."
                return f"The {label} has read {'open' if door['open'] else 'closed'} since {since}.{self._tail()}"
        return None

    @staticmethod
    def _room_by_short_name(said: str, rooms: dict[str, Any]) -> str | None:
        """"hall" for the hallway, "bath" for the bathroom: one word that is a room's one-word name less its "way" or
        "room", when exactly one room fits (D27-7: "turn on the hall light" said "I don't know a room called hall.").
        A word inside a longer one ("kitchenette", "backroom") is never shortened. Else None."""
        if " " in said or len(said) < 3:
            return None
        found = set()
        for key, room in rooms.items():
            for name in {key, str(room.get("name") or "").lower()} - {""}:
                if " " not in name and "_" not in name and name.startswith(said) and name[len(said):] in ("way", "room"):
                    found.add(key)
        return found.pop() if len(found) == 1 else None

    def _room_by_light_name(self, said: str, rooms: dict[str, Any]) -> str | None:
        """"kitchen ceiling" or "bathroom mirror": a room's name and then more words for its light. The room, when
        exactly one room's name leads the words and that room has a single light, so nothing else can be meant
        (D27-3: "kitchen ceiling light on" said "I don't know a room called kitchen ceiling."). Else None."""
        words = said.split()
        if len(words) < 2:
            return None
        lights = (getattr(self.home, "map", None) or {}).get("rooms") or {}
        found = []
        def names(key: str) -> set[str]:
            return {str(rooms[key].get("name") or "").lower(), key.replace("_", " ")} - {""}

        for key in rooms:
            for name in map(str.split, names(key)):
                if words[:len(name)] == name and len(words) > len(name):
                    found.append((len(name), key))
        if not found:
            return None
        size = max(n for n, _ in found)
        best = sorted({k for n, k in found if n == size})
        if len(best) != 1:
            return None
        rest = words[size:]
        others = {w for key in rooms if key != best[0] for name in names(key) for w in name.split()}
        if {"or", "and", "nor"} & set(rest) or others & set(rest):
            return None  # "porch or the hall": two rooms, not a longer name for one
        light = (lights.get(best[0]) or {}).get("light") if lights else None
        if isinstance(light, list) and len(light) != 1:
            return None  # several lamps in that room: which one is the model's to ask
        return best[0]

    async def _rooms(self) -> dict[str, Any]:
        state = await self.home.get_state()
        if state.get("connected") is False:
            raise HouseOffline(str(state.get("note") or "The house isn't connected."))
        return state.get("rooms") or {}

    @staticmethod
    def _room(rooms: dict[str, Any], name: str) -> tuple[str, dict[str, Any]] | None:
        """(spoken label, room) for a room called by its id, its name, or its name's first word ("garage")."""
        for key, room in rooms.items():
            label = str(room.get("name") or key).lower()
            if name in (key.replace("_", " "), label) or label.startswith(f"{name} "):
                return label, room
        return None

    async def _lights_read(self, name: str, ask: str) -> str | None:
        """What the bulbs read. None (the model answers) for a room with no light, or "the porch camera light"."""
        rooms = {k: r for k, r in (await self._rooms()).items() if r.get("light") and not r.get("no_light")}
        if name not in ("", "any", "any of the"):
            found = self._room(rooms, name)
            if not found:
                return None
            label, light = found[0], found[1]["light"]
            if light.get("unreachable"):
                return f"I can't reach the {label} light right now."
            now = "on" if light.get("on") else "off"
            yes = "Yes" if now == (ask or "on") else "No"
            return f"{yes}, the {label} light is {now}.{self._tail()}"
        if not rooms:
            return None
        named = [(str(r.get("name") or k).lower(), r["light"]) for k, r in rooms.items()]
        lit = [n for n, light in named if light.get("on")]
        lost = [n for n, light in named if light.get("unreachable")]
        if len(lost) == len(named):
            return "I can't reach any lights right now."
        said = f"On: {', '.join(lit)}." if lit else "All the lights I can read are off." if lost else "All the lights are off."
        return said + (f" I can't reach: {', '.join(lost)}." if lost else "") + self._tail()

    async def _room_temp(self, name: str) -> str | None:
        """A room's sensor, or the thermostat for the whole house. None (the model answers) for a place the
        house doesn't have, so "the temperature in the fridge" or a city is never answered with a room."""
        rooms = await self._rooms()
        state = await self.home.get_state()
        if name in ("", "house"):
            now = (state.get("thermostat") or {}).get("current_f")
            if isinstance(now, (int, float)):
                return f"It's {now:.0f}° inside.{self._tail()}"
            read = [f"{r.get('name') or k} {r['temp_f']:.0f}°" for k, r in rooms.items() if "temp_f" in r]
            return f"{', '.join(read)}.{self._tail()}" if read else "I can't read an inside temperature right now."
        found = self._room(rooms, name)
        if not found:
            return None
        label, room = found
        if "temp_f" not in room:
            return f"I can't read a temperature in the {label} right now."
        return f"It's {room['temp_f']:.0f}° in the {label}.{self._tail()}"

    async def _plug(self, name: str, on: bool) -> str | None:
        """Only a name that is a plug in the house answers here; anything else goes on to the brain."""
        if self._mode() == "off":
            return None
        key = re.sub(r" (?:plug|switch|outlet)$", "", name.strip().lower()).replace(" ", "_")
        state = await self.home.get_state()
        if key not in (state.get("switches") or {}):
            return None
        if readback.is_on(self.home):  # Settings: check devices after a command
            return await confirmed.plug(self, key, on, state)
        before = await self.undo.snapshot() if self.undo is not None else None
        already = state["switches"][key].get("on") is on
        await self.home.set_switch(key, on, source="voice")
        if self.undo is not None:
            await self.undo.record_house(f"{key.replace('_', ' ')} plug {'on' if on else 'off'}", before, source="voice")
        measure.note(outcome="success")
        how, plug = "on" if on else "off", key.replace('_', ' ')
        said = f"Already {how}: {plug}." if already else f"{plug.capitalize()} {how}."  # "Already" is spoken, not a tone
        return f"{said}{self._tail()}"


    async def _thermostat(self, deg: int) -> str:
        if self._mode() == "off":
            return "The house isn't connected yet, so there's no thermostat to set."
        if not 50 <= deg <= 85:
            return f"{deg} is outside what I'll set the thermostat to (50 to 85)."
        if readback.is_on(self.home):  # Settings: check devices after a command
            return await confirmed.thermostat(self, deg)
        before = await self.undo.snapshot() if self.undo is not None else None
        await self.home.set_thermostat(target_f=float(deg), source="voice")
        if self.memory is not None:
            self.memory.log_action("thermostat", f"{deg}F", source="voice")
        if self.undo is not None:
            await self.undo.record_house(f"thermostat to {deg}", before, source="voice")
        measure.note(outcome="success")
        return f"Thermostat set to {deg}.{self._tail()}"
