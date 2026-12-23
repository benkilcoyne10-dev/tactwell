"""Promises caught from chat: "I'll send Dana the deck tomorrow" becomes an open loop after one "track that?".

Rules only (no model call, nothing made up). When the user's own words in chat or voice commit him to something
with a when or a who, Basil holds it as a *pending promise* and the HUD asks once, under the reply: Track
that? One tap files it as an ``i_owe`` open loop with the due date; "no" drops it and the same words are never
asked about again. Nothing is tracked without his yes, so a false catch costs one dismissed chip.

Skipped on purpose: questions, maybes ("I'll try", "I might"), states rather than deeds ("I'll be home"),
asks aimed at Basil ("remind me", "can you"), anything already an open loop, and non-person sources.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from ..localpack import L, own

PERSON_SOURCES = ("chat", "hud", "voice", "user", "cli")
_KEY = "promises.pending"
_NO = "promises.declined"
TTL_S = 2 * 86400  # an unanswered ask fades after two days

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FAMILY = own("promises.family", {"mom": "Mom", "my mom": "Mom", "dad": "Dad", "my dad": "Dad"})

NOT_PEOPLE = {"basil", "i", "the", "it", "them", "you", "today", "tonight", "tomorrow", "thanksgiving",
              "christmas", L("springfield"), L("franklin"), L("jefferson"), "home", L("maple"), L("smith"), "the",
              *WEEKDAYS, "january", "february", "march", "april", "june", "july", "august", "september",
              "october", "november", "december", "dec", "jan", "nov"}
COMMIT = re.compile(r"\b(?:i'll|i will|i'm going to|im going to|i am going to|i'm gonna|im gonna|i gotta|"
                    r"i promised (?:to|\w+ (?:i'd|i would|to))|i told \w+ i'd|i owe \w+)\s+(.+)", re.I)
NOT_A_DEED = re.compile(r"^(?:be|have|probably|maybe|try|think|see|need|want|just|still|never|let you|"
                        r"get back to (?:you|basil)|remember|know|wait|pass|keep|stay|sleep|go to bed)\b", re.I)
HEDGE = re.compile(r"\b(?:might|maybe|probably|if i can|i guess|not sure)\b", re.I)
TO_BASIL = re.compile(r"^\s*(?:basil[, ]+)?(?:remind me|can you|could you|would you|please|set a reminder)\b", re.I)
DUE_WORDS = re.compile(
    r"\b(?:(?:by|on|before|this|next)\s+)?(today|tonight|tomorrow|this weekend|next week|end of (?:the )?week|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.? \d{1,2}|\d{1,2}/\d{1,2})\b", re.I)
WHO = re.compile(r"\b(?:to|for|with|send|call|text|email|tell|pay|ask|give|show)\s+"
                 r"(my mom|my dad|my sister|mom|dad|[A-Z][a-z]+(?: [A-Z][a-z]+)?)\b")


def due_date(word: str, today: date) -> date | None:
    w = word.lower().strip().rstrip(".")
    if w in ("today", "tonight"):
        return today
    if w == "tomorrow":
        return today + timedelta(days=1)
    if w == "this weekend":
        return today + timedelta(days=max(5 - today.weekday(), 0))  # on the weekend, today
    if w.startswith("end of"):
        return today + timedelta(days=(4 - today.weekday()) % 7)
    if w == "next week":
        return today + timedelta(days=7 - today.weekday())
    if w in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(w) - today.weekday()) % 7 or 7)
    m = re.fullmatch(r"([a-z]{3})[a-z]*\.? (\d{1,2})", w)
    if m and m.group(1) in MONTHS:
        month, day = MONTHS.index(m.group(1)) + 1, int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", w)
        if not m:
            return None
        month, day = int(m.group(1)), int(m.group(2))
    try:
        found = date(today.year, month, day)
        return found if found >= today else found.replace(year=today.year + 1)
    except ValueError:  # no such day, or February 29 with no leap year next
        return None


def detect(text: str, today: date) -> dict[str, Any] | None:
    """The first promise in the user's words, as {what, who, due, said}, or None."""
    raw = " ".join(str(text or "").split())
    if not raw or TO_BASIL.match(raw):
        return None
    for sentence in re.split(r"(?<=[.!?;])\s+|\s+(?:and|but|so)\s+(?=i(?:'ll| will| am| promised))", raw, flags=re.I):
        s = sentence.strip()
        if not s or s.endswith("?") or HEDGE.search(s):
            continue
        m = COMMIT.search(s)
        if not m:
            continue
        rest = m.group(1).strip().rstrip(".!")
        if NOT_A_DEED.match(rest) or len(rest.split()) < 2:
            continue
        due_m = DUE_WORDS.search(rest)
        who_m = WHO.search(rest)
        who = ""
        if who_m:
            name = who_m.group(1)
            who = FAMILY.get(name.lower(), name if name[0].isupper() else "")
            if who and who.split()[0].lower() in NOT_PEOPLE:
                who = ""
        if not due_m and not who:
            continue  # "I'll clean up" with no when and no who is a mood, not a promise
        due = due_date(due_m.group(1), today) if due_m else None
        what = rest
        if due_m:
            what = (rest[:due_m.start()] + rest[due_m.end():]).strip(" ,.")
        what = re.sub(r"\s{2,}", " ", what)
        what = what[0].upper() + what[1:] if what else rest
        return {"what": what[:120], "who": who, "due": due.isoformat() if due else "", "said": s[:200]}
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", str(text).lower()).strip()


