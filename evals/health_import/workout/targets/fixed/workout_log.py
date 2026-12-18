"""Workout logging by voice: turn a spoken line into workout entries and a sentence to confirm back.
Standard library only.

    python workout_log.py "three sets of ten bench at 185"
    python workout_log.py "ran 5k in 28 minutes" --unit kg
    python workout_log.py "plank 90 seconds and then 3 sets of 12 pull ups"

parse(text, weight_unit="lb") -> {"entries": [...], "confirm": "...", "ask": "..." or None, "ok": bool}

Kinds of entry:
  strength  exercise, sets, reps, weight, unit ("lb"/"kg"), weight_kg
  cardio    activity, km, said_unit, seconds, pace (per km or per mile, as said)
  hold      exercise, seconds, sets
When something needed is missing or a number looks wrong, "ask" holds one short question and "ok" is
False; nothing is guessed. Nothing is saved here: the caller saves after the user says yes.
"""
import argparse
import json
import re
import sys

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

LB_PER_KG = 2.20462
KM = {"km": 1.0, "k": 1.0, "mi": 1.609344, "m": 0.001, "yd": 0.0009144}
MAX = {"sets": 30, "reps": 200, "lb": 1500, "kg": 700, "seconds": 24 * 3600, "km": 300}

ONES = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
        "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
        "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
        "ninety": 90}

# canonical name -> (kind, words heard). Longest phrases are tried first.
EXERCISES = {
    "bench press": ("strength", ["bench press", "bench", "benched", "benching"]),
    "incline bench press": ("strength", ["incline bench press", "incline bench", "incline press"]),
    "squat": ("strength", ["back squats", "back squat", "squats", "squat", "squatted"]),
    "front squat": ("strength", ["front squats", "front squat"]),
    "deadlift": ("strength", ["deadlifts", "deadlift", "dead lifts", "dead lift", "deadlifted"]),
    "romanian deadlift": ("strength", ["romanian deadlifts", "romanian deadlift", "rdls", "rdl"]),
    "overhead press": ("strength", ["overhead press", "military press", "shoulder press", "ohp"]),
    "barbell row": ("strength", ["barbell rows", "barbell row", "bent over rows", "bent over row", "rows"]),
    "pull-up": ("strength", ["pull ups", "pull up", "pullups", "pullup", "pull-ups", "pull-up"]),
    "chin-up": ("strength", ["chin ups", "chin up", "chinups", "chinup", "chin-ups", "chin-up"]),
    "push-up": ("strength", ["push ups", "push up", "pushups", "pushup", "push-ups", "push-up"]),
    "dip": ("strength", ["dips", "dip"]),
    "curl": ("strength", ["bicep curls", "bicep curl", "biceps curls", "curls", "curl"]),
    "lunge": ("strength", ["lunges", "lunge"]),
    "sit-up": ("strength", ["sit ups", "sit up", "situps", "situp", "sit-ups"]),
    "kettlebell swing": ("strength", ["kettlebell swings", "kettlebell swing", "kb swings", "swings"]),
    "plank": ("hold", ["side planks", "side plank", "planks", "plank", "planked"]),
    "wall sit": ("hold", ["wall sits", "wall sit"]),
    "dead hang": ("hold", ["dead hangs", "dead hang", "hang"]),
    "run": ("cardio", ["ran", "run", "running", "jogged", "jog", "jogging"]),
    "walk": ("cardio", ["walked", "walk", "walking"]),
    "hike": ("cardio", ["hiked", "hike", "hiking"]),
    "bike": ("cardio", ["biked", "bike", "biking", "cycled", "cycling", "rode", "ride", "spin"]),
    "row": ("cardio", ["rowed", "rowing", "erg"]),
    "swim": ("cardio", ["swam", "swim", "swimming"]),
}
NEEDS_WEIGHT = {"bench press", "incline bench press", "squat", "front squat", "deadlift", "romanian deadlift",
                "overhead press", "barbell row", "curl", "kettlebell swing"}
