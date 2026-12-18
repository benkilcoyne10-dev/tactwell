"""Barbell math, answered in code: plates per side, the total on a loaded bar, a one-rep max estimate,
a percent of a max, and the total weight moved in sets and reps.

Pounds only, with a 45 lb bar. A question that says kilos is left to the model.
"""
from __future__ import annotations

import re
from typing import Any

from .strengthtargets import e1rm

BAR = 45
PLATES = (45, 35, 25, 10, 5, 2.5)
_COUNT = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUNT_WORD = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}

_NUM = r"(\d+(?:\.\d+)?)"
_LB = r"(?: ?(?:lbs?|pounds))?"
_PLATES = re.compile(rf"(?:(?:what|which) plates(?: do i need)?(?: for| to (?:load|make|get))|plates for"
                     rf"|how do i load(?: the bar to)?|load the bar to) {_NUM}{_LB}(?: on the bar)?"
                     rf"|what(?:'s| is) (\d+(?:\.\d+)?){_LB} in plates")
_SIDE = re.compile(r"(?:how much is|what(?:'s| is)) (.+?) (?:on (?:each|either|a) side|(?:a|per) side|each side)")
_MAX = re.compile(rf"(?:(?:what(?:'s| is) )?(?:my )?(?:estimated )?(?:one[ -]rep|1[ -]?rep) max (?:for|from|at|if i (?:do|did|hit)) )"
                  rf"{_NUM}{_LB} (?:for|times|by|x) (\d+)(?: reps?)?")
_OF_MAX = re.compile(rf"(?:what(?:'s| is) )?{_NUM} ?(?:%|percent) of (?:my |a )?"
                     rf"(?:{_NUM}(?: ?(?:lbs?|pounds?))? (?:one[ -]rep |1[ -]?rep )?max|(?:one[ -]rep |1[ -]?rep )?max of {_NUM}{_LB})")
_VOLUME = re.compile(rf"(?:what(?:'s| is)|how much is) (?:(?:my |the )?(?:total )?(?:volume|tonnage) (?:for|on|of) )?"
                     rf"(\d{{1,2}}) sets (?:of )?(\d{{1,3}})(?: reps)? (?:at|with) {_NUM}{_LB}(?: (?:in )?total)?")


def _g(x: float) -> str:
    return f"{x:g}"


def _plates(total: float) -> str:
    if total < BAR:
        return f"That's under the {BAR} pound bar."
    if total == BAR:
        return f"That's the empty {BAR} pound bar."
    side, used = (total - BAR) / 2, []
    for p in PLATES:
        n = int(side // p)
        if n:
            used.append(f"{_COUNT_WORD.get(n, n)} {_g(p)}{'s' if n > 1 else ''}" if n > 1 else f"a {_g(p)}")
            side -= n * p
    if side:
        low = total - 2 * side
        return f"{_g(total)} won't load evenly. {_g(low)} is the closest under it, {_g(low + 5)} the next one up."
    each = used[0] if len(used) == 1 else ", ".join(used[:-1]) + " and " + used[-1]
    return f"{_g(total)} is the bar with {each} on each side."


def _side_total(spec: str) -> float | None:
    """ "two 45s and a 25" -> the bar's total; None when any part is not a plate."""
    total = 0.0
    for part in re.split(r",? and |, | plus ", spec):
        m = re.fullmatch(r"(?:(\d|a|an|one|two|three|four|five|six) )?(45|35|25|10|5|2\.5)(?:'?s)?(?: ?pound(?: plate)?s?| plates?)?",
                         part)
        if not m:
            return None
        n = m.group(1)
        total += (int(n) if n and n.isdigit() else _COUNT.get(n or "a", 1)) * float(m.group(2))
    return BAR + 2 * total


async def instant(t: str, person: bool) -> tuple[str, str] | None:
    """An Instant extra: read-only."""
    q = " ".join(t.lower().split()).strip(" ,.!?")
    if m := _PLATES.fullmatch(q):
        return _plates(float(m.group(1) or m.group(2))), "barbell"
    if (m := _SIDE.fullmatch(q)) and (total := _side_total(m.group(1))) is not None:
        return f"With the {BAR} pound bar that's {_g(total)} pounds.", "barbell"
    if m := _MAX.fullmatch(q):
        w, reps = float(m.group(1)), int(m.group(2))
        if not 1 <= reps <= 12 or w <= 0:
            return "I only estimate a max from 1 to 12 reps.", "barbell"
        return f"{_g(w)} for {reps} works out to about {round(e1rm(w, reps))} pounds for one.", "barbell"
    if m := _OF_MAX.fullmatch(q):
        exact = float(m.group(1)) * float(m.group(2) or m.group(3)) / 100
        near = 5 * int(exact / 5 + 0.5)
        tail = "" if near == exact else f" Closest to load is {near}."
        return f"That's {_g(round(exact, 2))} pounds.{tail}", "barbell"
    if m := _VOLUME.fullmatch(q):
        sets, reps, w = int(m.group(1)), int(m.group(2)), float(m.group(3))
        total = sets * reps * w
        return f"That's {total:,.0f} pounds over {sets * reps} reps.", "barbell"
    return None
