"""Brain dump: The user holds the mic on his phone and rambles; Basil sorts it into tasks, reminders, notes and
moments, shows him the sort, and files everything with one tap.

* ``sort(text)`` asks Claude once with a strict JSON schema. Without an API key (or if the model call fails)
  a local rule sorter does the job, so a dump is never lost. Nothing is saved yet: the HUD shows the sort and
  The user can flip a kind or drop a line first.
* ``save(items)`` files each line where it lives: tasks become open loops ("I owe ..."), reminders go to the
  reminder service with their time, notes are appended to today's ``notes/brain-dump-YYYY-MM-DD.md`` in the
  workspace, and moments go to Us. The raw dump is kept in that note too, so nothing he said disappears.
* Every saved line is the user's own words, lightly trimmed. No advice, motivation or invented facts get in.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from ..tools.reminders import WRITTEN, parse_when

log = logging.getLogger(__name__)
KINDS = ("task", "reminder", "note", "moment")
MAX_CHARS = 6000
MAX_ITEMS = 25

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"kind": {"type": "string", "enum": list(KINDS)},
                       "text": {"type": "string"},
                       "when": {"type": "string", "description": "for reminders and dated tasks: when, as said"},
                       "who": {"type": "string", "description": "the person a task is for, if named"}},
        "required": ["kind", "text", "when", "who"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}
SYSTEM = (
    "The user just did a spoken brain dump: a messy, rambling transcript. Sort every distinct thing he said into "
    "items. kind is one of: task (something he has to do, no fixed time), reminder (something tied to a time "
    "or date: put the time in 'when' exactly as he said it, like 'tomorrow at 9' or 'friday at 6pm'), note "
    "(an idea, fact or thought to keep), moment (something good or meaningful that happened, worth "
    "remembering). Write each text in the user's own words, trimmed into one clean line that starts with a verb "
    "for tasks and reminders. Put a named person in 'who' when a task is for or about them. Leave out filler "
    "('um', 'okay so'), repeats and anything not actually said. Never add advice, motivation or new facts. "
    "Empty strings for unused fields.")

FILLER = re.compile(r"^(?:(?:um+|uh+|okay|ok|so|and|like|also|then|oh|yeah|basically|anyway)[\s,]+)+", re.I)
REMIND = re.compile(r"\bremind me\b|\b(?:at|by)\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?\b|\b(?:tomorrow|tonight|"
                    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
TASK = re.compile(r"\b(?:i (?:need|have|got|gotta|should|must|want) to|i gotta|i need|need to|have to|"
                  r"don't forget to|gotta|i should|i'll|i will|to do)\b", re.I)
MOMENT = re.compile(r"\b(?:today was|it was (?:great|amazing|awesome|fun|cool)|i loved|so proud|best part|"
                    r"felt (?:great|good|amazing)|we had (?:a|an) (?:great|good|amazing)|finally (?:got|did|finished))\b", re.I)
WHEN = re.compile(r"\b(?:in \d+ (?:minutes?|hours?|days?)|(?:tomorrow|tonight|today|(?:next )?(?:monday|tuesday|"
                  r"wednesday|thursday|friday|saturday|sunday))(?: (?:morning|afternoon|evening|night))?"
                  r"(?: at \d{1,2}(?::\d{2})?\s*(?:am|pm)?)?|at \d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", re.I)
FLUFF = re.compile(r"\b(take a (short )?break|stay focused|reward yourself|breathe|stay positive|"
                   r"you('ve| have) got this|believe in yourself|drink (some )?water)\b", re.I)
LEAD = re.compile(r"^(?:remind me to|remind me|don't forget to|i (?:need|have|got|gotta|should|must|want) to|"
                  r"i gotta|need to|have to|gotta|i should|i'll|i will)\s+", re.I)


def _text_of(message: Any) -> str:
    content = message.get("content") if isinstance(message, dict) else getattr(message, "content", [])
    return "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or ""
                   for b in content or [] if (b.get("type") if isinstance(b, dict) else getattr(b, "type", "")) == "text")


def _clean_line(text: str) -> str:
    text = " ".join(str(text or "").split()).strip(" ,.;-")
    text = FILLER.sub("", text).strip(" ,.;-")
    return text[:200]


def clean_items(raw: list[Any], said: str | None = None) -> list[dict[str, str]]:
    """Keep well-formed items in the user's words; drop blanks and repeats. ``said`` is what the user said, given when a
    model sorted it: advice the model added that isn't in his words is dropped. His own lines are never filtered."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in raw or []:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind") or "note").lower()
        if kind not in KINDS:
            kind = "note"
        text = _clean_line(str(it.get("text") or ""))
        if len(text) < 3 or text.lower() in seen:
            continue
        fluff = FLUFF.search(text)
        if fluff and said is not None and fluff.group(0).lower() not in said.lower():
            continue
        seen.add(text.lower())
        when = " ".join(str(it.get("when") or "").split())[:60]
        if kind == "reminder" and not when:
            kind = "task"  # a reminder with no time is just a task
        out.append({"kind": kind, "text": text[0].upper() + text[1:], "when": when,
                    "who": " ".join(str(it.get("who") or "").split())[:60]})
    return out[:MAX_ITEMS]