SIDE = {"side plank", "side planks"}
PLURAL = {"squat": "squats", "front squat": "front squats", "deadlift": "deadlifts",
          "romanian deadlift": "romanian deadlifts", "barbell row": "barbell rows", "pull-up": "pull-ups",
          "chin-up": "chin-ups", "push-up": "push-ups", "dip": "dips", "curl": "curls", "lunge": "lunges",
          "sit-up": "sit-ups", "kettlebell swing": "kettlebell swings"}
SPOKEN = {"plank": "plank", "wall sit": "wall sit", "dead hang": "dead hang", "run": "run", "walk": "walk",
          "bike": "bike ride", "row": "row", "swim": "swim", "hike": "hike"}


# ------------------------------------------------------------------ words to numbers

def words_to_numbers(text):
    """'three sets of ten at one eighty five' -> '3 sets of 10 at 185'. Leaves other words alone."""
    t = text.lower()
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)
    t = re.sub(r"\ba (half|quarter)\b", r"\1", t)
    toks = re.findall(r"\d+:\d\d(?::\d\d)?|\d+(?:\.\d+)?|[a-z]+(?:-[a-z]+)*|[^\sa-z\d]", t)
    toks = [x for tok in toks for x in (tok.split("-") if tok.count("-") == 1 and
                                        all(p in ONES or p in TENS for p in tok.split("-")) else [tok])]
    out, i = [], 0

    def small(j):
        """number 0-99 spoken at toks[j]: (value, next index) or None."""
        if j >= len(toks):
            return None
        w = toks[j]
        if w in TENS:
            if j + 1 < len(toks) and toks[j + 1] in ONES and 0 < ONES[toks[j + 1]] < 10:
                return TENS[w] + ONES[toks[j + 1]], j + 2
            return TENS[w], j + 1
        if w in ONES:
            return ONES[w], j + 1
        return None

    while i < len(toks):
        w = toks[i]
        if w in ("a", "an") and i + 1 < len(toks) and toks[i + 1] in ("hundred", "thousand"):
            w, toks[i] = "one", "one"
        s = small(i)
        if s is None:
            out.append(w)
            i += 1
            continue
        val, j = s
        if j < len(toks) and toks[j] == "hundred":          # "one hundred (and) eighty five"
            val *= 100
            j += 1
            k = j + 1 if j < len(toks) and toks[j] == "and" else j
            r = small(k)
            if r:
                val += r[0]
                j = r[1]
        elif j < len(toks) and toks[j] == "thousand":
            val *= 1000
            j += 1
            k = j + 1 if j < len(toks) and toks[j] == "and" else j
            r = small(k)
            if r and j < len(toks) and toks[k:k + 1] and toks[k] not in ("meters", "metres", "m"):
                val += r[0]
                j = r[1]
        elif 1 <= val <= 9 and toks[i] in ONES:            # "one eighty five" -> 185, "two twenty five" -> 225
            r = small(j)
            if r and r[0] >= 10 and toks[j] in TENS or (r and toks[j] in ONES and r[0] >= 10):
                val = val * 100 + r[0]
                j = r[1]
            elif j < len(toks) and toks[j] == "oh" and small(j + 1):
                val = val * 100 + small(j + 1)[0]
                j = small(j + 1)[1]
        if j < len(toks) and toks[j] == "and" and j + 1 < len(toks) and toks[j + 1] in ("half", "quarter"):
            val += 0.5 if toks[j + 1] == "half" else 0.25
            j += 2
        elif j < len(toks) and toks[j] == "point" and small(j + 1):
            val = float("%s.%s" % (val, small(j + 1)[0]))
            j = small(j + 1)[1]
        out.append(_fmt(val))
        i = j
    text = " ".join(out)
    return re.sub(r"\s+([,.;?])", r"\1", text)


def _fmt(v):
    return str(int(v)) if float(v).is_integer() else str(v)


# ------------------------------------------------------------------ durations and distances

DUR_UNIT = r"(?P<u>hours?|hrs?|h|minutes?|mins?|seconds?|secs?|s)\b"


