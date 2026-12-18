"""Maple Ave house manual: the free-form side of House facts. The user says it once, in his own words, and Basil
keeps it as a structured entry he can answer from instantly, with no model call:

* "Basil, the furnace filter is 16x25x1"            -> thing "furnace filter", size "16x25x1"
* "the water shutoff is in the basement by the heater" -> thing "water shutoff", room basement, place "by the heater"
* "breaker 12 is the kitchen"                          -> thing "kitchen breaker", part "breaker 12"
* "I changed the furnace filter yesterday"             -> that entry's changed date (and Upkeep's log)
* "when did I change the filter?" / "where's the breaker for the kitchen?" / "what size is the furnace filter?"
* "the dryer warranty ends March 3 2028" / "I bought the dryer on Nov 27"
* "is the dryer still under warranty?" / "what's under warranty?"

Rules: only what the user said is ever repeated (an unknown thing is "not in the manual yet", never a guess); no
passwords or codes (Basil reads these aloud); no street addresses (the user's address stays out of Basil's files).
Saving from a sentence only happens when the rest of the sentence is a place, a size or a part number, so
"the furnace is making a noise" still reaches the brain instead of becoming a "fact".
"""
from __future__ import annotations

import calendar
import json
import logging
import re
import uuid
from datetime import date, timedelta
from typing import Any

from .maintenance import named

log = logging.getLogger(__name__)
KEY = "house.manual"
MAX_ENTRIES = 300
WARRANTY_SOON = 30  # days before a warranty ends that Basil brings it up

# canonical room -> the words the user might use for it (longest match wins)
ROOMS: dict[str, list[str]] = {
    "kitchen": ["kitchen"],
    "basement": ["basement", "downstairs storage"],
    "garage": ["garage"],
    "living room": ["living room", "family room", "den"],
    "primary bedroom": ["primary bedroom", "master bedroom", "my bedroom", "main bedroom"],
    "bedroom": ["bedroom", "guest room", "spare room"],
    "bathroom": ["bathroom", "bath", "half bath", "powder room"],
    "laundry": ["laundry room", "laundry"],
    "utility room": ["utility room", "mechanical room", "furnace room"],
    "attic": ["attic"],
    "office": ["office", "study"],
    "dining room": ["dining room"],
    "hallway": ["hallway", "hall closet", "hall"],
    "entry": ["entryway", "front entry", "front door", "mudroom", "foyer"],
    "closet": ["closet"],
    "crawl space": ["crawl space", "crawlspace"],
    "outside": ["outside", "yard", "backyard", "side of the house", "exterior", "outdoors", "porch", "deck", "patio"],
}
_ROOM_WORDS = sorted(((w, room) for room, ws in ROOMS.items() for w in ws), key=lambda p: -len(p[0]))

# nouns that make a sentence about the house (so "the X is ..." can be saved / "where's the X" answered)
HOUSE_NOUNS = {
    "filter", "shutoff", "shut-off", "valve", "breaker", "panel", "fuse", "meter", "heater", "furnace", "boiler",
    "sump", "pump", "detector", "alarm", "thermostat", "router", "modem", "outlet", "gfci", "switch", "vent",
    "drain", "spigot", "bib", "cleanout", "hvac", "ac", "condenser", "humidifier", "dehumidifier", "softener",
    "dryer", "washer", "dishwasher", "disposal", "fridge", "refrigerator", "oven", "stove", "range", "microwave",
    "bulb", "bulbs", "battery", "batteries", "extinguisher", "fireplace", "chimney", "gutter", "gutters",
    "doorbell", "lock", "hub", "ethernet", "jack", "cable", "manual", "warranty", "paint", "tile", "grout",
    "light", "lights", "fan", "garbage", "trash", "recycling", "bin", "bins", "mower", "snowblower", "shovel",
    "toolbox", "tools", "ladder", "plunger", "tank", "circuit", "radon",
}
# garage gym equipment (not "bench" or "bike": "my bench is..." is about a lift)
GYM_GEAR = {"rack", "barbell", "barbells", "dumbbell", "dumbbells", "kettlebell", "kettlebells", "treadmill", "rower",
            "sled"}
