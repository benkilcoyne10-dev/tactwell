"""Lessons about a setting: a number, a time, a day, a unit, an amount, a default or a way of doing something.

"No, rice is 18 minutes" after a rice timer set for 10 becomes one lesson: the situation (a timer labelled rice), the
one setting (minutes), the value (18) and the limits the person stated (only on weekdays, only at night). Next time the
same kind of request leaves that setting open, the value goes in twice over: said beside the request ("for 18
minutes"), so the instant route and the model both see it, and filled into the tool's arguments if the model still
left it out or put its own default there. Whatever the person says now always wins: a request that states its own
value of that kind is left alone.

Everything here is plain code over the tool calls the assistant made; nothing reads mail, documents or web pages.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# the arguments that are settings, and how each is said beside a request
PHRASE = {
    "minutes": "for {v} minutes", "seconds": "for {v} seconds", "brightness": "at {v} percent",
    "color": "{v} light", "target_f": "to {v} degrees", "mode": "on {v}", "sets": "{v} sets", "reps": "{v} reps",
    "weight": "at {v} pounds", "pounds": "{v} pounds", "calories": "{v} calories", "protein_g": "{v} grams of protein",
    "when": "{v}", "repeat": "every {v}", "due": "due {v}", "every_days": "every {v} days", "warn_days": "{v} days ahead",
    "time": "at {v}", "items": "{v}",
}
# what names the thing a call is about: a lesson about the rice timer is not a lesson about the egg timer
IDENTITY = ("room", "name", "label", "exercise", "item", "text", "title", "job")
# the kind of request each tool answers, in the person's words
KIND = {
    "set_timer": r"\btimers?\b|\btime (?:it|the)\b|\bcount ?down\b|\bminutes?\b",
    "set_light": r"\blights?\b|\blamps?\b|\bbright|\bdim\b",
    "set_switch": r"\bon\b|\boff\b|\bplug\b",
    "set_thermostat": r"\bthermostat\b|\bheat(?:ing)?\b|\btemp(?:erature)?\b|\bdegrees?\b|\bwarm(?:er)? (?:it|up)\b|\b(?:a/?c|cool(?:ing)?)\b",
    "set_reminder": r"\bremind",
    "focus": r"\bfocus\b|\bdeep work\b|\bblock\b|\bconcentrat",
    "add_task": r"\btasks?\b|\bto-?do\b|\badd\b|\bput\b",
    "log_set": r"\bsets?\b|\breps?\b|\b\d+ ?(?:x|by) ?\d+\b|\blog\b|\bdid\b|\bdone\b|\bfinished\b|\bjust\b",
    "log_workout": r"\bsets?\b|\breps?\b|\blog\b|\bdid\b|\bran\b|\brode\b",
    "log_food": r"\bate\b|\bhad\b|\blog\b|\bcalories\b|\beating\b|\bbreakfast\b|\blunch\b|\bdinner\b|\bsnack\b",
    "log_weight": r"\bweigh|\bscale\b|\bpounds\b|\blbs?\b",
    "shopping_list": r"\bshopping\b|\blist\b|\bbuy\b|\bgrocer|\bneed\b|\bout of\b|\brun(?:ning)? (?:low|out)\b",
}
_ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen " \
        "eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUM = {**{w: i + 1 for i, w in enumerate(_ONES)}, **{w: 20 + 10 * i for i, w in enumerate(_TENS)},
        **{f"{t}{sep}{o}": 20 + 10 * i + j + 1 for i, t in enumerate(_TENS) for j, o in enumerate(_ONES[:9])
           for sep in (" ", "-")},
        "hundred": 100, "half an hour": 30, "an hour": 60, "a dozen": 12, "a couple": 2}
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?(?: and a half)?\b|\b(?:" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")(?: and a half)?\b", re.I)
LIFT = re.compile(r"\b(?:squats?|bench|press|deadlifts?|rdls?|rows?|curls?|pulldowns?|lunges?|thrusts?|pull-?ups?|chin-?ups?|"
                  r"dips?|cleans?|snatch|presses|fronts|lifts?|reps?|sets?)\b", re.I)
_DAY = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_WHEN = re.compile(rf"\b(?:{_DAY}|(?:mon|tue|wed|thu|fri|sat|sun)\b|today|tonight|tomorrow|morning|afternoon|evening|noon|"
                   r"midnight|weekend|weekday|next week|next month|in \d+|in an? |\d{1,2}(?::\d\d)? ?(?:am|pm)|"
                   r"\d{1,2}:\d\d|o'?clock|half past|quarter (?:past|to))", re.I)
_COLOR = re.compile(r"\b(?:warm|white|daylight|red|blue|purple|green|orange|pink|yellow|cool white)\b", re.I)
_MODE = re.compile(r"\b(?:heat|heating|cool|cooling|auto|a/?c)\b", re.I)
_REPEAT = re.compile(r"\b(?:daily|every|weekly|monthly|each)\b", re.I)
# how the person states each setting now: said, it wins
STATED = {
    "minutes": re.compile(r"\b(?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")(?: and a half)?\s*(?:-?\s*)(?:min|minute|minutes|mins|hours?|hrs?)\b|"
                          r"\b(?:half an hour|an hour)\b", re.I),
    "seconds": re.compile(r"\b\d+\s*(?:s|sec|secs|seconds)\b", re.I),
    "brightness": re.compile(r"\d+\s*(?:%|percent|per cent)|\b(?:full|half|max|dim(?:mest)?|brightest|low)\b", re.I),
    "color": _COLOR, "mode": _MODE, "when": _WHEN, "time": _WHEN, "due": _WHEN, "repeat": _REPEAT,
    "sets": re.compile(r"\b(?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\s*(?:sets?|x)\b|\bsets? of\b|\d+\s*x\s*\d+", re.I),
    "reps": re.compile(r"\b(?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\s*reps?\b|\bof (?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\b|\d+\s*x\s*\d+", re.I),
    "weight": re.compile(r"\b(?:at|with)(?: a)? \d+|\d+\s*(?:lb|lbs|pounds?|kg|kgs|kilos?)\b|\d+\s*x\s*\d+(?:\s*x\s*|\s+)\d+", re.I),  # "3x10x185", not "3x12"
    "pounds": re.compile(r"\d+", re.I),
    "calories": re.compile(r"\d+\s*(?:cal|cals|calories|kcal)\b|\b\d+ and \d+\b", re.I),
    "protein_g": re.compile(r"\d+\s*(?:g|grams)\b|\d+\s*(?:g |grams )?(?:of )?protein\b|\bprotein:? \d+|\b\d+ and \d+\b", re.I),
    "target_f": re.compile(r"\b\d+\b|\b(?:" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\b", re.I),
    "every_days": re.compile(r"\bevery\b", re.I), "warn_days": re.compile(r"\bdays? (?:before|ahead|early)\b", re.I),
    "items": re.compile(r"\b(?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\b", re.I),
}
_NUMWORDS = "|".join(sorted(_NUM, key=len, reverse=True))
_UNITS = re.compile(r"\d+(?:\.\d+)?\s*(?:%|percent|degrees?|°|minutes?|mins?|hours?|hrs?|seconds?|secs?|sets?|reps?|x\b|"
                    r"lbs?|pounds?|kg|kilos?|cal\w*|g\b|grams?|pieces?|eggs?|slices?|cups?|scoops?|cans?|am\b|pm\b)|"
                    r"\b\d+\s*x\s*\d+|\b\d{1,2}:\d\d|\b(?:19|20)\d\d\b", re.I)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday")
_PARTS = {"morning": (5, 12), "afternoon": (12, 17), "evening": (17, 22), "night": (19, 29), "after dark": (18, 30),
          "late": (21, 29)}


def number(text: str) -> float | None:
    m = _NUMBER.search(text)
    if not m:
        return None
    w = m.group(0).lower()
    half = 0.5 if w.endswith(" and a half") else 0.0
    w = w.removesuffix(" and a half")
    return (float(w) if w[0].isdigit() else float(_NUM[w])) + half


def stated(text: str, arg: str) -> bool:
    """The request says this setting itself ("for 25 minutes", "at 50 percent")."""
    rx = STATED.get(arg)
    if rx and rx.search(text or "") or arg == "minutes" and STATED["seconds"].search(text or ""):
        return True
    if arg in PAIRED and STATED[PAIRED[arg]].search(text or ""):
        return True  # "200 calories": the person gave this food's numbers now
    # a bare number fills a setting only where it is the one number that kind of request takes
    # ("rice timer for 12", "porch to 70"), and only when no other unit claims it
    if arg not in LONE_NUMBER:
        return False
    rest = _UNITS.sub(" ", (text or "").lower())
    return bool(re.search(r"\b\d+(?:\.\d+)?\b", rest) or re.search(rf"\b(?:to|for|at) (?:{_NUMWORDS})\b", rest))


PAIRED = {"calories": "protein_g", "protein_g": "calories"}
LONE_NUMBER = ("minutes", "brightness", "target_f")


def phrase(arg: str, value: Any) -> str:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    v = str(value)
    if arg == "repeat":
        v = {"weekdays": "weekday", "weekends": "weekend", "daily": "day", "weekly": "week", "monthly": "month"}.get(v, v)
    return PHRASE.get(arg, f"{arg.replace('_', ' ')} {{v}}").format(v=v)


def limits(correction: str, value_text: str = "") -> dict[str, Any]:
    """The limits the person stated: weekdays, weekends, one day, a part of the day. Words of the value itself
    ("Sunday at 10" for a reminder that goes on Sundays) are the value, not a limit."""
    said, value_text = correction.lower(), value_text.lower()
    out: dict[str, Any] = {}
    if re.search(r"\b(?:on |during the )?weekdays?\b|\bwork ?days?\b|\bmonday (?:to|through|thru) friday\b", said) \
            and "weekday" not in value_text:
        out["days"] = list(_WEEKDAYS)
    elif re.search(r"\b(?:on |at the )?weekends?\b", said) and "weekend" not in value_text:
        out["days"] = ["saturday", "sunday"]
    else:
        days = [d for d in re.findall(rf"\b(?:on |every )?({_DAY})s?\b", said) if d not in value_text]
        if days and re.search(rf"\b(?:on|every|only)\s+(?:{'|'.join(days)})", said):
            out["days"] = sorted(set(days))
    for part in _PARTS:
        if re.search(rf"\b(?:in the |at |after |late at )?{part}s?\b", said) and part not in value_text:
            out["part"] = part
            break
    if (m := _HOUR_LIMIT.search(said)) and m.group(2) not in value_text:
        out["hour"] = [m.group(1).replace("past", "after"), _minutes(m.group(2)), m.group(2)]  # "after 9pm": by the clock
    if m := re.search(r"\b(?:only )?(?:when|if) (?:it'?s |the temp(?:erature)? is )?(below|under|above|over) (\d+)", said):
        out["if"] = f"{m.group(1)} {m.group(2)}"
    elif m := re.search(r"\b(?:when|whenever|if) (?!i (?:only |don'?t |do not |never )?(?:say|mean|ask|give|mention|put)\b)(?:we|i|there|someone|somebody|guests?|they)\b[^.,]*", said):
        out["if"] = m.group(0)  # a condition no clock can check: the lesson is told, never applied blindly
    return out


_CLOCK_AT = r"(?:\d{1,2}(?::\d\d)?\s*[ap]\.?m\b\.?|\d{1,2}:\d\d|noon|midnight)"
_HOUR_LIMIT = re.compile(rf"\b(after|past|before)\s+({_CLOCK_AT})", re.I)


def _minutes(at: str) -> int:
    """"9pm", "21:30", "noon" as minutes after 5 in the morning's day: 1am counts after 11pm."""
    at = at.lower().replace(".", "").strip()
    if at in ("noon", "midnight"):
        h, mins = (12 if at == "noon" else 24), 0
    else:
        m = re.match(r"(\d{1,2})(?::(\d\d))?\s*([ap])?", at)
        h, mins = int(m.group(1)), int(m.group(2) or 0)
        if m.group(3):
            h = h % 12 + (12 if m.group(3) == "p" else 0)
    h = h + 24 if h < 5 else h
    return h * 60 + mins