def seconds_in(text):
    """Total seconds said in text, or None. '28 minutes', '28:30', '1:05:30', '1 minute 30', 'hour and a half',
    'half an hour', '90 seconds', '1 hour 5 minutes'."""
    t = " " + text + " "
    m = re.search(r"\b(\d+):(\d\d):(\d\d)\b", t)
    if m:
        if int(m.group(2)) >= 60 or int(m.group(3)) >= 60:  # FUZZ FIX 4: 1:75:00 isn't a time
            return 0
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    m = re.search(r"\b(\d+):(\d\d)\b", t)
    if m:
        if int(m.group(2)) >= 60:  # FUZZ FIX 4: 9:99 isn't a time; 0 makes the caller ask again
            return 0
        return int(m.group(1)) * 60 + int(m.group(2))
    if re.search(r"\bhalf (an )?hour\b", t):
        return 1800
    if re.search(r"\b(an|1|one) hour and (a )?half\b|\b1\.5 hours?\b", t):
        return 5400
    if re.search(r"\b(a|1) minute and (a )?half\b|\b1\.5 minutes?\b", t):
        return 90
    t = re.sub(r"\ban hour\b", "1 hour", t)
    t = re.sub(r"\ba minute\b", "1 minute", t)
    total, found = 0.0, False
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*" + DUR_UNIT, t):
        n, u = float(m.group(1)), m.group("u")
        total += n * (3600 if u[0] == "h" else 60 if u.startswith("m") else 1)
        found = True
    if found:
        m = re.search(r"\b(\d+)\s*(?:minutes?|mins?)\s+(?:and\s+)?(\d+)\s*(?:$|[^\d\s:a-z]|\s(?!seconds?|secs?|s\b)[a-z])",
                      t + "x")
        if m and not re.search(r"\b%s\s*(?:seconds?|secs?|s)\b" % m.group(2), t):
            total += int(m.group(2))          # "1 minute 30" means 1:30
        return int(round(total))
    return None


def distance_in(text):
    """(km, said_unit) or None. '5k', '5 km', '3.1 miles', '400 m', '2000 meters', 'a mile', 'half marathon'."""
    t = " " + text + " "
    if re.search(r"\bhalf marathon\b", t):
        return 21.0975, "km"
    if re.search(r"\bmarathon\b", t):
        return 42.195, "km"
    t = re.sub(r"\ba (mile|kilometer|kilometre|k)\b", r"1 \1", t)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|km|kms|kilometers?|kilometres?|mi|miles?|m|meters?|metres?|yards?|yds?)\b", t)
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2)
    unit = ("km" if u.startswith("k") else "mi" if u.startswith("mi") else "yd" if u.startswith("y") else "m")
    return n * KM[unit], unit


