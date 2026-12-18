"""Your people: Sam, Pat, Nia and friends, the way a good friend keeps track.

For each person: how they're related, their birthday (month and day only, never a birth year), gift ideas the user
mentions ("Nia wants the Stanley tumbler"), short notes, and when he last talked to them. A stay-in-touch
rhythm is off unless the user sets one ("check in with Nia every two weeks"), so Basil never nags about anyone by
default.

What surfaces on its own (heads-up and the People card), and only because the user can't easily see it himself:
* a birthday inside a week, with the gift ideas he already mentioned (or that there are none yet)
* someone whose stay-in-touch rhythm he set has gone past it, with how long it's been
* a moment someone has coming that the user told Basil about ("Nia has surgery on Friday"): the day before, the day of
  and the day after, on screen only, never spoken on its own

Everything stays in Basil's SQLite on the PC.
"""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from typing import Any

from .promises import DUE_WORDS, HEDGE, due_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    relation TEXT NOT NULL DEFAULT '',
    birthday TEXT NOT NULL DEFAULT '',         -- MM-DD, no year
    notes TEXT NOT NULL DEFAULT '',
    touch_days INTEGER NOT NULL DEFAULT 0,      -- 0 = no stay-in-touch nudges (the default)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS person_notes(
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                         -- gift | note | talked | moment (day = when)
    text TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,            -- a gift idea already given
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_person_notes ON person_notes(person_id, kind);
"""
SEED: tuple[tuple[str, str], ...] = ()  # a store starts with nobody and adds people as they come up
FAMILY_RELATIONS = ("girlfriend", "boyfriend", "partner", "wife", "husband", "spouse", "mom", "mother", "dad", "father",
                    "sister", "brother", "son", "daughter")
KINDS = ("gift", "note", "talked", "moment")
ALIASES = {"mom": "mom", "sister": "sister", "girlfriend": "girlfriend", "my mom": "mom", "mother": "mom", "my sister": "sister", "my girlfriend": "girlfriend",
           "gf": "girlfriend", "my wife": "wife", "my husband": "husband", "my partner": "partner"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}


def parse_birthday(text: str) -> str:
    """'March 14', '3/14', '03-14', '1998-03-14' (the year is dropped) → '03-14'. '' clears it."""
    raw = (text or "").strip().lower()
    if not raw:
        return ""
    m = re.fullmatch(r"(?:\d{4}-)?(\d{1,2})[-/](\d{1,2})(?:[-/]\d{2,4})?", raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*\d{4})?", raw) or \
            re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)(?:,?\s*\d{4})?", raw)
        if not m:
            raise ValueError(f"couldn't read {text!r} as a birthday (try 'March 14')")
        a, b = m.group(1), m.group(2)
        word, num = (a, b) if a.isalpha() else (b, a)
        month, day = MONTHS.get(word[:3], 0), int(num)
    try:
        date(2000, month, day)  # a leap year, so Feb 29 is allowed
    except ValueError:
        raise ValueError(f"{text!r} isn't a real date") from None
    return f"{month:02d}-{day:02d}"


_WHO = r"(?P<who>(?:my )?[A-Za-z]{2,20})"
_IDEA = r"(?P<what>(?:a |an |the |some |that |those |new |another )?[^.!?;\n]{2,90}?)"
_END = r"(?=\s*(?:[.!?;,\n]| (?:for (?:her |his |their )?(?:birthday|bday|christmas|xmas)|so |because |but |and i |lol)|$))"
GIFT_PATTERNS = (
    # "Nia wants the Stanley tumbler", "mom's been eyeing a new air fryer", "Sam would love that candle"
    re.compile(_WHO + r"(?:'s| has| is)?\s+(?:really |totally |still |kind of |kinda )?(?:been )?"
               r"(?:wants|would love|would like|'d love|'d like|is wanting|wanting|eyeing|asked for|"
               r"is asking for|asking for|could use|needs)\s+" + _IDEA + _END),
    # "a cast iron pan would make a great gift for mom"
    re.compile(r"(?:^|[.!?]\s+)" + _IDEA + r" would (?:be|make) a (?:good|great|perfect|nice|fun) "
               r"(?:christmas |birthday )?(?:gift|present) for " + _WHO + r"\b"),
    # "get Nia a Stanley tumbler for her birthday", "gift idea for Sam: a silk pillowcase"
    re.compile(r"\b(?:get|buy|order) " + _WHO + r" " + _IDEA + r" for (?:her|his|their) "
               r"(?:birthday|bday|christmas|xmas)\b"),
    re.compile(r"\bgift idea for " + _WHO + r"[:,-]?\s+" + _IDEA + _END),
)
_NOT_A_THING = re.compile(r"^(?:(?:to|me|you|us|them|him|her|help)\b|(?:it|that|this|those|some help|a ride|"
                          r"a hand|space|time|more time|a break)$)", re.IGNORECASE)
_LEAD = re.compile(r"^(?:a|an|the|some|that|those)\s+", re.IGNORECASE)


def _idea_key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", _LEAD.sub("", " ".join(text.lower().split()))).strip()


_SOMEONE_ELSES = re.compile(r"(?:['\u2019]s|\b(?:his|her|their))\s+$", re.I)


def detect_gifts(text: str) -> list[tuple[str, str]]:
    """Gift ideas in the user's own words: [(who as said, the idea)]. Rules only; who still has to be one of his
    people (the caller checks), and anything that isn't a thing ("Nia wants to come over") is ignored."""
    out: list[tuple[str, str]] = []
    for pattern in GIFT_PATTERNS:
        for m in pattern.finditer(text or ""):
            what = m.group("what").strip(" ,:-'\"")
            if _NOT_A_THING.match(what) or not 1 <= len(what.split()) <= 10:
                continue
            if _SOMEONE_ELSES.search(text[:m.start("who")]) and m.group("who").lower() in ALIASES:
                continue  # "Sam's mom", "his sister": their family, not the user's
            what = re.sub(r"^(?:that|those)\s+", "the ", what, flags=re.IGNORECASE)
            out.append((m.group("who").strip(), what))
    seen: set[tuple[str, str]] = set()
    return [(w, i) for w, i in out if (w.lower(), _idea_key(i)) not in seen and not seen.add((w.lower(), _idea_key(i)))]


_EVENTS = (r"surgery|procedure|interview|half[- ]marathon|marathon|race|5k|10k|triathlon|exam|test|finals|boards|"
           r"graduation|wedding|recital|game|audition|tryouts?|presentation|first day|new job")
_MOMENT = re.compile(
    r"\b(?P<who>(?:my )?[a-z]{2,20})(?:'s| has(?: got)?| is (?:having|running|taking|starting|getting)| starts|"
    r" takes| runs| got)\s+(?:(?:a|an|her|his|their|the|another)\s+)?"
    r"(?P<what>(?:[a-z]+ ){0,2}?(?:" + _EVENTS + r"))(?:\s+is)?\s+(?:" + DUE_WORDS.pattern + r")", re.I)
_VAGUE = re.compile(r"\bnext\b|week", re.I)


def detect_moments(text: str, today: date) -> list[tuple[str, str, date]]:
    """Dated moments in the user's own words: [(who as said, what, the day)]. A hedge, a question or a day that could mean
    two things ("next Friday", "this weekend") saves nothing."""
    out = []
    for sentence in re.split(r"(?<=[.!?;])\s+", (text or "").replace("\u2019", "'")):
        if sentence.endswith("?") or HEDGE.search(sentence):
            continue
        for m in _MOMENT.finditer(sentence):
            day = None if _VAGUE.search(m.group(0)) else due_date(m.group(m.lastindex), today)
            if day is not None:
                out.append((m.group("who"), m.group("what"), day))
    return out


def next_birthday(mmdd: str, today: date) -> date | None:
    if not mmdd:
        return None
    month, day = int(mmdd[:2]), int(mmdd[3:])
    for year in (today.year, today.year + 1, today.year + 2):
        try:
            when = date(year, month, day)
        except ValueError:  # Feb 29 outside a leap year: Feb 28
            when = date(year, 2, 28)
        if when >= today:
            return when
    return None


class People:
    def __init__(self, db: Any, clock: Any, seed: tuple[tuple[str, str], ...] | None = None) -> None:
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)
        if not self.db.one("SELECT id FROM people LIMIT 1"):
            for name, relation in (SEED if seed is None else seed):
                self._insert(name, relation)

    def _today(self) -> date:
        return self.clock.now().date()

    def _insert(self, name: str, relation: str = "") -> int:
        now = time.time()
        cur = self.db.execute("INSERT INTO people(name, relation, created_at, updated_at) VALUES(?,?,?,?)",
                              (name, relation[:60], now, now))
        return int(cur.lastrowid)

    # ------------------------------------------------------------------ lookups
    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        """"What's my sister's name?", from the relations saved here; "when is Nia's birthday?", from her card. Nothing saved: the model's."""
        if person and (b := re.fullmatch(r"(?:when(?:'s| is)|what day is) (?:my )?([a-z]+)'s (?:birthday|bday)",
                                         text.strip().rstrip(".?!").replace("\u2019", "'"), re.I)):
            row = self.find(b[1])
            nxt = next_birthday(row["birthday"], self._today()) if row else None
            if nxt is None:
                return None
            left = (nxt - self._today()).days
            when = "today" if not left else "tomorrow" if left == 1 else f"in {left} days"
            return f"{row['name']}'s birthday is {nxt:%B} {nxt.day}, {when}.", "people"
        m = re.fullmatch(r"what(?:'s| is) my (mom|mother|sister|girlfriend)'?s name",
                         text.strip().rstrip(".?!").replace("\u2019", "'"), re.I)
        if not m or not person:
            return None
        relation = "mom" if m[1].lower() == "mother" else m[1].lower()
        names = [r["name"] for r in self.db.query("SELECT name FROM people WHERE lower(relation)=?", (relation,))]
        return (f"Your {relation} is {names[0]}.", "people") if len(names) == 1 else None

    def find(self, ref: str | int) -> dict[str, Any] | None:
        """By id, name, first name or a family word ("mom")."""
        if isinstance(ref, int) or str(ref).isdigit():
            return self.db.one("SELECT * FROM people WHERE id=?", (int(ref),))
        name = " ".join(str(ref or "").split())
        name = ALIASES.get(name.lower(), name)
        if not name:
            return None
        row = self.db.one("SELECT * FROM people WHERE name=?", (name,))
        if row is None:
            fits = self._first_name(name)
            if fits:  # two people fit: nobody, rather than a guess
                return fits[0] if len(fits) == 1 else None
            row = self.db.one("SELECT * FROM people WHERE lower(relation)=? LIMIT 1", (name.lower(),))
        return row

    def _first_name(self, name: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM people WHERE name LIKE ? ORDER BY id", (f"{name} %",))

    def _ask_which(self, ref: str | int) -> None:
        name = " ".join(str(ref or "").split())
        fits = [] if not name or name.isdigit() else self._first_name(name)
        if len(fits) > 1:
            raise ValueError(f"which {name}? {', '.join(r['name'] for r in fits)}")

    def _need(self, ref: str | int) -> dict[str, Any]:
        row = self.find(ref)
        if row is None:
            self._ask_which(ref)
            raise KeyError(f"no one called {ref!r} in your people yet")
        return row

    def card(self, row: dict[str, Any]) -> dict[str, Any]:
        today = self._today()
        notes = self.db.query("SELECT id, kind, text, day, done, created_at FROM person_notes WHERE person_id=? "
                              "ORDER BY day DESC, id DESC", (row["id"],))
        talked = [n for n in notes if n["kind"] == "talked"]
        last = date.fromisoformat(talked[0]["day"]) if talked else None
        nxt = next_birthday(row["birthday"], today)
        since = (today - last).days if last else None
        moments = sorted((n for n in notes if n["kind"] == "moment"
                          and n["day"] >= (today - timedelta(days=1)).isoformat()), key=lambda n: n["day"])
        dated = [{**m, "text": f"{date.fromisoformat(m['day']):%b %d} · {m['text']}"} for m in moments]
        return {
            "id": row["id"], "name": row["name"], "relation": row["relation"], "birthday": row["birthday"],
            "notes": row["notes"], "touch_days": row["touch_days"],
            "next_birthday": nxt.isoformat() if nxt else "", "birthday_in": (nxt - today).days if nxt else None,
            "gifts": [n for n in notes if n["kind"] == "gift" and not n["done"]],
            "given": [n for n in notes if n["kind"] == "gift" and n["done"]][:5],
            # what's coming leads the card's list of details, dated
            "jots": dated + [n for n in notes if n["kind"] == "note"][:8],
            "moments": moments,
            "last_talked": last.isoformat() if last else "", "days_since_talked": since,
            "overdue": bool(row["touch_days"] and (since is None or since > row["touch_days"])),
        }

    def list(self) -> list[dict[str, Any]]:
        cards = [self.card(r) for r in self.db.query("SELECT * FROM people ORDER BY id")]
        # birthdays soonest first, then the rest in the order they were added
        return sorted(cards, key=lambda c: (c["birthday_in"] if c["birthday_in"] is not None and c["birthday_in"] <= 30
                                            else 999, c["id"]))

    def get(self, ref: str | int) -> dict[str, Any]:
        return self.card(self._need(ref))

    # ------------------------------------------------------------------ changes
    def upsert(self, name: str, relation: str | None = None, birthday: str | None = None, notes: str | None = None,
               touch_days: int | None = None) -> dict[str, Any]:
        name = " ".join((name or "").split())[:60]
        if len(name) < 2:
            raise ValueError("who is it?")
        row = self.find(name)
        if row is None:
            self._ask_which(name)
        pid = int(row["id"]) if row else self._insert(name.title() if name.islower() else name)
        sets: dict[str, Any] = {}
        if relation is not None:
            sets["relation"] = relation.strip()[:60]
        if birthday is not None:
            sets["birthday"] = parse_birthday(birthday)
        if notes is not None:
            sets["notes"] = " ".join(notes.split())[:500]
        if touch_days is not None:
            sets["touch_days"] = max(0, min(int(touch_days), 365))
        if sets:
            cols = ", ".join(f"{k}=?" for k in sets)
            self.db.execute(f"UPDATE people SET {cols}, updated_at=? WHERE id=?", (*sets.values(), time.time(), pid))
        return self.get(pid)

    def add_note(self, ref: str | int, kind: str, text: str = "", day: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        person = self._need(ref)
        text = " ".join((text or "").split())[:300]
        if kind != "talked" and len(text) < 2:
            raise ValueError("what's the idea?" if kind == "gift" else "what's the note?")
        if kind == "moment" and not day:
            raise ValueError("which day is it?")
        when = date.fromisoformat(day) if day else self._today()
        if kind == "moment":
            self._save_moment(person["id"], text, when)
            return self.get(person["id"])
        if when > self._today():
            raise ValueError("that day hasn't happened yet")
        if kind == "gift" and self._has_gift(person["id"], text):
            return self.get(person["id"])  # already saved (Basil caught it, or the user said it twice)
        self.db.execute("INSERT INTO person_notes(person_id, kind, text, day, created_at) VALUES(?,?,?,?,?)",
                        (person["id"], kind, text, when.isoformat(), time.time()))
        return self.get(person["id"])

    def _save_moment(self, person_id: int, text: str, when: date) -> None:
        """One row per upcoming thing: said again it changes nothing, said with a new day it moves."""
        key = _idea_key(text)
        for row in self.db.query("SELECT id, text FROM person_notes WHERE person_id=? AND kind='moment' AND day>=?",
                                 (person_id, self._today().isoformat())):
            old = _idea_key(row["text"])
            if old and key and (old in key or key in old):
                self.db.execute("UPDATE person_notes SET day=? WHERE id=?", (when.isoformat(), row["id"]))
                return
        self.db.execute("INSERT INTO person_notes(person_id, kind, text, day, created_at) VALUES(?,?,?,?,?)",
                        (person_id, "moment", text, when.isoformat(), self.clock.now().timestamp()))

    def observe_moments(self, text: str, source: str = "chat", session: str = "console") -> list[dict[str, Any]]:
        """Quietly save a dated moment the user mentions about one of his people (same rules as gift ideas)."""
        from ..security import PERSON_SOURCES

        if source not in PERSON_SOURCES or session.startswith("zz-test"):
            return []
        saved = []
        for who, what, day in detect_moments(text, self._today()):
            row = self.find(who)
            if row is not None:
                self._save_moment(row["id"], what, day)
                saved.append({"name": row["name"], "what": what, "day": day.isoformat()})
        return saved

    def _has_gift(self, person_id: int, text: str) -> bool:
        key = _idea_key(text)
        if not key:
            return False
        for row in self.db.query("SELECT text FROM person_notes WHERE person_id=? AND kind='gift'", (person_id,)):
            old = _idea_key(row["text"])
            if old and (old == key or old in key or key in old):
                return True
        return False

    def gift_mentions(self, text: str) -> list[dict[str, Any]]:
        """Gift ideas in what the user just said, for people he has: [{'name', 'idea', 'new'}]. Saves nothing."""
        out = []
        for who, idea in detect_gifts(text):
            row = self.find(who)
            if row is None or who.lower() in ("i", "we", "you", "he", "she", "they", "someone", "everyone"):
                continue
            out.append({"name": row["name"], "id": row["id"], "idea": idea,
                        "new": not self._has_gift(row["id"], idea)})
        return out

    def observe_gifts(self, text: str, source: str = "chat", session: str = "console") -> list[dict[str, Any]]:
        """Quietly save gift ideas the user mentions in passing to that person's card. Only the user's own words (chat,
        voice, HUD), never a test session, never someone who isn't already one of his people, no duplicates."""
        from ..security import PERSON_SOURCES

        if source not in PERSON_SOURCES or session.startswith("zz-test"):
            return []
        saved = []
        for hit in self.gift_mentions(text):
            if hit["new"]:
                self.add_note(hit["id"], "gift", hit["idea"])
                saved.append({"name": hit["name"], "idea": hit["idea"]})
        return saved

    def gift_given(self, note_id: int) -> bool:
        # the day it was given, not the day the idea was saved: the gift radar reads it
        return self.db.execute("UPDATE person_notes SET done=1, day=? WHERE id=? AND kind='gift'",
                               (self._today().isoformat(), note_id)).rowcount > 0

    def delete_note(self, note_id: int) -> bool:
        return self.db.execute("DELETE FROM person_notes WHERE id=?", (note_id,)).rowcount > 0

    def remove(self, ref: str | int) -> bool:
        person = self._need(ref)
        with self.db.transaction():  # the person and their notes go together
            self.db.execute("DELETE FROM person_notes WHERE person_id=?", (person["id"],))
            return self.db.execute("DELETE FROM people WHERE id=?", (person["id"],)).rowcount > 0

    # ------------------------------------------------------------------ what surfaces by itself
    def attention(self, birthday_days: int = 7) -> list[dict[str, Any]]:
        """Birthdays inside a week, stay-in-touch rhythms the user set that have lapsed, and moments he told Basil about
        from the day before to the day after. Nothing else."""
        out: list[dict[str, Any]] = []
        today = self._today()
        for c in self.list():
            for m in c["moments"]:
                left = (date.fromisoformat(m["day"]) - today).days
                if left > 1:
                    continue
                told = date.fromtimestamp(m["created_at"])
                line = f"{c['name']}'s {m['text']} " + ("was yesterday" if left < 0 else
                                                         "is today" if left == 0 else "is tomorrow")
                if told < today:
                    line += f" (you mentioned it {told:%b} {told.day})"
                out.append({"key": f"moment:{m['id']}:{m['day']}:{left}", "kind": "moment", "person": c["name"],
                            "days": left, "text": line + ".", "rank": 2})
            left = c["birthday_in"]
            if left is not None and left <= birthday_days:
                when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
                ideas = [g["text"] for g in c["gifts"][:3]]
                gift = f" Gift ideas you mentioned: {'; '.join(ideas)}." if ideas else " No gift ideas saved yet."
                if left == 0:
                    gift = ""
                out.append({"key": f"bday:{c['id']}:{c['next_birthday']}", "kind": "birthday", "person": c["name"],
                            "days": left, "text": f"{c['name']}'s birthday is {when}.{gift}".strip(),
                            "rank": 1 if left <= 1 else 3})
            if c["overdue"]:
                since = c["days_since_talked"]
                ago = f"{since} days since you last talked" if since is not None else "no talk logged yet"
                out.append({"key": f"touch:{c['id']}:{c['last_talked']}", "kind": "touch", "person": c["name"],
                            "days": since, "text": f"{c['name']}: {ago} (you wanted every {c['touch_days']}).",
                            "rank": 6})
        return sorted(out, key=lambda i: i["rank"])

    def context_line(self) -> str:
        """For the model: who's who in one line, so 'mom' and 'Nia' resolve without a tool call."""
        names = [f"{r['name']} ({r['relation']})" if r["relation"] else r["name"]
                 for r in self.db.query("SELECT name, relation FROM people ORDER BY id LIMIT 12")]
        return ("the user's people: " + ", ".join(names) + ". Use people_* tools for birthdays, gift ideas and when he "
                "last talked to someone.") if names else ""


def register_people_tools(registry: Any, people: People) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def _owner(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def people_list(a: dict[str, Any], c: Any) -> Any:
        return {"people": people.list(), "attention": people.attention()}

    async def person_get(a: dict[str, Any], c: Any) -> Any:
        return people.get(a["name"])

    async def person_update(a: dict[str, Any], c: Any) -> Any:
        if not _owner(c):  # what the user says about his people comes from the user, never from mail or a web page
            return {"error": "people are only updated from the user's own conversation"}
        return people.upsert(a["name"], a.get("relation"), a.get("birthday"), a.get("notes"), a.get("touch_days"))

    async def person_note(a: dict[str, Any], c: Any) -> Any:
        if not _owner(c):
            return {"error": "people are only updated from the user's own conversation"}
        return people.add_note(a["name"], a.get("kind", "note"), a.get("text", ""), a.get("day", ""))

    registry.register(Tool(
        "people_list", "the user's people (Sam, his mom Pat, his sister Nia, friends): relation, birthday, gift "
        "ideas, when he last talked to them, plus anything that needs attention (a birthday this week).",
        obj_schema({}), people_list, category="memory"))
    registry.register(Tool(
        "person_get", "One person's card by name or family word ('mom'): birthday, gift ideas, notes, last talked.",
        obj_schema({"name": {"type": "string", "minLength": 2}}, ["name"]), person_get, category="memory"))
    registry.register(Tool(
        "person_update", "Add someone or change their details when the user tells you: relation, birthday ('March 14', "
        "month and day only), a short note, or touch_days (how often he wants to stay in touch; 0 turns it off; only "
        "set it when he asks).",
        obj_schema({"name": {"type": "string", "minLength": 2}, "relation": {"type": "string"},
                    "birthday": {"type": "string"}, "notes": {"type": "string", "maxLength": 500},
                    "touch_days": {"type": "integer", "minimum": 0, "maximum": 365}}, ["name"]),
        person_update, category="memory"))
    registry.register(Tool(
        "person_note", "Save something about a person when the user mentions it: kind 'gift' for a gift idea ('Nia wants a "
        "Stanley tumbler'), 'note' for a detail worth remembering, 'talked' when he says he talked to, called or saw "
        "them (day defaults to today), 'moment' for something coming up for them (a race, surgery, new job: text is "
        "the thing, day is when it happens).",
        obj_schema({"name": {"type": "string", "minLength": 2}, "kind": {"type": "string", "enum": list(KINDS)},
                    "text": {"type": "string", "maxLength": 300}, "day": {"type": "string", "description": "YYYY-MM-DD"}},
                   ["name", "kind"]), person_note, category="memory"))