_PLAIN = set("when whenever if we i i'm we're we've there someone somebody they it it's is are the a an got have has "
              "of to in on at for and or my our".split())


def within(rule: dict[str, Any], now: datetime, text: str = "", loose: bool = False) -> bool:
    """Inside the limits the person stated. A day or part of the day the request names counts before the clock."""
    low = (text or "").lower()
    day = re.search(rf"\b({_DAY})\b", low)
    today = day.group(1) if day else ("saturday" if "weekend" in low else now.strftime("%A").lower())
    if rule.get("days") and today not in rule["days"]:
        return False
    if part := rule.get("part"):
        said = next((p for p in _PARTS if re.search(rf"\b{p}\b", low)), "")
        if said and said != part and not {said, part} <= {"night", "after dark", "late", "evening"}:
            return False
        if not said:
            lo, hi = _PARTS[part]
            hour = now.hour if now.hour >= 5 else now.hour + 24
            if not lo <= hour < hi:
                return False
    if hour := rule.get("hour"):  # the time the request is for, else the clock
        named = re.search(rf"\b(?:at |for )?({_CLOCK_AT})", low)
        at = _minutes(named.group(1)) if named else (now.hour + 24 if now.hour < 5 else now.hour) * 60 + now.minute
        if (at > hour[1]) != (hour[0] == "after"):
            return False
    if cond := rule.get("if"):  # a condition the house can't read: met when the request says it, or the days say it
        if re.fullmatch(r"(?:below|under|above|over) \d+", cond):
            return loose  # a threshold: offered, never used unasked
        said = {w[:5] for w in re.findall(r"[a-z']+", cond)} - {w[:5] for w in _PLAIN}
        return bool(said & {w[:5] for w in re.findall(r"[a-z']+", low)}) or bool(rule.get("days")) or loose
    return True