def written_at(ms: Any, now: datetime) -> datetime | None:
    """The time a phone put on a message, when it waited over a minute (and at most 30 days: a wrong clock is ignored)."""
    if not isinstance(ms, (int, float)) or not 60 < now.timestamp() - ms / 1000 < 30 * 86400:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=now.tzinfo)


def local_sort(text: str) -> list[dict[str, str]]:
    """The offline sorter: split into sentences and sort each by what it says."""
    parts = re.split(r"(?<=[.!?])\s+|\n+|\s*;\s*|,?\s+\b(?:and also|also|and then|oh and)\b\s+", text or "")
    items = []
    for p in parts:
        line = _clean_line(p)
        if len(line) < 3:
            continue
        when_m = WHEN.search(line)
        if REMIND.search(line) and when_m:
            kind, when = "reminder", when_m.group(0)
            line = _clean_line(WHEN.sub("", line))
        elif MOMENT.search(line):
            kind, when = "moment", ""
        elif TASK.search(line):
            kind, when = "task", ""
        else:
            kind, when = "note", ""
        if kind in ("task", "reminder"):
            line = LEAD.sub("", line)
        items.append({"kind": kind, "text": line, "when": when, "who": ""})
    return clean_items(items)


# the car: said once, filed, one short line back. "note to self" stays the journal's (lessons)
# "Capture this: ..." is what a phone sends for a note written while the PC was away (hud/src/outbox.ts CAPTURE)
MEMO = re.compile(r"(?:capture this(?=:)|(?:take|save|make|record) (?:a )?(?:voice )?memo|(?:voice )?memo(?!\s+(?:from|about|on|app|pad|is|was)\b))"
                  r"(?:\s*[,:.]|\s+that\b|\s+saying\b)?\s+(?P<msg>.+)", re.I)
# right after a memo reminder: "make that Friday". A clock time said wins, else the old one stays
MOVE = re.compile(r"(?:no,? )?(?:make|move|change) (?:that|it) (?:to |for )?(?P<when>.+)", re.I)
# read back: the count for anyone, the words only where private() says so
ASKED = re.compile(r"(?:what (?:did|have) i memo(?:ed)?|(?:(?:read|tell) (?:me )?(?:back )?|what (?:are|were) )?"
                   r"(?:my|today'?s) memos)(?: (?:from )?today)?[?.]?", re.I)
LAST_MEMO = re.compile(r"(?:(?:read|tell) (?:me )?(?:back )?|what (?:was|is) |what did )?"
                       r"(?:my (?:last|latest|newest) (?:voice )?memo(?: say)?)[?.]?", re.I)
SAYS_TIME = re.compile(r"\bat \d|\d\s*[ap]\.?m\b|\d:\d\d|\bin \d|\b(?:noon|midnight|morning|afternoon|evening|night|tonight)\b", re.I)
FIX_S = 600
# "note that the furnace filter is 16 by 25" / "what did I note about the furnace". "note to self" stays the journal's
NOTE = re.compile(r"(?:(?:make|take|save|add) a note(?:\s*[,:.]|\s+that\b|\s+saying\b)?|note(?:\s*[,:]|\s+that\b))"
                  r"\s+(?!(?:to|of|for|on|in|about)\b)(?P<msg>.+)", re.I)
NOTED = re.compile(r"(?:what did i (?:note|make a note) (?:about|on)\s+(?:(?:the|my|a)\s+)?(?P<topic>.+?)"
                   r"|(?:do i have (?:a |any )?|(?:find|show)(?: me)? (?:my |the )?)notes? (?:about|on)\s+(?:(?:the|my|a)\s+)?(?P<about>.+?)"
                   r"|(?:read(?: me)?|what are|what's in) my notes)[?.]?", re.I)
LAST_NOTE = re.compile(r"(?:(?:read|tell) (?:me )?(?:back )?|what(?:'s| was| is) )my (?:last|latest|newest) note[?.]?", re.I)
FORGET = re.compile(r"(?:delete|forget|remove|erase|drop) (?:(?:my|the|that) (?:last|latest|newest) note"
                    r"|(?:my|the) note (?:about|on) (?:(?:the|my|a) )?(?P<topic>.+?))[?.]?", re.I)