HOUSE_NOUNS |= GYM_GEAR
# words that can follow the thing they describe ("breaker box", "bedroom paint color")
_TAILS = {"color", "colour", "size", "number", "location", "model", "type", "box"}
_STOP = {"the", "a", "an", "my", "our", "is", "are", "where", "where's", "wheres", "what", "what's", "which", "for",
         "of", "to", "in", "on", "at", "by", "it", "does", "do", "did", "i", "last", "when", "size", "kind", "type",
         "model", "number", "change", "changed", "replace", "replaced", "that", "this", "one", "basil", "house",
         "located", "keep", "kept", "put", "find", "go", "goes", "s", "and", "with", "controls", "run", "runs"}
_LOCATION_START = re.compile(
    r"^(?:in|on|at|by|under|underneath|behind|beside|next to|near|above|below|inside|outside|left of|right of|"
    r"to the (?:left|right) of|across from|over|on top of|upstairs|downstairs|off)\b", re.I)
_SIZE = re.compile(r"\b\d+(?:\.\d+)?\s*[x×]\s*\d+(?:\.\d+)?(?:\s*[x×]\s*\d+(?:\.\d+)?)?\b", re.I)
_SECRETS = re.compile(r"\b(password|passcode|pin|wifi key|wpa|code)\b\s*(?:is\s*)?[:=]?\s*\S+", re.I)
_ADDRESS = re.compile(r"\b\d{2,6}\s+(?:[nsew]\.?\s+)?[a-z]+(?:\s+[a-z]+)?\s+"
                      r"(?:ave|avenue|st|street|rd|road|dr|drive|ln|lane|ct|court|blvd|way|pl|place)\b", re.I)
# a time, a reading or a bare on/off after the preposition isn't a place
_NOT_A_PLACE = re.compile(r"^(?:(?:at|on|in|by)\s+\d|(?:on|off)(?:\s+(?:again|now|still|today|tonight))?$)", re.I)
_PART = re.compile(r"\b(?:merv ?\d+|[a-z]{1,4}-?\d{2,}[a-z0-9-]*|\d+(?:\.\d+)? ?(?:v|volts?|w|watts?))\b", re.I)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

_LEAD = re.compile(r"^(?:hey |ok |okay )?(?:basil[, ]+)?(?:please )?(?:remember (?:that )?|note (?:that )?|fyi[, ]+|"
                   r"for the (?:house )?manual[,:]? |house manual[,:]? )?", re.I)
_STATE = re.compile(r"^(?:the |our |my )?(?P<thing>[a-z0-9' -]{2,50}?) (?:is|are|sits|lives|goes|'s) (?P<rest>.{1,160})$",
                    re.I)
_BREAKER = re.compile(r"^(?:the )?(?:breaker|circuit|fuse) (?:number |no\.? |#)?(?P<n>\d{1,3}) (?:is|controls|runs|does)"
                      r" (?:for )?(?:the )?(?P<what>[a-z' ]{2,40})$", re.I)
_CHANGED = re.compile(r"^(?:i |we |just )*(?:just )?(?P<verb>changed|replaced|swapped|cleaned|serviced|flushed|tested)"
                      r" (?:out )?(?:the |our |my )?(?P<thing>[a-z0-9' -]{2,50}?)"
                      r"(?: (?P<when>today|yesterday|this morning|last night|\d{1,2} (?:days?|weeks?) ago|"
                      r"on [a-z]{3,9}\.? \d{1,2}(?:st|nd|rd|th)?|on \d{1,2}/\d{1,2}|on \d{4}-\d{2}-\d{2}))?$", re.I)
_Q_WHEN = re.compile(r"^when (?:did|was|were) (?:i |we )?(?:last )?(?:change|changed|replace|replaced|swap|clean|"
                     r"service|serviced|flush|test)?(?:d)? ?(?:the |my |our )?(?P<thing>[a-z0-9' -]{2,50}?)"
                     r"(?: (?:last )?(?:changed|replaced|serviced|cleaned|flushed|tested))?(?: last)?$", re.I)