class PromiseCatcher:
    def __init__(self, db: Any, clock: Any, loops: Any, bus: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.loops = loops
        self.bus = bus

    def _load(self, key: str) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(key, "[]") or "[]")
        except json.JSONDecodeError:
            data = []
        return data if isinstance(data, list) else []

    def _save(self, key: str, rows: list[Any]) -> None:
        self.db.set_setting(key, json.dumps(rows[-50:]))

    def pending(self) -> list[dict[str, Any]]:
        cutoff = self.clock.now().timestamp() - TTL_S
        return [p for p in self._load(_KEY) if p.get("at", 0) >= cutoff]

    async def observe(self, text: str, source: str = "chat", session: str = "console") -> dict[str, Any] | None:
        """Look at one thing the user said; if it's a promise worth asking about, hold it and tell the HUD."""
        if source not in PERSON_SOURCES or session.startswith("zz-test"):
            return None
        now = self.clock.now()
        found = detect(text, now.date())
        if not found:
            return None
        key = _norm(found["what"])
        if key in self._load(_NO) or any(_norm(p["what"]) == key for p in self.pending()):
            return None
        if any(_norm(lp.get("what", "")) == key for lp in self.loops.list()):
            return None  # already tracked
        rows = self.pending()
        item = {**found, "id": f"p{int(now.timestamp() * 1000)}", "session": session, "at": now.timestamp()}
        rows.append(item)
        self._save(_KEY, rows[-5:])
        if self.bus is not None:
            await self.bus.publish("promise.proposed", item)
        return item

    async def accept(self, pid: str, what: str = "", who: str | None = None, due: str | None = None) -> dict[str, Any]:
        rows = self.pending()
        item = next((p for p in rows if p["id"] == pid), None)
        if item is None:
            raise KeyError(f"no pending promise {pid}")
        # claimed before the await: a second tap (or "yes" while tapping) finds nothing, so one loop, not two;
        # and a promise heard meanwhile isn't dropped by saving an old copy of the list afterwards
        self._save(_KEY, [p for p in rows if p["id"] != pid])
        try:
            loop = await self.loops.add(what.strip() or item["what"], item["who"] if who is None else who, "i_owe",
                                        item["due"] if due is None else due)
        except Exception:
            self._save(_KEY, self.pending() + [item])  # it didn't take: still waiting for his answer
            raise
        if self.bus is not None:
            await self.bus.publish("promise.tracked", {"id": pid, "loop": loop})
        return loop

    async def decline(self, pid: str) -> bool:
        rows = self.pending()
        item = next((p for p in rows if p["id"] == pid), None)
        if item is None:
            return False
        self._save(_KEY, [p for p in rows if p["id"] != pid])
        self._save(_NO, self._load(_NO) + [_norm(item["what"])])
        if self.bus is not None:
            await self.bus.publish("promise.declined", {"id": pid})
        return True


def register_promise_tools(registry: Any, catcher: PromiseCatcher) -> None:
    from ..skills.registry import Tool, obj_schema

    async def track_promise(a: dict[str, Any], c: Any) -> Any:
        rows = catcher.pending()
        if not rows:
            return {"tracked": None, "note": "No promise is waiting for a yes."}
        pid = str(a.get("id") or rows[-1]["id"])
        if a.get("track") is False:
            return {"declined": await catcher.decline(pid)}
        return {"tracked": await catcher.accept(pid, str(a.get("what") or ""))}

    registry.register(Tool("track_promise", "When Basil asked \"track that?\" about something the user promised in chat, "
                                            "record his answer: track=true files it as an open loop he owes "
                                            "(with the due date he said), track=false drops it for good.",
                           obj_schema({"track": {"type": "boolean"}, "id": {"type": "string"},
                                       "what": {"type": "string", "description": "optional reworded promise"}},
                                      ["track"]),
                           track_promise, category="tasks", timeout_s=10))
