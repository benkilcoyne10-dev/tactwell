"""Running pace math, answered in code. Paces are per mile."""
from __future__ import annotations

import re

_MILES = {"mile": 1.0, "5k": 3.10686, "10k": 6.21371, "half marathon": 13.1094, "half": 13.1094, "marathon": 26.2188}
_DIST = r"(?P<dist>\d+(?:\.\d+)? (?:miles?|k|kilometers?)|(?:a )?(?:mile|5k|10k|half marathon|half|marathon))"
_PACE = r"(?:an? )?(?P<m>\d{1,2})(?::(?P<s>[0-5]\d))?(?: minute| min)?[ -](?:pace|miles?)(?: pace)?"
_TIME = r"(?:an? )?(?:(?P<h>\d) hours?(?: (?:and )?)?)?(?:(?P<min>\d{1,3})(?::(?P<sec>[0-5]\d))?(?:[ -]minutes?)?)?"

_PACE_FOR = re.compile(rf"(?:what(?:'s| is) (?:the |my )?pace (?:is|for) |what pace (?:is|for|do i need for) ){_TIME} {_DIST}")
_HOW_LONG = (re.compile(rf"how long (?:is|will|would|does) {_DIST} (?:take )?at {_PACE}"),
             re.compile(rf"what(?:'s| is) {_PACE} (?:for|over) {_DIST}"))
_MPH = re.compile(r"what(?: pace is|(?:'s| is)) (?P<mph>\d{1,2}(?:\.\d+)?) (?:mph|miles (?:per|an) hour)(?: (?:as a |in )?pace)?")
_KILOS = re.compile(r"(?:what(?:'s| is) )?(?P<lb>\d+(?:\.\d+)?) (?:in|to) (?:kilos|kgs?|kilograms)")
# a pace the other way, and laps of a standard 400 meter track (0.248548 miles)
_IN_MPH = re.compile(rf"(?:how fast is|what(?:'s| is)) {_PACE} in (?:mph|miles (?:per|an) hour)")
_LAPS = re.compile(rf"how many laps (?:is|are|in|make) {_DIST}(?: (?:on|around) (?:a|the) (?:400 ?(?:m|meter) )?track)?")
_LAP_MILES = 0.248548


# "what's 5k split pace for 20 minutes", "what's a 20 minute 5k pace"
_SPLIT_PACE = (re.compile(rf"what(?:'s| is) (?:my |the |a )?{_DIST} (?:split )?pace (?:for|in) {_TIME}"),
               re.compile(rf"what(?:'s| is) an? {_TIME} {_DIST} pace"))


def _clock(seconds: float) -> str:
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _miles(dist: str) -> float:
    dist = dist.removeprefix("a ")
    if dist in _MILES:
        return _MILES[dist]
    n, unit = dist.split()
    return float(n) * (1.0 if unit.startswith("mile") else 0.621371)


async def instant(t: str, person: bool) -> tuple[str, str] | None:
    """An Instant extra: read-only."""
    q = " ".join(t.lower().split()).strip(" ,.!?")
    if (m := _PACE_FOR.fullmatch(q)) and (m["h"] or m["min"]):
        total = int(m["h"] or 0) * 3600 + int(m["min"] or 0) * 60 + int(m["sec"] or 0)
        miles = _miles(m["dist"])
        if total and miles:
            return f"That's {_clock(total / miles)} a mile.", "pace"
    for rx in _SPLIT_PACE:
        if (m := rx.fullmatch(q)) and (m["h"] or m["min"]):
            total = int(m["h"] or 0) * 3600 + int(m["min"] or 0) * 60 + int(m["sec"] or 0)
            if total:
                return f"That's {_clock(total / _miles(m['dist']))} a mile.", "pace"
    for rx in _HOW_LONG:
        if m := rx.fullmatch(q):
            each = int(m["m"]) * 60 + int(m["s"] or 0)
            return f"That's {_clock(each * _miles(m['dist']))} at {_clock(each)} a mile.", "pace"
    if (m := _MPH.fullmatch(q)) and float(m["mph"]) > 0:
        return f"{m['mph']} miles an hour is {_clock(3600 / float(m['mph']))} a mile.", "pace"
    if (m := _IN_MPH.fullmatch(q)) and (each := int(m["m"]) * 60 + int(m["s"] or 0)):
        return f"At {_clock(each)} a mile that's {round(3600 / each, 1):g} miles an hour.", "pace"
    if m := _LAPS.fullmatch(q):
        laps = _miles(m["dist"]) / _LAP_MILES
        whole = round(laps)
        said = f"{whole}" if abs(laps - whole) < 0.01 else f"about {round(laps, 1):g}"
        return f"That's {said} laps of a 400 meter track.", "pace"
    if m := _KILOS.fullmatch(q):
        return f"{float(m['lb']):g} pounds is about {float(m['lb']) * 0.45359237:.1f} kilos.", "pace"
    return None