COUNT = re.compile(r"how many notes (?:do i have|have i (?:got|made|taken|saved))[?.]?", re.I)
# "how many notes did I take today", "read my notes from yesterday", "what did I note yesterday"
NOTES_DAY = re.compile(r"(?:(?P<count>how many notes did i (?:take|make|save|add) (?P<day>today|yesterday))"
                       r"|what (?:notes did i (?:take|make|save|add)|did i note(?: down)?) (?P<day2>today|yesterday)"
                       r"|(?:read(?: me)?|what are) (?:my notes from (?P<day3>today|yesterday)|(?P<day4>today|yesterday)'s notes))[?.]?", re.I)
NOTES_KEY = "braindump.notes"
# "what's the filter size" after "note that the filter size is 16 by 20": only a note that opens with those words
ASKED_FACT = re.compile(r"(?:what(?:'s| is| are)|what was) (?:the |my )?(?P<subject>[a-z][a-z0-9' -]{2,40}?)[?.]?", re.I)
# "I lent Sam my drill" ... "who has my drill" ... "I got my drill back". A name, never a pronoun
_WHO = r"(?!(?:i|he|she|they|we|it|you|him|her|them|someone|somebody)\b)(?P<who>(?:my )?[a-z]{2,20})"
_ITEM = r"(?P<item>[a-z0-9' -]{2,30}?)"
_WHEN = r"(?: (?:today|yesterday|last night|this (?:morning|afternoon|evening)))?[.!]?"
LENT = (re.compile(rf"i (?:just )?(?:lent|loaned) {_WHO} my {_ITEM}{_WHEN}", re.I),
        re.compile(rf"i (?:just )?(?:lent|loaned) my {_ITEM} to {_WHO}{_WHEN}", re.I),
        re.compile(rf"{_WHO} (?:just )?borrowed my {_ITEM}{_WHEN}", re.I))
WHO_HAS = re.compile(rf"(?:who (?:has|borrowed|did i (?:lend|loan)) my {_ITEM}(?: to)?|where(?:'s| is) my (?P<gone>[a-z0-9' -]{{2,30}}?))[?.]?", re.I)
ALL_LENT = re.compile(r"(?:what (?:did|have) i (?:lend|lent|loan|loaned)(?: out)?|who has my (?:stuff|things))[?.]?", re.I)
GOT_BACK = re.compile(rf"(?:i got my {_ITEM} back(?: from [a-z ]{{2,20}})?|(?:my )?[a-z]{{2,20}} (?:gave|brought|returned) "
                      r"(?:me )?(?:back )?my (?P<back>[a-z0-9' -]{2,30}?)(?: back)?)" + _WHEN, re.I)
LENT_KEY = "braindump.lent"
# "I owe Sam 20 dollars" ... "how much do I owe Sam", "who owes me money", "Sam paid me back". Cents per name;
# above zero they owe the user. Money words or a bare number at the end, so "I owe Sam a call" stays talk
_AMOUNT = r"(?P<amount>\$\d{1,5}(?:\.\d\d)?|\d{1,5}(?:\.\d\d)? ?(?:dollars|bucks)|\d{1,5}(?:\.\d\d)?(?=(?: for |[.!]?$)))"
_FOR = r"(?: for [a-z0-9' -]{2,30}?)?[.!]?"
I_OWE = re.compile(rf"i owe {_WHO} {_AMOUNT}{_FOR}", re.I)
OWES_ME = re.compile(rf"{_WHO} owes me {_AMOUNT}{_FOR}", re.I)
SETTLED = re.compile(rf"(?:i (?:just )?paid {_WHO} back|(?P<them>(?:my )?[a-z]{{2,20}}) (?:just )?paid me back){_WHEN}", re.I)
OWE_ONE = re.compile(r"(?:(?:how much|what) do i owe (?P<mine>(?:my )?[a-z]{2,20})"
                     r"|(?:how much|what) does (?P<theirs>(?:my )?[a-z]{2,20}) owe me)[?.]?", re.I)
OWE_ALL = re.compile(r"(?:(?P<they>who owes me(?: money)?)|who do i owe(?: money)?|how much (?:money )?(?:do i owe|am i owed))[?.]?", re.I)
OWE_KEY = "braindump.owed"


def _who(said: str) -> str:
    return said.lower() if said.lower().startswith("my ") else said.title()


def _owes(who: str, cents: int) -> str:
    who = who.replace("my ", "your ")
    money = f"${abs(cents) / 100:,.2f}".removesuffix(".00")
    return f"{who[0].upper()}{who[1:]} owes you {money}." if cents > 0 else f"You owe {who} {money}."