_Q_WHERE = re.compile(r"^where(?:'s| is| are|'re)? (?:the |my |our )?(?P<thing>[a-z0-9' -]{2,60}?)(?: at)?$", re.I)
_Q_SIZE = re.compile(r"^what (?:size|kind|type|model)(?: of)? (?:is |are |does )?(?:the |my |our )?"
                     r"(?P<thing>[a-z0-9' -]{2,50}?)(?: is| are| take| use| do i (?:buy|need))?$", re.I)
_Q_WHICH = re.compile(r"^which (?:breaker|circuit|fuse) (?:is|controls|runs|does) (?:for )?(?:the )?(?P<what>[a-z' ]{2,40})$",
                      re.I)
_DATE = (r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|[a-z]{3,9}\.?(?: \d{1,2}(?:st|nd|rd|th)?)?"
         r"(?:,? \d{4})?)")
_ENDS = r"(?:ends|expires|runs out|is up|(?:is )?(?:good|runs|lasts|valid) (?:until|till|through|to))(?: on| in)?"
_WARRANTY = (
    re.compile(rf"^(?:the |our |my )?(?P<thing>[a-z0-9' -]{{2,50}}?)(?:'s)? warranty {_ENDS} (?P<when>{_DATE})$", re.I),
    re.compile(rf"^(?:the )?warranty (?:on|for) (?:the |our |my )?(?P<thing>[a-z0-9' -]{{2,50}}?) {_ENDS} "
               rf"(?P<when>{_DATE})$", re.I),
    re.compile(rf"^(?:the |our |my )?(?P<thing>[a-z0-9' -]{{2,50}}?) is (?:under warranty|covered) "
               rf"(?:until|till|through) (?P<when>{_DATE})$", re.I),
)
_BOUGHT = re.compile(r"^(?:i |we )(?:just )?(?:bought|got|installed) (?:the |a |an |our |my )?(?:new )?"
                     r"(?P<thing>[a-z0-9' -]{2,50}?) (?P<when>today|yesterday|\d{1,2} (?:days?|weeks?) ago|"
                     r"on [a-z]{3,9}\.? \d{1,2}(?:st|nd|rd|th)?|on \d{1,2}/\d{1,2}|on \d{4}-\d{2}-\d{2})$", re.I)
_Q_WARRANTY = (
    re.compile(r"^when (?:does|did|is) (?:the |my |our )?(?P<thing>[a-z0-9' -]{2,50}?)(?:'s)? warranty "
               r"(?:end|expire|run out|up)$", re.I),
    re.compile(r"^when (?:does|did|is) the warranty (?:on|for) (?:the |my |our )?(?P<thing>[a-z0-9' -]{2,50}?) "
               r"(?:end|expire|run out|up)$", re.I),
    re.compile(r"^is (?:the |my |our )?(?P<thing>[a-z0-9' -]{2,50}?) (?:still )?(?:under warranty|covered by "
               r"(?:a |its |the )?warranty)$", re.I),
)
_Q_COVERED = re.compile(r"^(?:what(?:'s| is| do i have)(?: still)? under warranty|(?:show |list )?(?:my |our )?"
                        r"warranties)$", re.I)
_Q_GEAR = re.compile(r"^(?:what(?:'s| is)? (?:gym )?(?:equipment|gear) (?:do i have|is (?:in|on) (?:the|my) "
                     r"(?:garage gym|gym|list))|what(?:'s| is) in (?:the|my) (?:garage )?gym|"
                     r"(?:show |list )?(?:me )?(?:my |the )?gym (?:equipment|gear|inventory))$", re.I)


def _clean(text: str) -> str:
    t = " ".join(str(text or "").replace("’", "'").split())
    t = _LEAD.sub("", t)
    return t.strip(" ,.!?")