def kind_of(tool: str, text: str) -> bool:
    rx = KIND.get(tool)
    return bool(rx and re.search(rx, text or "", re.I))


def identity(args: dict[str, Any]) -> dict[str, str]:
    out = {}
    for k in IDENTITY:
        v = args.get(k)
        if isinstance(v, list):
            v = " ".join(str(x) for x in v)
        if v:
            out[k] = str(v).replace("_", " ").lower()
    if "items" in args and not out:
        items = args.get("items") or []
        out["item"] = " ".join(re.sub(r"^\W*(?:\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")\s+(?:\w+ of )?", "", str(i).lower())
                               for i in items)
    return out


def diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The settings that changed from the wrong call to the right one."""
    def same(a: Any, b: Any) -> bool:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) == float(b)
        return str(a or "").strip().lower() == str(b or "").strip().lower()

    out = {k: v for k, v in new.items() if k in PHRASE and k != "items" and v not in (None, "") and not same(old.get(k), v)}
    if "items" in new and identity({"items": old.get("items") or []}) == identity({"items": new["items"]}) \
            and not same(old.get("items"), new.get("items")):
        out["items"] = new["items"]  # "oat milk" then "2 cartons of oat milk": the amount is the setting
    return out


def read_value(correction: str, arg: str) -> Any:
    """The value of one setting as the correction says it, when no corrected call came after it."""
    if arg in ("minutes", "seconds", "brightness", "target_f", "sets", "reps", "weight", "pounds", "calories",
               "protein_g", "every_days", "warn_days"):
        m = STATED[arg].search(correction) if arg in STATED else None
        if arg == "target_f":  # any number counts as stated, so read it as a lone number unless it says degrees
            m = re.search(r"\d+(?:\.\d+)?\s*(?:degrees?|°)", correction, re.I)
        if arg == "pounds":
            m = re.search(r"\d+(?:\.\d+)?\s*(?:lb|lbs|pounds?)\b", correction, re.I) or m
        if not m and arg in LONE_NUMBER and stated(correction, arg):  # "basement is 60"; "72 is off, it's 68": the 68
            rest = _UNITS.sub(" ", correction.lower())
            m = re.search(r"\b(?:is|it'?s|be|to|at|make it|should be|was meant to be|want)\s+(\d+(?:\.\d+)?)\b(?!.*\b(?:is|it'?s|be|to|at)\s+\d)", rest)
            if m:
                return int(float(m.group(1))) if float(m.group(1)).is_integer() else float(m.group(1))
            found = re.findall(r"\b\d+(?:\.\d+)?\b", rest)
            m = re.search(rf"\b{re.escape(found[-1])}\b", rest) if found else _NUMBER.search(correction)
        if not m:
            return None
        if arg == "protein_g" and re.fullmatch(r"\d+ and \d+", m.group(0)):
            return int(m.group(0).split()[-1])  # "140 and 2 grams protein": calories first, then protein
        n = number(m.group(0))
        if n is not None and arg == "minutes" and re.search(r"\b(?:hours?|hrs?)\b|\ban hour\b", m.group(0), re.I) and n < 10:
            n *= 60
        if n is not None and arg == "weight" and re.search(r"kg|kilo", m.group(0), re.I):
            n = round(n * 2.20462)
        return int(n) if n is not None and n.is_integer() else n
    if arg == "color":
        m = _COLOR.search(correction)
        return m.group(0).lower() if m else None
    if arg == "mode":
        m = _MODE.search(correction)
        return {"heating": "heat", "cooling": "cool", "ac": "cool", "a/c": "cool"}.get(m.group(0).lower(), m.group(0).lower()) if m else None
    if arg in ("when", "due", "time"):
        low = correction.lower()
        day = re.search(rf"\b(?:{_DAY}|tomorrow|today|tonight|weekend|next week)\b", low)
        part = re.search(r"\b(?:morning|afternoon|evening|night)\b", low)
        clock = re.search(r"\b\d{1,2}(?::\d\d)? ?(?:am|pm)\b|\b\d{1,2}:\d\d\b|\bnoon\b|\bmidnight\b", low)
        if arg == "due":
            return day.group(0) if day else None
        if arg == "time":
            return clock.group(0) if clock else None
        bits = [day.group(0) if day else "", f"at {clock.group(0)}" if clock else (part.group(0) if part and day else "")]
        return " ".join(b for b in bits if b) or None
    if arg == "items":  # "add 2 bunches of bananas to the list"
        m = re.search(rf"\b((?:\d+|{_NUMWORDS})\s+[a-z][a-z' ]*?)\s*(?:\b(?:to|on|onto) (?:the |my )?(?:shopping |grocery )?list\b|[.,!]|$)",
                      correction.lower())
        return [m.group(1).strip()] if m else None
    if arg == "repeat":
        for word, v in (("weekday", "weekdays"), ("weekend", "weekends"), ("every day", "daily"), ("daily", "daily"),
                        ("every week", "weekly"), ("weekly", "weekly"), ("monthly", "monthly"), ("every month", "monthly")):
            if word in correction.lower():
                return v
    return None


# a selftest of the pure parts: run with python -m basil.memory.settings_lessons
if __name__ == "__main__":
    assert stated("rice timer for 25 minutes", "minutes") and not stated("timer for the rice", "minutes")
    assert read_value("no, rice is eighteen minutes", "minutes") == 18
    assert read_value("it should be at 30 percent", "brightness") == 30
    assert limits("only on weekdays please")["days"] == list(_WEEKDAYS)
    assert "days" not in limits("remind me sunday mornings", "sunday at 10am")
    assert diff({"minutes": 10, "label": "rice"}, {"minutes": 18, "label": "rice"}) == {"minutes": 18}
    assert phrase("repeat", "weekdays") == "every weekday"
    assert read_value("72 in summer is basically off. when i say ac it's 68 cool", "target_f") == 68
    assert "if" not in limits("when I say AC it's 68 cool", "68")
    assert read_value("soft boiled eggs are six and a half minutes", "minutes") == 6.5
    assert read_value("basement is 60. the bulbs buzz", "brightness") == 60
    assert read_value("add 2 bunches of bananas to the list", "items") == ["2 bunches of bananas"]
    assert stated("rice timer for 12", "minutes") and stated("porch to 70", "brightness")
    assert not stated("log leg press at 270", "sets") and stated("log leg press at 270", "weight")
    assert not stated("timer for the 2 eggs", "minutes") and not stated("boil 3 eggs, timer", "minutes")
    assert stated("protein bar, 200 calories 20 protein", "protein_g") and not stated("log a protein bar", "calories")
    assert read_value("no, sunday at 10am", "when") == "sunday at 10am" and read_value("no", "when") is None
    print("ok")