# "I watered the plants" ... "did I water the plants today", "when did I last mow the lawn". A fixed list, so
# ordinary talk ("I did the math") stays talk
CHORES = {f"{base} the {thing}": f"{past} the {thing}" for base, past, things in (
    ("water", "watered", "plants lawn garden"), ("mow", "mowed", "lawn"), ("take out", "took out", "trash recycling"),
    ("take", "took", "vitamins medicine meds creatine"), ("do", "did", "dishes laundry"),
    ("wash", "washed", "sheets towels car"), ("change", "changed", "oil sheets"),
    ("clean", "cleaned", "bathroom kitchen house gutters")) for thing in things.split()}
CHORES |= {"change the air filter": "changed the air filter", "get a haircut": "got a haircut", "pay the rent": "paid the rent", "fill up the car": "filled up the car"}
_PAST = {past: base for base, past in CHORES.items()}
_DO = "|".join(CHORES)
_DONE = "|".join(_PAST)
CHORE_SAID = re.compile(rf"i (?:just |already )?(?P<past>{_DONE})(?: (?:just now|today|tonight|this morning|(?P<yday>yesterday|last night)))?[.!]?", re.I)
CHORE_TODAY = re.compile(rf"(?:did|have) i (?:already )?(?:(?P<base>{_DO})|(?P<past>{_DONE}))(?: (?:today|yet|yet today|already))?[?.]?", re.I)
CHORE_LAST = re.compile(rf"(?:when did i (?:last )?(?:(?P<base>{_DO})|(?P<past>{_DONE}))(?: last)?"
                        rf"|how long (?:has it been |is it )?since i (?P<since>{_DONE}))[?.]?", re.I)
CHORE_KEY = "braindump.chores"


def _chore_words(t: str) -> str:
    """"took my garbage out" as the list spells it: "took out the trash"."""
    t = re.sub(r"\bgarbage\b", "trash", t, flags=re.I)
    t = re.sub(r"\b(took|take) (?:the|my) (trash|recycling) out\b", r"\1 out the \2", t, flags=re.I)
    t = re.sub(r"^when was my last haircut\b", "when did i last get a haircut", t, flags=re.I)
    t = re.sub(r"\b(fill|filled) (?:up (?:on gas|the gas(?: tank)?)|(?:the|my) (?:car|truck|tank) up)\b", r"\1 up the car", t, flags=re.I)
    return re.sub(r"\bmy\b", "the", t, flags=re.I)


