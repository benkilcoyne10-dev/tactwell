"""The user's glossary: his own acronyms and names (VBOC, MSBC, SGB...) with what they mean and how to say them.

* Learned from the user's own words only ("VBOC stands for the Veterans Business Outreach Center", "MSBC means ...",
  "say SGB as S G B", "VBOC is pronounced vee-bock"). Mail and plan text never define a term; they can only
  raise one: an unknown acronym seen in Needs you or on the task board is listed once as a question on
  Basil -> Memory, and "skip" there means Basil never asks about it again.
* Used everywhere it helps: the brain gets the meanings of terms in play as live context, ``expand()`` spells a
  term out the first time in a plain summary, and ``pronunciations()`` feeds the voice so it says them right.
No meanings are guessed or seeded: an acronym Basil isn't sure of stays a question.
"""
from __future__ import annotations

from ..localpack import L

import re
import time
from typing import Any, Iterable

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS glossary(
  term TEXT PRIMARY KEY,
  meaning TEXT DEFAULT '',
  say TEXT DEFAULT '',
  status TEXT DEFAULT 'known',      -- known | asked | skipped
  seen_in TEXT DEFAULT '',
  created_at REAL,
  updated_at REAL
);
"""

# everyday acronyms nobody needs explained
COMMON = frozenset(L("""
AM PM ID OK TV FYI ASAP LLC INC PDF US USA UPS USPS FEDEX FAQ CEO CFO DM AI PC HUD API URL RSVP EST CST CDT EDT
MST PST CT PT ET UTC GMT AA DL UA RE FW FWD NA TBD TBA ETA DIY IRS VA DMV ATM PIN SMS MMS GPS USB HDMI WIFI LTE
HR IT PR QA BBQ NFL NBA MLB NHL NCAA ESPN HBO CNN NBC CBS ABC FOX PBS NPR MD DR MR MRS MS JR SR PHD MBA RN EMT
CPR ER ICU DNA RX ZIP PO APT NO LOL OMG BTW IMO TL DR AKA DOB SSN EIN TV GB MB KB TB HD UK EU UN NYC LA SF DC
CC BCC CV PS AC DC IOS OS APP SEO CRM PTO OT RV SUV MPH MPG LB LBS OZ FT IN KM CM MM KG ML QR NFC TAX FR JF
GOP DEM IG FB YT HQ VIP OEM MSRP SKU USD COVID FDA CDC NASA FBI CIA DOD DOJ IPO ROI KPI CTA""").split())

_TERM = re.compile(r"\b([A-Z][A-Z0-9&]{1,6})\b")
_DEFINE = re.compile(
    r"\b(?P<term>[A-Z][A-Za-z0-9&]{1,9})\s+(?:stands for|means|is short for|is an? acronym for|=)\s+"
    r"(?P<meaning>[^.?!;]{3,120})", re.I)
_LEAD = re.compile(  # what may come before the term in a sentence that defines it
    r"^\W*(?:(?:hey|basil|fyi|btw|remember|note|also|and|so|oh|ok|okay|that|just so you know)\b[\s,:\-]*)*", re.I)
_SAY = re.compile(
    r"\b(?:say|pronounce)\s+(?P<term>[A-Z][A-Za-z0-9&]{1,9})\s+(?:as|like)\s+[\"']?(?P<say>[^.?!;\"']{2,40})"
    r"|\b(?P<term2>[A-Z][A-Za-z0-9&]{1,9})\s+is\s+(?:pronounced|said)\s+(?:as\s+|like\s+)?[\"']?(?P<say2>[^.?!;\"']{2,40})",
    re.I)


def _clean_term(term: str) -> str:
    return term.strip().upper()[:10]


class Glossary:
    def __init__(self, db: Any, time_fn: Any = time.time) -> None:
        self.db = db
        self._time = time_fn
        db.conn.executescript(SCHEMA_SQL)

    # ------------------------------------------------------------------ store
    def all(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            return self.db.query("SELECT * FROM glossary WHERE status=? ORDER BY term", (status,))
        return self.db.query("SELECT * FROM glossary ORDER BY term")

    def get(self, term: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM glossary WHERE term=?", (_clean_term(term),))

    def set(self, term: str, meaning: str | None = None, say: str | None = None) -> dict[str, Any]:
        t = _clean_term(term)
        if not re.fullmatch(r"[A-Z][A-Z0-9&]{1,9}", t):
            raise ValueError("a term is 2 to 10 letters or digits, like VBOC")
        row = self.get(t) or {"meaning": "", "say": ""}
        meaning = " ".join(str(meaning if meaning is not None else row["meaning"]).split())[:160]
        say = " ".join(str(say if say is not None else row["say"]).split())[:40]
        if not meaning and not say:
            raise ValueError("give a meaning or a way to say it")
        now = self._time()
        self.db.execute(
            "INSERT INTO glossary(term, meaning, say, status, created_at, updated_at) VALUES(?,?,?,'known',?,?) "
            "ON CONFLICT(term) DO UPDATE SET meaning=excluded.meaning, say=excluded.say, status='known', "
            "updated_at=excluded.updated_at", (t, meaning, say, now, now))
        return self.get(t) or {}

    def remove(self, term: str) -> bool:
        return bool(self.db.execute("DELETE FROM glossary WHERE term=?", (_clean_term(term),)).rowcount)

    def skip(self, term: str) -> bool:
        return bool(self.db.execute("UPDATE glossary SET status='skipped', updated_at=? WHERE term=? AND "
                                    "status='asked'", (self._time(), _clean_term(term))).rowcount)

    def known(self) -> dict[str, dict[str, Any]]:
        return {r["term"]: r for r in self.all("known")}

    # ------------------------------------------------------------------ learning
    def observe(self, text: str, source: str) -> list[dict[str, Any]]:
        """Definitions and pronunciations in the user's own words. Anyone else's text never defines a term."""
        from ..security import PERSON_SOURCES

        if source not in PERSON_SOURCES or not text:
            return []
        saved: list[dict[str, Any]] = []
        # a definition is a statement that starts with the term: "what do you think VBOC means for me?" is a question
        sentences = [s for s in re.split(r"(?<=[.?!;])\s+", text) if not s.rstrip().endswith("?")]
        for m in filter(None, (_DEFINE.match(s, _LEAD.match(s).end()) for s in sentences)):
            term, meaning = m.group("term"), m.group("meaning").strip()
            if not term.isupper() or term in COMMON:  # an acronym as he wrote it; "that means" is no term
                continue
            meaning = re.sub(r"^(?:the|an?)\s+(?=[A-Z])", "", meaning).strip()
            try:
                saved.append(self.set(term, meaning=meaning))
            except ValueError:
                continue
        for m in _SAY.finditer(text):
            term = m.group("term") or m.group("term2")
            say = (m.group("say") or m.group("say2") or "").strip()
            if not term.isupper() or term in COMMON:  # "say that like a pirate" teaches nothing
                continue
            try:
                saved.append(self.set(term, say=say))
            except ValueError:
                continue
        return saved

    def discover(self, texts: Iterable[tuple[str, str]]) -> list[str]:
        """Unknown acronyms in (text, where) pairs from mail and the plan, each raised as a question once."""
        have = {r["term"] for r in self.all()}
        new: list[str] = []
        now = self._time()
        for text, where in texts:
            for term in _TERM.findall(str(text or "")):
                if term in COMMON or term in have or term.isdigit() or len(term) < 2 or len(new) >= 5:
                    continue
                self.db.execute("INSERT OR IGNORE INTO glossary(term, status, seen_in, created_at, updated_at) "
                                "VALUES(?, 'asked', ?, ?, ?)", (term, str(where)[:120], now, now))
                have.add(term)
                new.append(term)
        return new

    # ------------------------------------------------------------------ use
    def pronunciations(self) -> dict[str, str]:
        return {t: r["say"] for t, r in self.known().items() if r.get("say")}

    def in_text(self, text: str) -> list[dict[str, Any]]:
        known = self.known()
        words = set(re.findall(r"[A-Za-z0-9&]+", str(text or "")))
        return [known[w.upper()] for w in words if w.upper() in known and (w.isupper() or len(w) > 3)]

    def expand(self, text: str) -> str:
        """Spell each known term out once, the first time it appears: 'VBOC (Veterans Business Outreach Center)'."""
        for term, row in self.known().items():
            if not row.get("meaning"):
                continue
            pat = re.compile(rf"\b{re.escape(term)}\b(?!\s*\()")
            if row["meaning"].lower() in text.lower():
                continue
            text = pat.sub(f"{term} ({row['meaning']})", text, count=1)
        return text

    def context_line(self, text: str = "") -> str:
        rows = self.in_text(text)
        others = [r for t, r in self.known().items() if r.get("meaning") and r not in rows]
        rows = (rows + others)[:15]
        if not rows:
            return ""
        return "the user's glossary (his own terms; use them as he does): " + "; ".join(
            f"{r['term']} = {r['meaning'] or '?'}" + (f" (say \"{r['say']}\")" if r.get("say") else "") for r in rows)


def register_glossary_tools(registry: Any, glossary: Glossary) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def lookup(a: dict[str, Any], c: Any) -> Any:
        term = str(a.get("term") or "").strip()
        if term:
            row = glossary.get(term)
            return row or {"term": term.upper(), "known": False, "note": "Not in the user's glossary; ask him once."}
        return {"terms": glossary.all("known"), "questions": [r["term"] for r in glossary.all("asked")]}

    async def define(a: dict[str, Any], c: Any) -> Any:
        if c.source not in PERSON_SOURCES:
            return {"status": "refused", "reason": "only the user defines his terms"}
        try:
            return glossary.set(str(a.get("term") or ""), a.get("meaning"), a.get("say"))
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool("glossary", L("the user's own acronyms and names with their meanings and pronunciations (VBOC, "
                           "MSBC...). Look one up, or list them all."), obj_schema({"term": {"type": "string"}}),
                           lookup, category="memory"))
    registry.register(Tool("glossary_define", "Save what one of the user's terms means and/or how to say it, only when "
                           "the user himself tells you.", obj_schema({"term": {"type": "string"},
                                                                  "meaning": {"type": "string"},
                                                                  "say": {"type": "string"}}, ["term"]),
                           define, category="memory"))
