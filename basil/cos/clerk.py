"""Clerk questions prep: the exact questions for the school district clerk about the user's school board
filing, so the call takes five minutes. Each question carries why it matters and what to write down; the
answers the user logs are kept (settings table) and feed the candidacy work later.

The facts the sheet works out are only arithmetic on dates the user already gave Basil (move-in Dec 1, papers due
Jan 5 at 5 PM). Anything that depends on the district or the statute (the signature range, residency timing,
which forms) is asked, never asserted: the clerk's answer is the source of truth.
"""
from __future__ import annotations

from ..localpack import L

import json
from datetime import date, datetime, timedelta
from typing import Any

KEY = "clerk.answers"
MOVE_IN = date(2026, 12, 1)
DUE = (2027, 1, 5, 17, 0)
RESIDENCY_DAYS = 28  # Franklin's residency period to be a qualified elector
SOURCES = [
    {"label": L("SASB: running for school board"), "url": L("https://boards.example/running")},
    {"label": L("STEC 2027 spring election timeline"), "url": L("https://elections.example/timeline")},
]

QUESTIONS: list[dict[str, str]] = [
    {"key": "signatures", "q": "How many nomination signatures do I need for the 2027 Springfield board race, minimum and maximum?",
     "why": "The required range depends on the district, so get the exact numbers. Basil adds a 25% buffer on top for invalid lines.",
     "note": "the min and max"},
    {"key": "residency", "q": "I move into the district on Dec 1. Can I circulate papers and file before I've lived here 28 days (Dec 29), or do I have to wait?",
     "why": "You become a qualified elector at your new address on Dec 29. This decides whether you can start collecting on day one.",
     "note": "yes or no, and from what date"},
    {"key": "circulate", "q": "Can I start collecting signatures on Dec 1, and does every signer have to live in the district?",
     "why": "This sets how many days you get to collect (Dec 1 to Jan 5) and where you can collect.",
     "note": "start date and signer rule"},
    {"key": "forms", "q": "Which forms do you need from me: nomination papers, Declaration of Candidacy, Campaign Registration Statement? Are there any district-specific ones?",
     "why": "One missing form gets a filing rejected even with enough signatures.",
     "note": "the list of forms"},
    {"key": "where", "q": "Where and how do I file: in person at the district office, by what time, and can I drop the papers off early?",
     "why": "The deadline is Jan 5 at 5 PM, the first Tuesday after the holidays.",
     "note": "place, hours, early drop-off"},
    {"key": "seats", "q": "How many seats are open in April 2027, are they at-large, and who holds them now?",
     "why": "This tells you how many candidates win and whether a primary on Feb 16 is likely.",
     "note": "number of seats, at-large or by area"},
    {"key": "review", "q": "Will you check my papers for errors before the deadline if I bring them in early?",
     "why": "A clerk's early look catches bad lines while there's still time to replace them.",
     "note": "yes or no, and how early"},
]


FORMS_KEY = "clerk.forms"
STATUSES = ("todo", "filled", "filed")
# The standard Franklin filing set for a school board candidate, per SASB's guide. Form numbers are the
# STEC/Ethics names the user will see on the packet; the clerk confirms the list on the call (question "forms").
FORMS: list[dict[str, str]] = [
    {"key": "nomination", "name": "Nomination papers", "form": "EL-169",
     "what": "The signature sheets. Every line needs a signer who lives in the district."},
    {"key": "declaration", "name": "Declaration of Candidacy", "form": "EL-162",
     "what": "Swears you meet the qualifications. It's a sworn form, so ask the clerk who can witness it."},
    {"key": "registration", "name": "Campaign Registration Statement", "form": "ETHCF-1",
     "what": "Registers the campaign. File it before you raise or spend money, and by the filing deadline at the latest."},
]
DEFAULT_WHERE = "Filing office"


def _due(tz: Any) -> datetime:
    y, m, d, hh, mm = DUE
    return datetime(y, m, d, hh, mm, tzinfo=tz)


