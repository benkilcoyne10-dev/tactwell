"""Match a spoken device name to Home Assistant friendly names. Standard library only.

    from devicematch import match
    r = match("kitchen lights", entities, domain="light", room=None)
    r["result"]   # "one" (act), "several" (ask which), "none" (say so), or "confirm" (see below)
    r["matches"]  # entity ids, best first
    r["say"]      # a plain sentence for the assistant to speak when it is not "one"

entities: list of {"entity_id": "light.kitchen_1", "name": "Kitchen Light 1", "area": "Kitchen"}
("area" is optional). domain, if given, keeps only entities whose id starts with "<domain>.".
room, if given, is the area the speaker is in; it breaks a tie only when exactly one of the tied
matches is in that room.

Tiers, tried in order; the first tier with any match decides:
  1. exact      same words after cleanup (case, punctuation, "the/my/please", plurals, number words,
                spelled letters "l e d" -> "led")
  2. words      every spoken word is in the name ("lamp" -> Lamp 1, Lamp 2, Lamp 3; "kitchen light" ->
                Kitchen Ceiling Light and Kitchen Counter Light)
  3. synonym    same words once lamp = light = bulb, plug = outlet = socket, blind = shade, tv = television ...
  4. synonym+   every spoken word is in the name, using synonyms
  5. heard      close spelling (mishearings like "frunt", "dor") with the same number of words
  6. heard+     every spoken word is close to a word of the name ("porch lihgt" -> Front Porch Light)
Tiers 5 and 6 are close misses: names that sound about as close as the best one (within CLOSE_MARGIN)
are asked about ("Which one: the office lamp or the office light?"); one name well ahead acts as before.
A name can be matched as written, as "area + name", or as the name without its area words.
A higher tier never loses to a lower one: if "Bedroom Lamp" and "Bedroom Light" both exist,
"bedroom lamp" picks the lamp without asking.

Numbers must match: "lamp 1" never matches "Lamp 2". A phrase with no number can match numbered names
(tier 2 or 4), which then asks which one.
Safety extra: a lock, alarm panel, valve, or a garage door, gate or door cover acts only on an exact (tier 1) match.
Any looser match on one of them gives "confirm" instead of "one", so a near miss never opens a door
without a yes.
"""
import difflib
import re

STOP = {"the", "my", "a", "an", "please", "our", "that", "this", "number", "no"}
NUMBERS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
           "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
           "first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5",
           "1st": "1", "2nd": "2", "3rd": "3", "4th": "4", "5th": "5"}
# Words speech-to-text often writes instead of a number when they follow a device word.
NUMBER_SOUNDALIKES = {"to": "2", "too": "2", "for": "4", "won": "1", "ate": "8"}
HEARD = {"lite": "light", "lites": "lights", "lamb": "lamp", "lambs": "lamps", "dinning": "dining",
         "kitchin": "kitchen", "livingroom": "living room", "bed room": "bedroom", "bath room": "bathroom",
         "frontdoor": "front door", "t.v.": "tv", "t v": "tv", "ac": "air conditioner"}
SYNONYMS = {"lamp": "light", "bulb": "light", "lights": "light", "lighting": "light",
            "outlet": "plug", "socket": "plug", "shade": "blind", "shutter": "blind", "curtain": "blind",
            "television": "tv", "telly": "tv", "lounge": "living room", "den": "family room",
            "thermostat": "heat", "heater": "heat", "heating": "heat", "aircon": "air conditioner"}
DEVICE_WORDS = {"light", "lamp", "bulb", "plug", "outlet", "socket", "fan", "switch", "speaker", "blind",
                "shade", "tv", "door", "lock", "sensor", "heater", "strip", "spot", "spotlight"}
SENSITIVE_DOMAINS = {"lock", "alarm_control_panel", "valve"}
SENSITIVE_COVER_WORDS = {"garage", "gate", "door"}
WORD_RATIO = 0.75
HEARD_RATIO = 0.84
MAX_SAY = 3
CLOSE_MARGIN = 0.08   # a close miss within this of the best one is a tie to ask about