def weight_in(text, default_unit):
    """(weight, unit, said) or None. 'at 185', '185 pounds', '80 kilos', 'with 60 kg', '135 lbs'."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(pounds?|lbs?|kilos?|kilograms?|kgs?)\b", text)
    if m:
        unit = "kg" if m.group(2).startswith("k") else "lb"
        return float(m.group(1)), unit, True
    m = re.search(r"\b(?:at|with|using)\s+(\d+(?:\.\d+)?)\b(?!\s*(?:sets?|reps?|times|x\b|minutes?|seconds?))", text)
    if m:
        return float(m.group(1)), default_unit, False
    m = re.search(r"\b(\d+(?:\.\d+)?)\s+for\s+\d+\b", text)        # "bench 185 for 5"
    if m:
        return float(m.group(1)), default_unit, False
    return None


def sets_reps_in(text):
    """(sets, reps) or None. '3 sets of 10', '3x10', '3 by 10', '5 sets of 5', '10 reps', '185 for 5',
    '3 sets 8 reps', 'ten pushups', '4 sets of 12 and 10 ...' (first reps)."""
    m = re.search(r"\b(\d+)\s*sets?\s*(?:of\s*)?(\d+)(?:\s*reps?)?\b", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(\d+)\s*(?:x|by|times)\s*(\d+)\b", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(\d+)\s*reps?\s*(?:for|x|times)\s*(\d+)\s*sets?\b", text)
    if m:
        return int(m.group(2)), int(m.group(1))
    m = re.search(r"\b(\d+)\s*sets?\b", text)
    if m:
        return int(m.group(1)), None
    m = re.search(r"\bfor\s+(\d+)(?:\s*reps?)?\b(?!\s*(?:minutes?|seconds?|mins?|secs?))", text)
    if m:
        return 1, int(m.group(1))
    m = re.search(r"\b(\d+)\s*reps?\b", text)
    if m:
        return 1, int(m.group(1))
    return None


def find_exercise(text):
    """(canonical, kind, heard) for the longest known phrase in text, or None."""
    best = None
    for name, (kind, heard) in EXERCISES.items():
        for h in heard:
            m = re.search(r"\b" + re.escape(h) + r"\b", text)
            if m and (best is None or len(h) > len(best[2])):
                best = (name, kind, h)
    return best


# ------------------------------------------------------------------ one entry

def parse_one(text, weight_unit="lb"):
    """One entry from one clause. Returns (entry or None, question or None)."""
    t = text.strip(" .,;!?")
    ex = find_exercise(t)
    if not ex:
        if distance_in(t) and seconds_in(t):
            ex = ("run", "cardio", "")      # "5k in 28 minutes" with no verb: a run
        else:
            name = _unknown_name(t)
            if not name or not sets_reps_in(t):
                return None, "I didn't catch the exercise in \"%s\". What was it?" % text.strip(" .,;!?")
            return _strength(t, name, weight_unit, known=False)
    name, kind, heard = ex
    if kind == "cardio":
        return _cardio(t, name)
    if kind == "hold":
        return _hold(t, name, heard)
    return _strength(t, name, weight_unit)


def _unknown_name(t):
    """For a line with sets/reps but no known exercise: the words left once numbers and units are gone."""
    rest = re.sub(r"\b\d+(?:\.\d+)?\b|\b(sets?|of|reps?|x|by|times|at|with|for|pounds?|lbs?|kilos?|kgs?|kilograms?|"
                  r"i|did|do|just|then|and|a|an|the|some|my|on|today)\b", " ", t)
    rest = re.sub(r"[^a-z' -]", " ", rest)
    return re.sub(r"\s+", " ", rest).strip()


def _strength(t, name, weight_unit, known=True):
    sr = sets_reps_in(t)
    w = weight_in(t, weight_unit)
    if not sr and not w:
        m = re.match(r"^(\d+)\s+(?!pounds?|lbs?|kilos?|kgs?)[a-z]", t)
        if m:
            sr = (1, int(m.group(1)))       # "20 pushups"
    if not sr:
        return None, "How many sets and reps of %s?" % PLURAL.get(name, name)
    sets, reps = sr
    if reps is None:
        return None, "How many reps per set of %s?" % PLURAL.get(name, name)
    if not 1 <= sets <= MAX["sets"] or not 1 <= reps <= MAX["reps"]:
        return None, "%d sets of %d %s sounds off. Can you say that again?" % (sets, reps, PLURAL.get(name, name))
    entry = {"kind": "strength", "exercise": name, "sets": sets, "reps": reps, "weight": None, "unit": None,
             "weight_kg": None, "new_exercise": not known}
    if w:
        weight, unit, said = w
        if weight <= 0 or weight > MAX[unit]:
            return None, "%s %s sounds off for %s. What weight was it?" % (_fmt(weight), _unit_word(unit, weight),
                                                                          PLURAL.get(name, name))
        entry.update(weight=weight if not float(weight).is_integer() else int(weight), unit=unit,
                     weight_kg=round(weight / LB_PER_KG, 1) if unit == "lb" else weight)
    elif name in NEEDS_WEIGHT and not re.search(r"\b(bodyweight|body weight|no weight|empty bar|just the bar)\b", t):
        return None, "What weight for %s?" % PLURAL.get(name, name)
    return entry, None


def _cardio(t, name):
    dist = distance_in(t)
    secs = seconds_in(t)
    if not dist and not secs:
        return None, "How far or how long was the %s?" % SPOKEN[name]
    entry = {"kind": "cardio", "activity": name, "km": None, "said_unit": None, "seconds": secs, "pace": None}
    if dist:
        km, unit = dist
        if not 0 < km <= MAX["km"]:
            return None, "That distance sounds off. How far was the %s?" % SPOKEN[name]
        entry.update(km=round(km, 3), said_unit=unit)
    if secs is not None and not 0 < secs <= MAX["seconds"]:
        return None, "That time sounds off. How long was the %s?" % SPOKEN[name]
    if dist and secs:
        per = 1.609344 if dist[1] == "mi" else 1.0
        pace = secs / (dist[0] / per)
        entry["pace"] = {"seconds": int(round(pace)), "per": "mile" if per > 1 else "km"}
        if name == "swim":
            entry["pace"] = {"seconds": int(round(secs / (dist[0] * 10))), "per": "100 m"}
        elif name == "row":
            entry["pace"] = {"seconds": int(round(secs / (dist[0] * 2))), "per": "500 m"}
        fastest = {"run": 150, "walk": 300, "hike": 300, "bike": 50, "row": 140, "swim": 450}[name] * per
        if pace < fastest:
            return None, "%s in %s is faster than I'd expect. Is that right, or was it a different distance?" % (
                _dist_words(entry), _secs_words(secs))
    return entry, None


def _hold(t, name, heard):
    secs = seconds_in(t)
    if secs is None:
        m = re.search(r"\b(?:for\s+)?(\d+)\b(?!\s*(?:sets?|x|times))", t)
        if m and int(m.group(1)) <= 600 and not re.search(r"\bsets?\b", t[m.end():m.end() + 6]):
            secs = int(m.group(1))       # "plank 90": seconds is the only sensible unit
    if secs is None:
        return None, "How long did you hold the %s?" % (heard if heard in SIDE else name)
    if not 0 < secs <= 3600:
        return None, "That time sounds off. How long was the %s?" % name
    sets = 1
    m = re.search(r"\b(\d+)\s*(?:sets?|times|x)\b", t)
    if m and int(m.group(1)) <= MAX["sets"]:
        sets = int(m.group(1))
    label = "side plank" if heard in SIDE else name
    return {"kind": "hold", "exercise": label, "seconds": secs, "sets": sets}, None


# ------------------------------------------------------------------ sentences

def _unit_word(unit, n):
    word = {"lb": "pound", "kg": "kilo"}[unit]
    return word if n == 1 else word + "s"


def _secs_words(s):
    h, rest = divmod(int(s), 3600)
    m, sec = divmod(rest, 60)
    parts = []
    if h:
        parts.append("%d hour%s" % (h, "" if h == 1 else "s"))
    if m:
        parts.append("%d minute%s" % (m, "" if m == 1 else "s"))
    if sec or not parts:
        parts.append("%d second%s" % (sec, "" if sec == 1 else "s"))
    return " ".join(parts)


def _dist_words(e, before_noun=False):
    """'5 km', '3.1 miles', '2,000 meters'; before a noun: '5 km', '3.1-mile', '2,000-meter'."""
    unit = e["said_unit"]
    n = round(e["km"] / KM[unit], 2)
    num = "{:,}".format(int(n)) if float(n).is_integer() else _fmt(n)
    if unit == "km":
        return "%s km" % num
    word = {"mi": "mile", "m": "meter", "yd": "yard"}[unit]
    if before_noun:
        return "%s-%s" % (num, word)
    return "%s %s%s" % (num, word, "" if n == 1 else "s")


def _a(phrase):
    """'an' before numbers said with a vowel sound: 8, 11, 18, 80-89, 800..."""
    num = re.match(r"[\d,]+", phrase)
    n = num.group(0).replace(",", "") if num else ""
    return "an" if n.startswith("8") or n in ("11", "18") or (len(n) in (5, 6) and n[:2] in ("11", "18")) else "a"


def describe(e):
    """One entry in words, as said back to the user."""
    if e["kind"] == "strength":
        name = e["exercise"] if e["reps"] == 1 else PLURAL.get(e["exercise"], e["exercise"])
        s = "%d set%s of %d %s" % (e["sets"], "" if e["sets"] == 1 else "s", e["reps"], name)
        if e["weight"] is not None:
            s += " at %s %s" % (_fmt(e["weight"]), _unit_word(e["unit"], e["weight"]))
        return s
    if e["kind"] == "hold":
        s = "%s for %s" % (e["exercise"], _secs_words(e["seconds"]))
        return s + (", %d times" % e["sets"] if e["sets"] > 1 else "")
    word = SPOKEN[e["activity"]]
    if e["km"] is not None and e["seconds"]:
        p = e["pace"]
        m, s = divmod(p["seconds"], 60)
        d = _dist_words(e, True)
        return "%s %s %s in %s (%d:%02d per %s)" % (_a(d), d, word, _secs_words(e["seconds"]), m, s, p["per"])
    if e["km"] is not None:
        d = _dist_words(e, True)
        return "%s %s %s" % (_a(d), d, word)
    return "a %s %s" % (_secs_words(e["seconds"]).replace("minutes", "minute").replace("hours", "hour")
                        .replace("seconds", "second"), word)


def confirm(entries):
    if not entries:
        return ""
    parts = [describe(e) for e in entries]
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    new = [e["exercise"] for e in entries if e.get("new_exercise")]
    extra = " (I haven't logged %s before)" % new[0] if len(new) == 1 else ""
    return "Got it: %s%s. Save %s?" % (text, extra, "it" if len(entries) == 1 else "all %d" % len(entries)
                                         if len(entries) > 2 else "both")


SPLIT = re.compile(r"\s*(?:,?\s*\band then\b|,?\s*\bthen\b|;|,?\s*\bplus\b|,?\s*\band also\b|,\s*and\b|\.\s+)\s*")


def clauses(text):
    """Split a line into one clause per exercise. 'and' alone splits only before a new exercise or verb."""
    parts = [q for p in SPLIT.split(text) if p and p.strip() for q in re.split(r",\s*", p) if q.strip()]
    out = []
    for p in parts:
        bits = re.split(r"\s+and\s+(?=(?:\d|ran|did|walked|biked|rowed|swam|plank|did)\b)", p)
        for b in bits:
            if out and not find_exercise(b) and not sets_reps_in(b) and not distance_in(b) and seconds_in(b) is None:
                out[-1] += " and " + b
            else:
                out.append(b)
    return out


def parse(text, weight_unit="lb"):
    if weight_unit not in ("lb", "kg"):
        raise ValueError("weight_unit must be lb or kg")
    t = words_to_numbers(text or "")
    t = re.sub(r"\b(i|we)\s+(did|do|just did|got|finished)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return {"ok": False, "entries": [], "confirm": "", "ask": "What workout should I log?"}
    entries, asks = [], []
    for c in clauses(t):
        e, q = parse_one(c, weight_unit)
        if e:
            entries.append(e)
        if q:
            asks.append(q)
    ask = asks[0] if asks else None
    return {"ok": bool(entries) and not asks, "entries": entries, "confirm": confirm(entries) if not asks else "",
            "ask": ask}


def to_row(entry, date, start=""):
    """The shape the existing workouts table takes (date, start, kind, duration_min, avg_hr, calories, source).
    Sets, reps and weight have no column there: see README."""
    kind = {"strength": "Strength Training", "hold": "Core"}.get(entry["kind"]) or SPOKEN[entry["activity"]].title()
    secs = entry.get("seconds")
    if entry["kind"] == "hold" and secs:
        secs *= entry["sets"]
    return {"date": date, "start": start, "kind": kind, "duration_min": round(secs / 60, 1) if secs else None,
            "avg_hr": None, "calories": None, "source": "voice"}


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + ": log a workout from a spoken line")
    p.add_argument("text", nargs="+")
    p.add_argument("--unit", choices=["lb", "kg"], default="lb", help="weight unit when none is said")
    a = p.parse_args(argv)
    r = parse(" ".join(a.text), a.unit)
    print(json.dumps(r, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