class BrainDump:
    def __init__(self, db: Any, clock: Any, brain: Any = None, *, loops: Any = None, reminders: Any = None,
                 workspace: Any = None, bond: Any = None, model: str = "") -> None:
        self.db = db
        self.clock = clock
        self.undo: Any = None  # set by the app
        self.private: Any = None  # set by the app: async () -> may the words be said here? Unset is no
        self.last_reminder: tuple[int, datetime] | None = None  # (id, when the memo was said)
        self.brain = brain
        self.loops = loops
        self.reminders = reminders
        self.workspace = workspace
        self.bond = bond
        self.model = model

    async def sort(self, text: str) -> dict[str, Any]:
        text = " ".join(str(text or "").split())[:MAX_CHARS]
        if not text:
            raise ValueError("say what's on your mind")
        items: list[dict[str, str]] = []
        by = "local"
        if self.brain is not None and getattr(self.brain, "available", False):
            try:
                items = await self._model_sort(text)
                by = "claude"
            except Exception:  # noqa: BLE001
                log.warning("brain dump: model sort failed, using the local sorter", exc_info=True)
        if not items:
            items, by = local_sort(text), "local"
        if not items:  # never lose a dump: keep it whole as one note
            items = [{"kind": "note", "text": text[:200], "when": "", "who": ""}]
        return {"text": text, "items": items, "sorted_by": by,
                "counts": {k: sum(1 for i in items if i["kind"] == k) for k in KINDS}}

    async def _model_sort(self, text: str) -> list[dict[str, str]]:
        from ..brain.replies import room

        now = self.clock.now()
        kwargs: dict[str, Any] = {
            "model": self.model or getattr(getattr(self.brain, "settings", None), "model", "") or "claude-opus-5-5",
            "max_tokens": room(3000), "system": SYSTEM,  # the sorted lines, plus room for the model to think first
            "messages": [{"role": "user", "content": f"It's {now.strftime('%A %b %d, %I:%M %p')}.\n\nTranscript: {text}"}],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        }
        async with self.brain.client.beta.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(kwargs["model"], message.get("usage") if isinstance(message, dict)
                              else getattr(message, "usage", None), "braindump")
            except Exception:  # noqa: BLE001
                log.debug("usage ledger record failed", exc_info=True)
        stop = message.get("stop_reason") if isinstance(message, dict) else getattr(message, "stop_reason", "")
        if stop == "refusal":
            return []
        try:
            return clean_items(json.loads(_text_of(message) or "{}").get("items") or [], said=text)
        except json.JSONDecodeError:
            return []

    async def save(self, items: list[dict[str, Any]], raw: str = "") -> dict[str, Any]:
        """File each line where it lives. A reminder whose time can't be read is kept as a task instead,
        with the time in its text, so nothing is dropped."""
        items = clean_items(items)
        if not items:
            raise ValueError("nothing to save")
        now = self.clock.now()
        written = WRITTEN.get()
        late = f", written {written:%b} {written.day}" if written else ""  # beside a time that is kept as words
        saved: list[dict[str, Any]] = []
        notes: list[str] = []
        for it in items:
            kind, text = it["kind"], it["text"]
            try:
                if kind == "reminder" and self.reminders is not None:
                    try:
                        r = self.reminders.add(text, parse_when(it["when"], written or now))
                        saved.append({**it, "id": r["id"], "due": r["due"], "where": "Reminders"})
                        continue
                    except ValueError:
                        kind, text = "task", f"{text} ({it['when']}{late})"
                if kind == "task" and self.loops is not None:
                    due = ""
                    if it["kind"] == "task" and it["when"]:  # "by Friday" is the date it's due
                        try:
                            due = parse_when(it["when"], written or now).date().isoformat()
                        except ValueError:
                            text = f"{text} ({it['when']}{late})"
                    lp = await self.loops.add(text, it.get("who") or "", "i_owe", due)
                    saved.append({**it, "kind": "task", "text": text, "id": lp.get("id"), "where": "Open loops"})
                    continue
                if kind == "moment" and self.bond is not None:
                    self.bond.add_moment(text)
                    saved.append({**it, "where": "Us"})
                    continue
                notes.append(text)
                saved.append({**it, "kind": "note", "where": "Notes"})
            except Exception:  # noqa: BLE001
                log.warning("brain dump: couldn't file %r, kept as a note", text, exc_info=True)
                notes.append(text)
                saved.append({**it, "kind": "note", "where": "Notes"})
        path = ""
        if self.workspace is not None and (notes or raw.strip()):
            block = [f"## {now.strftime('%I:%M %p').lstrip('0')}"] + [f"- {n}" for n in notes]
            if raw.strip():
                block += ["", f"> {' '.join(raw.split())[:MAX_CHARS]}"]
            path = self.workspace.append(f"notes/brain-dump-{now.date().isoformat()}.md",
                                         "\n".join(block) + "\n")["path"]
        self._log(len(saved))
        return {"saved": saved, "note_path": path,
                "counts": {k: sum(1 for s in saved if s["kind"] == k) for k in KINDS}}

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """"Memo, call Dave tomorrow at 9": filed with the local sorter, no model call and nothing to look at."""
        if not person:
            return None
        if ASKED.fullmatch(t):
            return await self._read_back(), "memo_read"
        if LAST_MEMO.fullmatch(t):
            return await self._last_memo(), "memo_read"
        if n := NOTE.fullmatch(t):
            return await self._note(n.group("msg").strip())
        if n := NOTED.fullmatch(t):
            return await self._recall(n.group("topic") or n.group("about"))
        if n := NOTES_DAY.fullmatch(t):
            day = next(v for k, v in n.groupdict().items() if k.startswith("day") and v).lower()
            on = (self.clock.now().date() - timedelta(days=day == "yesterday")).isoformat()
            mine = [x for x in self._notes() if x["at"].startswith(on)]
            if n.group("count") or not mine:
                return f"{len(mine) or 'No'} note{'' if len(mine) == 1 else 's'} {day}.", "note_read"
            if self.private is None or not await self.private():
                return "Ask me that when it's just you, or from your phone.", "note_read"
            return " ".join(x["text"].rstrip(" .!?") + "." for x in mine[-3:][::-1]), "note_read"
        if LAST_NOTE.fullmatch(t):
            return await self._recall(None, 1) or ("You have no notes.", "note_read")
        if n := FORGET.fullmatch(t):
            return await self._forget(n.group("topic"))
        if COUNT.fullmatch(t):
            count = len(self._notes())
            return f"You have {count or 'no'} note{'' if count == 1 else 's'}.", "note_read"
        m = MEMO.fullmatch(t)
        if not m:
            return await self._lending(t) or await self._owing(t) or await self._chore(t) or await self._fact(t) or await self._move(t)
        said = re.sub(r"^to ", "", m.group("msg").strip(), flags=re.I)
        items = local_sort(said)
        if not items:
            return None
        out = await self.save(items, raw=said)
        now = self.clock.now()
        kept = [*self._memos(), {"at": now.isoformat(timespec="minutes"), "text": " ".join(said.split())[:300]}]
        self.db.set_setting("braindump.memos", json.dumps(kept[-50:]))
        timed = [s["id"] for s in out["saved"] if s["where"] == "Reminders"]
        self.last_reminder = (timed[-1], self.clock.now()) if timed else None
        for s in out["saved"] if self.undo is not None else []:  # each "undo" takes one back
            if s["where"] == "Reminders":
                await self.undo.record("reminder_cancel", f"reminder '{s['text']}'",
                                       {"id": s["id"], "what": f"{s['text']} reminder"}, "voice")
            elif s["where"] == "Open loops":
                await self.undo.record("loop_drop", f"task '{s['text']}'", {"id": s["id"]}, "voice")
            else:  # or "undo" would reach past the memo to an older change
                await self.undo.record("blocked", "that memo",
                                       {"why": "That memo is saved as a note, and undo doesn't remove notes."}, "voice")
        return summary_line(out["counts"]), "memo"

    def _memos(self) -> list[dict[str, str]]:
        try:
            return json.loads(self.db.get_setting("braindump.memos", "[]") or "[]")
        except json.JSONDecodeError:
            return []

    async def _read_back(self) -> str:
        # shortcut: an undone memo is still read back; drop it here if that ever confuses him
        today = self.clock.now().date().isoformat()
        said = [m["text"].rstrip(" .!?") for m in self._memos() if m["at"].startswith(today)]
        if not said:
            return "No memos today."
        count = f"{len(said)} memo{'' if len(said) == 1 else 's'} today"
        if self.private is None or not await self.private():
            return count + "."
        return count + ": " + " ".join(f"{s[0].upper()}{s[1:]}." for s in said)

    async def _last_memo(self) -> str:
        memos = self._memos()
        if not memos:
            return "You have no memos."
        if self.private is None or not await self.private():
            return "Ask me that when it's just you, or from your phone."
        when, said = datetime.fromisoformat(memos[-1]["at"]), memos[-1]["text"].rstrip(" .!?")
        return f"Your last memo, {when:%B} {when.day}: {said[0].upper()}{said[1:]}."

    def _notes(self) -> list[dict[str, str]]:
        try:
            return json.loads(self.db.get_setting(NOTES_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return []

    async def _note(self, said: str) -> tuple[str, str] | None:
        if len(said.rstrip(" .!?")) < 3:
            return None
        said = said[:200]
        # shortcut: "undo" drops it from recall; the line stays in the day's notes file
        await self.save([{"kind": "note", "text": said}])
        old = self.db.get_setting(NOTES_KEY)
        row = {"at": self.clock.now().isoformat(timespec="minutes"), "text": said[0].upper() + said[1:]}
        self.db.set_setting(NOTES_KEY, json.dumps([*self._notes(), row][-200:]))
        if self.undo is not None:
            await self.undo.record_setting(NOTES_KEY, old, f"note '{said[:60].rstrip(' .!?')}'")
        return "Noted.", "note_saved"

    def _about(self, topic: str | None) -> list[dict[str, str]]:
        """Notes holding every word of ``topic``, oldest first; no topic means all of them."""
        words = re.findall(r"[a-z0-9']+", (topic or "").lower())
        return [n for n in self._notes() if all(re.search(rf"\b{re.escape(w)}", n["text"].lower()) for w in words)]

    async def _fact(self, t: str) -> tuple[str, str] | None:
        if not (m := ASKED_FACT.fullmatch(t)):
            return None
        opens = re.compile(rf"(?:the |my )?{re.escape(m.group('subject'))} (?:is|are|was)\b", re.I)
        hits = [n for n in self._notes() if opens.match(n["text"])]
        if not hits:
            return None
        if self.private is None or not await self.private():
            return "Ask me that when it's just you, or from your phone.", "note_read"
        when = datetime.fromisoformat(hits[-1]["at"])
        return f"On {when:%B} {when.day}: {hits[-1]['text'].rstrip(' .!?')}.", "note_read"

    async def _lending(self, t: str) -> tuple[str, str] | None:
        """Who has what. A question or a return about something never lent goes to the model."""
        old = self.db.get_setting(LENT_KEY)
        try:
            lent: dict[str, dict[str, str]] = json.loads(old or "{}")
        except json.JSONDecodeError:
            lent = {}
        if m := next((m for rx in LENT if (m := rx.fullmatch(t))), None):
            item, who = m.group("item").lower(), m.group("who")
            who = who.lower() if who.lower().startswith("my ") else who.title()
            lent[item] = {"who": who, "at": self.clock.now().isoformat(timespec="minutes")}
            said, label = f"Noted: {who.replace('my ', 'your ')} has your {item}.", f"lending the {item}"
        elif (m := GOT_BACK.fullmatch(t)) and (item := (m.group("item") or m.group("back")).lower()) in lent:
            del lent[item]
            said, label = f"Good, your {item} is back.", f"return of the {item}"
        else:
            if ALL_LENT.fullmatch(t):
                items = list(lent)
            elif (m := WHO_HAS.fullmatch(t)) and (item := (m.group("item") or m.group("gone")).lower()) in lent:
                items = [item]
            else:
                return None
            if self.private is None or not await self.private():
                return "Ask me that when it's just you, or from your phone.", "note_read"
            out = []
            for i in items:
                when = datetime.fromisoformat(lent[i]["at"])
                who = lent[i]["who"].replace("my ", "your ")
                out.append(f"{who[0].upper()}{who[1:]} has your {i}, since {when:%B} {when.day}.")
            return " ".join(out) or "Nothing is lent out that you've told me about.", "note_read"
        self.db.set_setting(LENT_KEY, json.dumps(lent))
        if self.undo is not None:
            await self.undo.record_setting(LENT_KEY, old, label)
        return said, "note_saved"

    async def _owing(self, t: str) -> tuple[str, str] | None:
        """Who owes whom. A name or a payback never written down goes to the model."""
        old = self.db.get_setting(OWE_KEY)
        try:
            owed: dict[str, int] = json.loads(old or "{}")
        except json.JSONDecodeError:
            owed = {}
        if m := I_OWE.fullmatch(t) or OWES_ME.fullmatch(t):
            who = _who(m.group("who"))
            cents = round(float(re.sub(r"[^\d.]", "", m.group("amount"))) * 100)
            total = owed.pop(who, 0) + (cents if m.re is OWES_ME else -cents)
            if total:
                owed[who] = total
            said = f"Noted. {_owes(who, total)}" if total else f"Noted. You and {who} are even."
        elif m := SETTLED.fullmatch(t):
            who = _who(m.group("who") or m.group("them"))
            # only the direction that was said: "I paid Sam back" doesn't clear what Sam owes
            if (owed.get(who, 0) < 0) != bool(m.group("who")) or not owed.get(who):
                return None
            del owed[who]
            said = f"Good, you and {who.replace('my ', 'your ')} are even."
        else:
            if m := OWE_ONE.fullmatch(t):
                who = _who(m.group("mine") or m.group("theirs"))
                if who not in owed:
                    return None
                rows = [who]
            elif m := OWE_ALL.fullmatch(t):
                theirs = bool(m.group("they")) or t.lower().rstrip("?.").endswith("owed")
                rows = [w for w, c in owed.items() if (c > 0) == theirs]
            else:
                return None
            if self.private is None or not await self.private():
                return "Ask me that when it's just you, or from your phone.", "note_read"
            return " ".join(_owes(w, owed[w]) for w in rows) or "Nothing written down there.", "note_read"
        self.db.set_setting(OWE_KEY, json.dumps(owed))
        if self.undo is not None:
            await self.undo.record_setting(OWE_KEY, old, "that money note")
        return said, "note_saved"

    async def _chore(self, t: str) -> tuple[str, str] | None:
        """The last day each chore was said to be done. Never asked about one he never mentioned: the model's."""
        t = _chore_words(t)
        old = self.db.get_setting(CHORE_KEY)
        try:
            done: dict[str, str] = json.loads(old or "{}")
        except json.JSONDecodeError:
            done = {}
        today = self.clock.now().date()
        if m := CHORE_SAID.fullmatch(t):
            past = m.group("past").lower()
            day = today - timedelta(days=1 if m.group("yday") else 0)
            done[_PAST[past]] = max(day.isoformat(), done.get(_PAST[past], ""))
            self.db.set_setting(CHORE_KEY, json.dumps(done))
            if self.undo is not None:
                await self.undo.record_setting(CHORE_KEY, old, f"note that you {past}")
            return "Noted.", "note_saved"
        now_q = CHORE_TODAY.fullmatch(t)
        m = now_q or CHORE_LAST.fullmatch(t)
        if not m:
            return None
        said = next(g for g in m.groups() if g).lower()
        base = said if said in CHORES else _PAST[said]
        if base not in done:
            return None
        if self.private is None or not await self.private():
            return "Ask me that when it's just you, or from your phone.", "note_read"
        day = date.fromisoformat(done[base])
        ago = (today - day).days
        when = "today" if ago == 0 else "yesterday" if ago == 1 else f"{day:%A}, {day:%B} {day.day}, {ago} days ago"
        if now_q:
            return (f"Yes, you {CHORES[base]} today." if ago == 0
                    else f"Not today that you've told me. Last time was {when}."), "note_read"
        return f"You {CHORES[base]} {when}.", "note_read"

    async def _forget(self, topic: str | None) -> tuple[str, str] | None:
        """Drop the newest matching note from recall; "undo" puts it back."""
        hits = self._about(topic)
        if not hits:  # a topic with no note may mean something else he told me: the model looks
            return None if topic else ("You have no notes.", "note_read")
        if self.private is None or not await self.private():
            return "Ask me that when it's just you, or from your phone.", "note_read"
        notes, old, gone = self._notes(), self.db.get_setting(NOTES_KEY), hits[-1]
        notes.remove(gone)
        self.db.set_setting(NOTES_KEY, json.dumps(notes))
        said = gone["text"].rstrip(" .!?")
        if self.undo is not None:
            await self.undo.record_setting(NOTES_KEY, old, f"forgot the note '{said[:60]}'")
        more = f" {len(hits) - 1} more about that." if topic and len(hits) > 1 else ""
        return f"Forgot the note: {said}.{more}", "note_forgot"

    async def _recall(self, topic: str | None, most: int = 3) -> tuple[str, str] | None:
        hits = self._about(topic)
        if not hits:  # the model can still look in files and memory
            return None
        if self.private is None or not await self.private():
            return "Ask me that when it's just you, or from your phone.", "note_read"
        said = []
        for n in hits[-most:][::-1]:
            when = datetime.fromisoformat(n["at"])
            said.append(f"On {when:%B} {when.day}: {n['text'].rstrip(' .!?')}.")
        more = f" {len(hits) - most} older." if most > 1 and len(hits) > most else ""
        return " ".join(said) + more, "note_read"

    async def _move(self, t: str) -> tuple[str, str] | None:
        m, now = MOVE.fullmatch(t), self.clock.now()
        if not m or not self.last_reminder or (now - self.last_reminder[1]).total_seconds() > FIX_S:
            return None
        rid, when = self.last_reminder[0], m.group("when").strip()
        row = self.reminders.get(rid)
        if when.isdigit() or not row or row["status"] != "pending":
            return None
        try:
            due = parse_when(when, now)
        except ValueError:
            return None
        if not SAYS_TIME.search(when):
            old = datetime.fromtimestamp(row["due_at"], tz=now.tzinfo)
            due = due.replace(hour=old.hour, minute=old.minute, second=0, microsecond=0)
        if due <= now:
            return "That time has already passed, so I left it.", "memo_move"
        self.reminders.move(rid, due.timestamp())
        if self.undo is not None:
            await self.undo.record("reminder_move", "moved reminder", {"id": rid, "due_at": row["due_at"]}, "voice")
        clock = due.strftime("%I:%M %p").lstrip("0").replace(":00", "")
        return f"Moved to {due:%A}, {due:%B} {due.day} at {clock}.", "memo_move"

    def _log(self, n: int) -> None:
        try:
            rows = json.loads(self.db.get_setting("braindump.log", "[]") or "[]")
        except json.JSONDecodeError:
            rows = []
        rows.append({"at": self.clock.now().isoformat(timespec="minutes"), "items": n})
        self.db.set_setting("braindump.log", json.dumps(rows[-50:]))


def summary_line(counts: dict[str, int]) -> str:
    """'Filed 2 tasks, 1 reminder and 1 note.'"""
    names = {"task": "task", "reminder": "reminder", "note": "note", "moment": "moment"}
    parts = [f"{n} {names[k]}{'' if n == 1 else 's'}" for k in KINDS if (n := counts.get(k, 0))]
    if not parts:
        return "Nothing to file."
    return "Filed " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]) + "."


def register_braindump_tools(registry: Any, dump: BrainDump) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "chat") not in ("chat", "voice", "hud", "hud_button", "user", "cli"):
            return {"error": "a brain dump is filed only when the user asks"}
        text = str(a.get("text") or "")
        sorted_ = await dump.sort(text)
        out = await dump.save(sorted_["items"], raw=text)
        return {"summary": summary_line(out["counts"]),
                "items": [{"kind": s["kind"], "text": s["text"], "where": s["where"]} for s in out["saved"]],
                "note": "Say the summary line and at most the first reminder's time. Don't read every item back."}

    registry.register(Tool(
        "brain_dump",
        "File a brain dump: The user rambles everything on his mind and Basil sorts it into tasks (open loops), "
        "reminders (with their time), notes and moments, then files them. Use when he says 'brain dump', "
        "'let me just get this out of my head', or lists several unrelated things to remember. Pass his words "
        "as said.",
        obj_schema({"text": {"type": "string", "description": "everything the user said, verbatim"}}, ["text"]),
        run, category="tasks", timeout_s=60))