def _singular(word):
    if len(word) <= 3 or word.endswith("ss") or word.isdigit():
        return word, False
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y", True
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2], True
    if word.endswith("s") and not word.endswith(("us", "is")):
        return word[:-1], True
    return word, False


def clean(text):
    """Return (tokens, plural) for a name or a spoken phrase."""
    t = text.lower().replace("’", "'")
    t = re.sub(r"'s\b", "", t)
    for k, v in HEARD.items():
        if " " in k or "." in k:
            t = t.replace(k, v)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    raw = []
    for w in t.split():
        if len(w) == 1 and w.isalpha() and w not in ("a",) and raw and re.fullmatch(r"[a-z]+", raw[-1][1]) \
                and raw[-1][0]:
            raw[-1] = (True, raw[-1][1] + w)       # "l e d" -> "led"
        else:
            raw.append((len(w) == 1 and w.isalpha() and w != "a", w))
    words = []
    plural = False
    for _, w in raw:
        w = HEARD.get(w, w)
        for part in w.split():
            if part in STOP:
                continue
            if part in NUMBERS:
                part = NUMBERS[part]
            elif part in NUMBER_SOUNDALIKES and words and _singular(words[-1])[0] in DEVICE_WORDS:
                part = NUMBER_SOUNDALIKES[part]
            m = re.fullmatch(r"([a-z]+)(\d+)", part)       # "lamp2" -> "lamp", "2"
            if m:
                words.extend([_singular(m.group(1))[0], m.group(2)])
                continue
            s, was_plural = _singular(part)
            plural = plural or was_plural
            words.append(s)
    return words, plural


def _canon(tokens):
    out = []
    for w in tokens:
        out.extend(SYNONYMS.get(w, w).split())
    return out


def _digits(tokens):
    return sorted(w for w in tokens if w.isdigit())


def _candidates(ent):
    """Ways the entity can be named: its name, area + name, and name without the area words."""
    name_t, _ = clean(ent.get("name", ""))
    area_t, _ = clean(ent.get("area", "") or "")
    out = [name_t] + [t for t in (clean(a)[0] for a in ent.get("aliases") or []) if t]
    if area_t:
        if name_t[:len(area_t)] != area_t:
            out.append(area_t + name_t)
        else:
            rest = name_t[len(area_t):]
            if rest:
                out.append(rest)
    return [c for c in out if c]


def _domain(ent):
    return ent["entity_id"].split(".", 1)[0]


def _sensitive(ent):
    words = set(clean(ent.get("name", ""))[0])
    if _domain(ent) in SENSITIVE_DOMAINS or "lock" in words:
        return True
    return _domain(ent) == "cover" and bool(words & SENSITIVE_COVER_WORDS)


def _num_ok(spoken, cand, subset):
    a, b = _digits(spoken), _digits(cand)
    return a == b or (subset and not a)


def _words_in(spoken, cand):
    rest = list(cand)
    for w in spoken:
        if w not in rest:
            return False
        rest.remove(w)
    return True


def _tier(spoken, cand):
    if spoken == cand:
        return 1
    sw = [w for w in spoken if not w.isdigit()]
    cw = [w for w in cand if not w.isdigit()]
    if _num_ok(spoken, cand, True) and sw and _words_in(sw, cw):
        return 2
    if _num_ok(spoken, cand, False) and _canon(spoken) == _canon(cand):
        return 3
    if _num_ok(spoken, cand, True) and sw and _words_in(_canon(sw), _canon(cw)):
        return 4
    if not _num_ok(spoken, cand, False):
        return None
    a, b = " ".join(_canon(spoken)), " ".join(_canon(cand))
    if len(_canon(spoken)) == len(_canon(cand)) and difflib.SequenceMatcher(None, a, b).ratio() >= HEARD_RATIO:
        return 5
    return None


def _close_words(spoken, cand):
    """Tier 6: every spoken word is close to a different word of the name (numbers must be equal)."""
    if not _num_ok(spoken, cand, True):
        return False
    rest = [w for w in _canon(cand) if not w.isdigit()]
    sw = [w for w in _canon(spoken) if not w.isdigit()]
    if not sw:
        return False
    for w in sw:
        best = max(rest, key=lambda c: difflib.SequenceMatcher(None, w, c).ratio(), default=None)
        if best is None or (best != w and (len(w) < 4 or
                                           difflib.SequenceMatcher(None, w, best).ratio() < WORD_RATIO)):
            return False
        rest.remove(best)
    return True