class ClerkPrep:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock

    def answers(self) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def answer(self, key: str, text: str) -> dict[str, Any]:
        if key not in {q["key"] for q in QUESTIONS}:
            raise KeyError(key)
        data = self.answers()
        text = str(text or "").strip()[:500]
        if text:
            data[key] = {"text": text, "at": self.clock.now().isoformat(timespec="minutes")}
        else:
            data.pop(key, None)  # clearing an answer puts the question back
        self.db.set_setting(KEY, json.dumps(data))
        return self.sheet()

    # ------------------------------------------------------------------ forms checklist
    def _forms_state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(FORMS_KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def forms(self) -> dict[str, Any]:
        state = self._forms_state()
        answers = self.answers()
        sig = answers.get("signatures", {}).get("text") if answers.get("signatures") else None
        where = answers.get("where", {}).get("text") if answers.get("where") else None
        items = []
        for f in FORMS + [x for x in state.get("_extra", []) if isinstance(x, dict) and x.get("key")]:
            s = state.get(f["key"], {}) if isinstance(state.get(f["key"]), dict) else {}
            item = {**f, "status": s.get("status", "todo"), "updated": s.get("at"),
                    "where": s.get("where") or where or DEFAULT_WHERE, "extra": f.get("key", "").startswith("x-")}
            if f["key"] == "nomination" and sig:
                item["count"] = f"Clerk: {sig}"
            items.append(item)
        filed = sum(1 for i in items if i["status"] == "filed")
        return {"items": items, "filed": filed, "total": len(items), "confirmed": bool(answers.get("forms")),
                "confirm_note": None if answers.get("forms") else
                "Names and counts are the standard set; confirm them on the clerk call (question 4)."}

    def set_form(self, key: str, status: str | None = None, where: str | None = None) -> dict[str, Any]:
        state = self._forms_state()
        keys = {f["key"] for f in FORMS} | {x.get("key") for x in state.get("_extra", []) if isinstance(x, dict)}
        if key not in keys:
            raise KeyError(key)
        if status is not None and status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        cur = state.get(key, {}) if isinstance(state.get(key), dict) else {}
        if status is not None:
            cur["status"] = status
        if where is not None:
            cur["where"] = str(where).strip()[:120]
        cur["at"] = self.clock.now().isoformat(timespec="minutes")
        state[key] = cur
        self.db.set_setting(FORMS_KEY, json.dumps(state))
        return self.forms()

    def add_form(self, name: str, what: str = "") -> dict[str, Any]:
        """A form the clerk named that isn't in the standard set."""
        name = str(name or "").strip()[:80]
        if not name:
            raise ValueError("a form needs a name")
        state = self._forms_state()
        extra = [x for x in state.get("_extra", []) if isinstance(x, dict)]
        key = "x-" + "".join(ch if ch.isalnum() else "-" for ch in name.lower()).strip("-")[:30]
        if not any(x.get("key") == key for x in extra):
            extra.append({"key": key, "name": name, "form": "", "what": str(what or "").strip()[:160] or "Named by the clerk."})
        state["_extra"] = extra
        self.db.set_setting(FORMS_KEY, json.dumps(state))
        return self.forms()

    def sheet(self) -> dict[str, Any]:
        now = self.clock.now()
        due = _due(now.tzinfo)
        eligible = MOVE_IN + timedelta(days=RESIDENCY_DAYS)
        answers = self.answers()
        left = due - now
        days = (due.date() - now.date()).days  # calendar days: after 5 PM isn't a day gone
        facts = [
            f"Papers due Tue Jan 5 at 5 PM: {f'{days} days from today' if days else 'due today'}."
            if left.total_seconds() > 0
            else "The Jan 5 filing deadline has passed.",
            f"28 days at the new address from Dec 1 is {eligible:%a %b} {eligible.day}.",
            f"Collecting from Dec 1 gives {(due.date() - MOVE_IN).days} days; from Dec {eligible.day} it gives "
            f"{(due.date() - eligible).days}.",
        ]
        qs = [{**q, "answer": answers.get(q["key"])} for q in QUESTIONS]
        open_n = sum(1 for q in qs if not q["answer"])
        return {"title": "Call the school district clerk", "facts": facts, "questions": qs,
                "open": open_n, "answered": len(qs) - open_n, "done": open_n == 0,
                "relevant": now < due + timedelta(days=4), "sources": SOURCES, "forms": self.forms(),
                "script": " ".join(f"{i + 1}. {q['q']}" for i, q in enumerate(qs) if not q["answer"])}


def register_clerk_tools(registry: Any, prep: ClerkPrep) -> None:
    from ..skills.registry import Tool, obj_schema

    async def questions(a: dict[str, Any], c: Any) -> Any:
        return {**prep.sheet(), "note": "Read the open questions in order. These are questions, not facts: "
                                        "never state the signature range or residency rule yourself."}

    async def record(a: dict[str, Any], c: Any) -> Any:
        try:
            out = prep.answer(str(a["key"]), str(a.get("answer") or ""))
        except KeyError:
            return {"error": f"no question '{a['key']}'", "keys": [q["key"] for q in QUESTIONS]}
        return {"saved": True, "open": out["open"], "answered": out["answered"]}

    async def form(a: dict[str, Any], c: Any) -> Any:
        try:
            if a.get("add"):
                out = prep.add_form(str(a["add"]), str(a.get("what") or ""))
            else:
                out = prep.set_form(str(a.get("key") or ""), a.get("status"), a.get("where"))
        except KeyError:
            return {"error": "no such form", "keys": [i["key"] for i in prep.forms()["items"]]}
        except ValueError as exc:
            return {"error": str(exc)}
        return {"filed": out["filed"], "total": out["total"],
                "items": [{"key": i["key"], "name": i["name"], "status": i["status"]} for i in out["items"]]}

    registry.register(Tool(
        "candidacy_form",
        "The user's school board forms checklist: mark a form todo, filled or filed (key: nomination, declaration, "
        "registration, or an added one), note where it's filed, or add a form the clerk named (add: its name).",
        obj_schema({"key": {"type": "string"}, "status": {"type": "string", "enum": list(STATUSES)},
                    "where": {"type": "string"}, "add": {"type": "string"}, "what": {"type": "string"}}, []),
        form, category="cos"))
    registry.register(Tool(
        "clerk_questions",
        "The questions for the user's call to the school district clerk about filing for school board "
        "(signatures, residency after the Dec 1 move, forms, where to file), with the answers he has logged so far.",
        obj_schema({}), questions, category="cos"))
    registry.register(Tool(
        "clerk_answer",
        "Log what the clerk said for one question (key: signatures, residency, circulate, forms, where, seats, "
        "review). Use the clerk's words. An empty answer clears it.",
        obj_schema({"key": {"type": "string"}, "answer": {"type": "string"}}, ["key"]), record, category="cos"))