def _words(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", str(text or "").lower()):
        if w in _STOP:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and w[:-1] in HOUSE_NOUNS:
            w = w[:-1]
        out.append(w)
    return out


def room_in(text: str) -> str:
    t = f" {str(text or '').lower()} "
    for word, room in _ROOM_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", t):
            return room
    return ""


def is_house_thing(thing: str) -> bool:
    """Whether the thing itself is part of the house: its head noun, so "the light bill" is not a light."""
    words = re.findall(r"[a-z-]+", re.split(r"\s+(?:for|of|to|in|on|by|under|behind|near)\s+", thing.lower())[0])
    while len(words) > 1 and words[-1] in _TAILS:
        words.pop()
    return bool(words) and (words[-1] in HOUSE_NOUNS or words[-1].rstrip("s") in HOUSE_NOUNS)


def _when(phrase: str | None, today: date) -> date:
    p = (phrase or "today").lower().strip()
    if p in ("today", "this morning"):
        return today
    if p in ("yesterday", "last night"):
        return today - timedelta(days=1)
    m = re.match(r"(\d{1,2}) (day|week)s? ago", p)
    if m:
        return today - timedelta(days=int(m.group(1)) * (7 if m.group(2) == "week" else 1))
    p = p.removeprefix("on ").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", p)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{1,2})/(\d{1,2})$", p)
    month = day = None
    if m:
        month, day = int(m.group(1)), int(m.group(2))
    m2 = re.match(r"([a-z]{3})[a-z]*\.? (\d{1,2})", p)
    if m2 and m2.group(1) in _MONTHS:
        month, day = _MONTHS[m2.group(1)], int(m2.group(2))
    if month and day:
        d = date(today.year, month, day)
        return d if d <= today else date(today.year - 1, month, day)  # "Dec 30" said in January is last year
    raise ValueError(f"couldn't read the date {phrase!r}")