def _heard_score(spoken, ent):
    """How close the spoken words sound to the closest way the entity can be named (0 to 1)."""
    a = " ".join(_canon(spoken))
    return max(difflib.SequenceMatcher(None, a, " ".join(_canon(clean(c)[0]))).ratio()
               for c in (ent.get("name", ""), (ent.get("area", "") or "") + " " + ent.get("name", "")))


def _alias_clash(tokens, ents):
    """"Two things are called night light: the bedroom one and the hall one" when an alias is shared."""
    if len(ents) < 2 or len(ents) > MAX_SAY or not all(
            any(clean(a)[0] == tokens for a in e.get("aliases") or []) for e in ents):
        return ""
    ones = ["the %s one" % (e.get("area") or e.get("name") or e["entity_id"]).lower() for e in ents]
    return "%s things are called %s: %s and %s." % (
        {2: "Two", 3: "Three"}[len(ents)], " ".join(tokens), ", ".join(ones[:-1]), ones[-1])


def _join_names(names):
    if len(names) == 2:
        return names[0] + " or " + names[1]
    return ", ".join(names[:-1]) + " or " + names[-1]


def match(spoken, entities, domain=None, room=None):
    tokens, plural = clean(spoken or "")
    shown = " ".join((spoken or "").split()) or "that"
    if not tokens:
        return {"result": "none", "matches": [], "tier": None, "plural": False,
                "say": "Which device do you mean?"}
    pool = [e for e in entities if not domain or _domain(e) == domain]
    best = {}
    for e in pool:
        cands = _candidates(e)
        tiers = [t for t in (_tier(tokens, c) for c in cands) if t]
        if not tiers and any(_close_words(tokens, c) for c in cands):
            tiers = [6]
        if tiers:
            best[e["entity_id"]] = min(tiers)
    if not best:
        return {"result": "none", "matches": [], "tier": None, "plural": plural,
                "say": "I couldn't find a device called %s." % shown}
    top = min(best.values())
    by_id = {e["entity_id"]: e for e in pool}
    if top >= 5:
        # close misses only: two or three names about as close as each other are asked about, never guessed
        scores = {i: _heard_score(tokens, by_id[i]) for i, t in best.items() if t >= 5}
        lead = max(scores.values())
        ids = sorted(i for i, sc in scores.items() if sc >= lead - CLOSE_MARGIN)
        top = min(best[i] for i in ids)
    else:
        ids = sorted(i for i, t in best.items() if t == top)
    if len(ids) > 1 and room:
        here = [i for i in ids if (by_id[i].get("area") or "").lower() == room.lower()]
        if len(here) == 1:
            ids = here
    if len(ids) == 1:
        ent = by_id[ids[0]]
        if top > 1 and _sensitive(ent):
            return {"result": "confirm", "matches": ids, "tier": top, "plural": plural,
                    "say": "Did you mean %s?" % ent.get("name", ids[0])}
        return {"result": "one", "matches": ids, "tier": top, "plural": plural, "say": ""}
    clash = _alias_clash(tokens, [by_id[i] for i in ids])
    if clash:
        return {"result": "several", "matches": ids, "tier": top, "plural": plural, "say": clash}
    names = [by_id[i].get("name", i) for i in ids]
    if len(set(names)) < len(names):
        names = [n + (" in " + by_id[i]["area"] if by_id[i].get("area") else "") for n, i in zip(names, ids)]
    if len(names) > MAX_SAY:
        say = "Which one: %s, or one of %d more?" % (", ".join(names[:MAX_SAY]), len(names) - MAX_SAY)
    else:
        say = "Which one: %s?" % _join_names(names)
    return {"result": "several", "matches": ids, "tier": top, "plural": plural, "say": say}


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) < 3:
        print("usage: python devicematch.py ENTITIES.json \"spoken name\" [domain] [room]")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        ents = json.load(f)
    print(json.dumps(match(sys.argv[2], ents, *(sys.argv[3:5])), indent=1))