def _end_date(phrase: str, today: date) -> date:
    """When a warranty ends: "March 3 2028", "March 2028" (its last day), "3/3/28", "June 5" (the next one)."""
    p = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", phrase.lower()).replace(",", "").replace(".", "").strip()
    if re.match(r"\d{4}-\d{2}-\d{2}$", p):
        return date.fromisoformat(p)
    year = day = None
    if m := re.match(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?$", p):
        month, day = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
    elif (m := re.match(r"([a-z]{3,9})(?: (\d{1,2}))?(?: (\d{4}))?$", p)) and m.group(1)[:3] in _MONTHS:
        month = _MONTHS[m.group(1)[:3]]
        day = int(m.group(2)) if m.group(2) else None
        year = int(m.group(3)) if m.group(3) else None
    else:
        raise ValueError(f"couldn't read the date {phrase!r}")
    y = year or today.year
    d = date(y, month, day or calendar.monthrange(y, month)[1])
    if not year and d < today:
        d = date(y + 1, month, day or calendar.monthrange(y + 1, month)[1])
    return d


def _nice_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def split_rest(rest: str) -> dict[str, str]:
    """The part after "is": where it is, its size, its part/model, kept in the user's words."""
    rest = rest.strip(" ,.!?")
    out: dict[str, str] = {"room": room_in(rest), "size": "", "place": "", "part": ""}
    size = _SIZE.search(rest)
    if size:
        out["size"] = re.sub(r"\s*[x×]\s*", "x", size.group(0))
    if _LOCATION_START.match(rest) or (out["room"] and not size):
        out["place"] = rest
    elif not size:
        out["part"] = rest
    else:
        leftover = (rest[:size.start()] + rest[size.end():]).strip(" ,;-")
        if leftover:
            out["part"] = leftover
    return out


def looks_like_fact(rest: str) -> bool:
    rest = rest.strip()
    if _NOT_A_PLACE.match(rest):
        return False
    return bool(_LOCATION_START.match(rest) or room_in(rest) or _SIZE.search(rest) or _PART.search(rest))


class HouseManual:
    def __init__(self, db: Any, clock: Any, facts: Any = None, maintenance: Any = None) -> None:
        self.db, self.clock = db, clock
        self.undo: Any = None  # set by the app
        self.facts = facts  # the fixed House facts card, consulted when the manual has nothing
        self.maintenance = maintenance  # Upkeep: a "changed the filter" also counts there

    # ------------------------------------------------------------------ storage
    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
            return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
        except ValueError:
            return []

    def _write(self, entries: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(entries[-MAX_ENTRIES:]))

    def entries(self) -> list[dict[str, Any]]:
        return sorted(self._load(), key=lambda e: (e.get("room") or "~", e.get("thing") or ""))

    def by_room(self) -> dict[str, Any]:
        rooms: dict[str, list[dict[str, Any]]] = {}
        for e in self.entries():
            rooms.setdefault(e.get("room") or "", []).append(e)
        order = [r for r in ROOMS if r in rooms] + ([""] if "" in rooms else [])
        return {"rooms": [{"room": r or "anywhere", "entries": rooms[r]} for r in order],
                "count": sum(len(v) for v in rooms.values())}

    @staticmethod
    def _check(text: str) -> None:
        if _SECRETS.search(text):
            raise ValueError("leave passwords and codes out; Basil reads the manual aloud")
        if _ADDRESS.search(text):
            raise ValueError("leave street addresses out of the manual")

    def save(self, thing: str, *, room: str = "", place: str = "", size: str = "", part: str = "",
             note: str = "", changed: str = "", bought: str = "", warranty: str = "") -> dict[str, Any]:
        thing = " ".join(str(thing or "").lower().split()).strip(" ,.")[:60]
        if not thing:
            raise ValueError("what is it? (the thing's name is missing)")
        fields = {"room": room, "place": place, "size": size, "part": part, "note": note}
        fields = {k: " ".join(str(v or "").split())[:200] for k, v in fields.items()}
        self._check(" ".join([thing, *fields.values()]))
        if fields["room"] and fields["room"] not in ROOMS:
            fields["room"] = room_in(fields["room"]) or fields["room"].lower()
        for iso in (changed, bought, warranty):
            if iso:
                date.fromisoformat(iso)
        entries = self._load()
        now = self.clock.now().isoformat(timespec="minutes")
        entry = next((e for e in entries if e.get("thing") == thing), None)
        if entry is None:
            entry = {"id": uuid.uuid4().hex[:10], "thing": thing, "room": "", "place": "", "size": "", "part": "",
                     "note": "", "changed": "", "history": [], "at": now}
            entries.append(entry)
        for k, v in fields.items():  # a new sentence adds to what's known; it doesn't wipe the rest
            if v:
                entry[k] = v
        if bought:
            entry["bought"] = bought
        if warranty:
            entry["warranty"] = warranty
        if changed:
            entry["history"] = sorted(set((entry.get("history") or []) + [changed]))[-12:]
            entry["changed"] = entry["history"][-1]
        entry["at"] = now
        self._write(entries)
        return dict(entry)

    def delete(self, entry_id: str) -> bool:
        entries = self._load()
        keep = [e for e in entries if e.get("id") != entry_id]
        if len(keep) == len(entries):
            return False
        self._write(keep)
        return True

    # ------------------------------------------------------------------ lookup
    def find(self, question: str, room_hint: str = "") -> dict[str, Any] | None:
        q = set(_words(question))
        room_hint = room_hint or room_in(question)
        if not q:
            return None
        best: tuple[float, str, dict[str, Any]] | None = None
        for e in self._load():
            tw = set(_words(e.get("thing", "")))
            hit = q & tw
            known = tw | set(_words(e.get("place", ""))) | set(_words(f"{room_hint} {e.get('room', '')}"))
            if not hit or q - known:  # a word it doesn't have ("gas" against the water shutoff): another thing
                continue
            score = len(hit) * 2 - len(tw - q) * 0.5 + len(q & set(_words(e.get("place", "")))) * 0.5
            if room_hint and (room_hint in e.get("thing", "") or room_hint == e.get("room")):
                score += 1.5
            key = (score, e.get("at") or "")
            if best is None or key > (best[0], best[1]):
                best = (score, e.get("at") or "", e)
        return best[2] if best else None

    def _same_thing(self, thing: str, job: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """The entry a "changed it" sentence is about: the same name, or the only longer one ending in what was said
        ("the filter" for the furnace filter). Never a near name or a word from where it sits."""
        said = _words(thing)
        names = [(_words(e.get("thing", "")), e) for e in self._load()]
        same = [e for tw, e in names if set(tw) == set(said)] or [
            e for tw, e in names if said and tw[-len(said):] == said]
        if len(same) > 1 and job:  # two filters on file: the one Upkeep means by it
            same = [e for e in same if named(e.get("thing", "")) == job]
        return same[0] if len(same) == 1 else None

    @staticmethod
    def describe(e: dict[str, Any]) -> str:
        thing = e["thing"]
        bits = []
        if e.get("size"):
            bits.append(f"{e['size']}")
        if e.get("part"):
            bits.append(e["part"])
        where = e.get("place") or (f"in the {e['room']}" if e.get("room") else "")
        if where:
            bits.append(where)
        text = f"The {thing}: " + ", ".join(bits) if bits else f"The {thing} is in the manual with no details yet"
        if not bits and (e.get("bought") or e.get("warranty")):
            text = f"The {thing}"
        if e.get("changed"):
            text += f". Last changed {_nice_date(e['changed'])}"
        if e.get("bought"):
            text += f". Bought {_nice_date(e['bought'])}"
        if e.get("warranty"):
            text += f". Warranty ends {_nice_date(e['warranty'])}"
        return text + "."

    # ------------------------------------------------------------------ warranties
    def warranties(self) -> list[dict[str, Any]]:
        """Entries still covered, the soonest to end first."""
        today = self.clock.now().date().isoformat()
        return sorted((e for e in self._load() if (e.get("warranty") or "") >= today), key=lambda e: e["warranty"])

    def warranty_answer(self, thing: str) -> str | None:
        """None when no warranty date is on file for it (the document vault may know)."""
        e = self.find(thing)
        if not e or not e.get("warranty"):
            return None
        left = (date.fromisoformat(e["warranty"]) - self.clock.now().date()).days
        when = _nice_date(e["warranty"])
        if left < 0:
            return f"No, the {e['thing']} warranty ended {when}."
        return f"The {e['thing']} is under warranty until {when}, {left} day{'' if left == 1 else 's'} from now."

    def heads_up(self, now: Any) -> list[dict[str, Any]]:
        """A warranty about to end, while a fault can still be claimed."""
        items = []
        for e in self.warranties():
            left = (date.fromisoformat(e["warranty"]) - now.date()).days
            if left > WARRANTY_SOON:
                break
            when = "today" if left == 0 else f"{_nice_date(e['warranty'])}, {left} day{'' if left == 1 else 's'} out"
            text = f"The {e['thing']} warranty ends {when}."
            items.append({"key": f"warranty:{e['id']}:{e['warranty']}", "kind": "house", "icon": "home",
                          "tone": "glow", "text": text, "short": "A warranty is ending", "urgent": False,
                          "rank": 6, "say": f"Heads up: {text}"})
        return items

    def gear_answer(self) -> str | None:
        """The garage gym inventory: what the user told the manual about, with the dates they gave. None when empty."""
        gear = [e for e in self.entries() if set(re.findall(r"[a-z]+", e.get("thing", ""))[-1:]) & GYM_GEAR]
        if not gear:
            return None
        said = []
        for e in gear:
            dates = [f"bought {_nice_date(e['bought'])}"] if e.get("bought") else []
            if e.get("warranty"):
                dates.append(f"warranty to {_nice_date(e['warranty'])}")
            said.append(f"the {e['thing']}" + (f" ({', '.join(dates)})" if dates else ""))
        return f"Gym equipment in the manual: {'; '.join(said)}."

    def _fact_fallback(self, question: str) -> str | None:
        if self.facts is None:
            return None
        try:
            ans = self.facts.lookup(question)
        except Exception:  # noqa: BLE001
            return None
        return ans["text"] if ans.get("found") and ans.get("filled") else None

    def _maint_last(self, thing: str) -> str | None:
        if self.maintenance is None:
            return None
        job = named(thing)
        if job is None:
            return None
        row = next((r for r in self.maintenance.jobs() if r["key"] == job["key"]), None)
        if row and row.get("last"):
            return f"{job['label']}: last done {_nice_date(row['last'])}, next {_nice_date(row['next'])}."
        return None

    def ask(self, question: str) -> dict[str, Any]:
        """Answer from the manual, then the House facts card, then Upkeep. Never a guess."""
        q = _clean(question)
        m = _Q_WHEN.match(q)
        if m:
            thing = m.group("thing")
            e = self.find(thing)
            if e and e.get("changed"):
                prev = (e.get("history") or [])[:-1]
                extra = f" Before that, {_nice_date(prev[-1])}." if prev else ""
                return {"found": True, "text": f"You changed the {e['thing']} on {_nice_date(e['changed'])}.{extra}",
                        "entry": e}
            if (line := self._maint_last(thing)) is not None:
                return {"found": True, "text": line}
            return {"found": False, "text": f"I don't have a date for the {thing} yet. Tell me \"I changed the "
                                            f"{thing} today\" next time and I'll keep it."}
        m = _Q_WHICH.match(q)
        if m:
            q = f"{m.group('what')} breaker"
        e = self.find(q)
        if e:
            return {"found": True, "text": self.describe(e), "entry": e}
        if (text := self._fact_fallback(q)) is not None:
            return {"found": True, "text": text}
        return {"found": False, "text": None}

    # ------------------------------------------------------------------ sentences
    def parse(self, text: str) -> dict[str, Any] | None:
        """A sentence the user said -> the entry fields to save (or None when it isn't a house-manual statement)."""
        t = _clean(text)
        for pattern in _WARRANTY:
            if m := pattern.match(t):
                return {"thing": m.group("thing"), "warranty_phrase": m.group("when")}
        m = _BOUGHT.match(t)
        if m and is_house_thing(m.group("thing")):
            return {"thing": m.group("thing"), "bought_phrase": m.group("when")}
        m = _BREAKER.match(t)
        if m:
            what = m.group("what").strip()
            return {"thing": f"{what} breaker", "part": f"breaker {m.group('n')}", "room": ""}
        m = _CHANGED.match(t)
        if m and is_house_thing(m.group("thing")):
            return {"thing": m.group("thing"), "changed_phrase": m.group("when") or "today", "verb": m.group("verb")}
        m = _STATE.match(t)
        if m:
            thing, rest = m.group("thing").strip(), m.group("rest").strip()
            if thing.lower().startswith(("where", "what", "which", "when", "how", "who", "it", "that", "this")):
                return None
            # a code or an address about the house is caught here too, so save() refuses it out loud
            private = (_SECRETS.search(t) or _ADDRESS.search(t)) and any(
                w in HOUSE_NOUNS or w == "key" for w in _words(thing))
            if private or (is_house_thing(thing) and looks_like_fact(rest)):
                return {"thing": thing, **split_rest(rest)}
        return None

    def save_sentence(self, text: str) -> dict[str, Any] | None:
        parsed = self.parse(text)
        if parsed is None:
            return None
        today = self.clock.now().date()
        if "warranty_phrase" in parsed or "bought_phrase" in parsed:
            if "warranty_phrase" in parsed:
                dates = {"warranty": _end_date(parsed["warranty_phrase"], today).isoformat()}
            else:
                when = _when(parsed["bought_phrase"], today)
                if when > today:
                    raise ValueError("that date hasn't happened yet")
                dates = {"bought": when.isoformat()}
            existing = self._same_thing(parsed["thing"])
            entry = self.save(existing["thing"] if existing else parsed["thing"], **dates)
            return {"entry": entry, "text": f"Got it. {self.describe(entry)}"}
        if "changed_phrase" in parsed:
            when = _when(parsed["changed_phrase"], today)
            if when > today:
                raise ValueError("that date hasn't happened yet")
            job = named(parsed["thing"], parsed["verb"])
            existing = self._same_thing(parsed["thing"], job)
            thing = existing["thing"] if existing else parsed["thing"]
            entry = self.save(thing, changed=when.isoformat())
            upkeep = None
            if self.maintenance is not None and job is not None:
                try:
                    upkeep = self.maintenance.log_done(job["key"], when.isoformat())
                except (KeyError, ValueError):
                    log.debug("upkeep not logged", exc_info=True)
            said = f"Logged: {parsed['verb']} the {thing} on {_nice_date(when.isoformat())}."
            if upkeep and upkeep.get("next"):
                said += f" Next one's due {_nice_date(upkeep['next'])}."
            return {"entry": entry, "text": said}
        fields = {k: parsed.get(k, "") for k in ("room", "place", "size", "part")}
        entry = self.save(parsed["thing"], **fields)
        return {"entry": entry, "text": f"Got it. {self.describe(entry)}"}

    # ------------------------------------------------------------------ instant (no model call)
    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        t = _clean(text)
        if not t or len(t) > 200:
            return None
        if _Q_GEAR.match(t):
            answer = self.gear_answer()
            return (answer, "house_manual_ask") if answer else None
        if _Q_COVERED.match(t):
            covered = self.warranties()
            if not covered:
                return None  # nothing on file here: the brain can search the document vault
            said = "; ".join(f"the {e['thing']} until {_nice_date(e['warranty'])}" for e in covered[:6])
            return f"Under warranty: {said}.", "house_manual_ask"
        if m := next(filter(None, (p.match(t) for p in _Q_WARRANTY)), None):
            answer = self.warranty_answer(m.group("thing"))
            return (answer, "house_manual_ask") if answer else None
        is_question = bool(_Q_WHEN.match(t) or _Q_WHERE.match(t) or _Q_SIZE.match(t) or _Q_WHICH.match(t))
        if is_question:
            m = _Q_WHERE.match(t) or _Q_SIZE.match(t) or _Q_WHEN.match(t) or _Q_WHICH.match(t)
            thing = m.groupdict().get("thing") or m.groupdict().get("what") or ""
            if not (is_house_thing(thing) or _Q_WHICH.match(t)):
                return None  # "where's my phone?" is the brain's
            ans = self.ask(t)
            if ans.get("text"):
                return ans["text"], "house_manual_ask"
            return (f"Nothing in the house manual about the {thing} yet. Tell me where it is, like \"the {thing} is "
                    f"in the basement\", and I'll remember."), "house_manual_ask"
        if not person:
            return None
        old = self.db.get_setting(KEY)
        try:
            out = self.save_sentence(t)
        except ValueError as exc:
            return f"I didn't save that: {exc}.", "house_manual_save"
        if out is None:
            return None
        if self.undo is not None:  # shortcut: an upkeep date logged with it stays; undo covers the manual only
            await self.undo.record_setting(KEY, old, "house manual note")
        return out["text"], "house_manual_save"


def register_house_manual_tools(registry: Any, manual: HouseManual) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "list")
        try:
            if action == "ask":
                return {**manual.ask(str(a.get("question") or "")),
                        "note": "Say only what's in the manual; never guess a location or size."}
            if action == "save":
                if a.get("sentence") and not a.get("thing"):
                    out = manual.save_sentence(str(a["sentence"]))
                    return out or {"error": "that didn't read as a house fact; pass thing plus room/place/size/part"}
                changed = str(a.get("changed") or "")
                bought, warranty = str(a.get("bought") or ""), str(a.get("warranty") or "")
                entry = manual.save(str(a.get("thing") or ""), room=str(a.get("room") or ""),
                                    place=str(a.get("place") or ""), size=str(a.get("size") or ""),
                                    part=str(a.get("part") or ""), note=str(a.get("note") or ""), changed=changed,
                                    bought=bought, warranty=warranty)
                return {"saved": entry}
            if action == "delete":
                return {"deleted": manual.delete(str(a.get("id") or ""))}
        except ValueError as exc:
            return {"error": str(exc)}
        return manual.by_room()

    registry.register(Tool(
        "house_manual",
        "The user's house manual: facts by room ('the furnace filter is 16x25x1', 'breaker 12 is the kitchen'), "
        "appliance models and warranties. Actions: ask (question), save (sentence, or thing + "
        "room/place/size/part/note/changed/bought/warranty (end date), dates YYYY-MM-DD), delete (id), list. "
        "Never passwords, codes or street addresses.",
        obj_schema({"action": {"type": "string", "enum": ["ask", "save", "delete", "list"]},
                    "question": {"type": "string"}, "sentence": {"type": "string"}, "thing": {"type": "string"},
                    "room": {"type": "string"}, "place": {"type": "string"}, "size": {"type": "string"},
                    "part": {"type": "string"}, "note": {"type": "string"}, "changed": {"type": "string"},
                    "bought": {"type": "string"}, "warranty": {"type": "string"},
                    "id": {"type": "string"}}, ["action"]),
        run, category="house"))
