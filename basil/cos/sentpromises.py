"""Open-loop sweeper: promises the user made in his own sent mail become "you owe" open loops on their own.

"I'll send it Monday" or "let me check and get back to you" in an email he sent is a promise to that person.
Rides along with the awaiting-reply watcher's read of Sent (read-only, one Gmail call for both), runs the same
rules as chat promises (``promises.detect``) plus mail's own "get back to you", and files an ``i_owe`` loop
linked to the recipient and, when the subject or words point at one, a mission. Rules only, no model call.

Silent by design: filing says nothing. The check-ins already say one line when a loop's date passes, so that's
the only time the user hears about it. When he writes again in the same thread after the promise, the loop closes
itself (he followed up), and the newer message is read for a promise of its own. A promise whose date had already passed before Basil saw it isn't filed (no burst of
"overdue" lines on the first sweep), and a loop the user drops is never filed again.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from typing import Any

from .awaiting import ROBOT, _subject, person
from .network import MISSION_NAMES, mission_for
from .promises import DUE_WORDS, HEDGE, _norm, detect, due_date

_MAP = "sentpromises.threads"  # thread_id -> {"loop": id, "at": the sent time it came from}
_META = "sentpromises.meta"  # loop id -> {thread_id, subject, said, mission}
LOOK_BACK_DAYS = 10
GET_BACK = re.compile(r"\b(?:i'll|i will|let me|will)\b[^.?!]{0,60}?\b(?:get back to you|circle back|"
                      r"follow up with you|let you know)\b", re.I)
TRY = re.compile(r"\b(?:try to|try and|hopefully)\b", re.I)
DEFAULT_DAYS = 2  # "I'll get back to you" with no day: two days is the polite window


def _when(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


def _clean(snippet: str) -> str:
    """Gmail snippets come HTML-escaped ("I&#39;ll"); stop at the quoted reply below the user's own words."""
    text = " ".join(html.unescape(str(snippet or "")).split())
    return re.split(r"\bOn [A-Z][a-z]{2},? .{0,80}?wrote:|-----Original Message-----", text)[0].strip()


def find(text: str, sent: date, who: str, about: str) -> dict[str, Any] | None:
    """The promise in one sent message, as {what, who, due, said}, or None. Dates count from the day it was sent."""
    found = detect(text, sent)
    if found:
        what = found["what"]
        if about.lower() not in what.lower() and (len(what.split()) < 4 or re.search(r"\b(?:it|that|them|this)\b", what, re.I)):
            what = f"{what} (re: {about})"
        return {**found, "what": what[:120], "who": found["who"] or who,
                "due": found["due"] or (sent + timedelta(days=DEFAULT_DAYS)).isoformat()}
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        s = sentence.strip()
        if not s or s.endswith("?") or HEDGE.search(s) or TRY.search(s) or not GET_BACK.search(s):
            continue
        due_m = DUE_WORDS.search(s)
        due = (due_date(due_m.group(1), sent) if due_m else None) or sent + timedelta(days=DEFAULT_DAYS)
        return {"what": f"Get back to {who or 'them'} about {about}"[:120], "who": who, "due": due.isoformat(),
                "said": s[:200]}
    return None


class SentPromises:
    def __init__(self, db: Any, clock: Any, loops: Any, bus: Any = None, me: str = "") -> None:
        self.db = db
        self.clock = clock
        self.loops = loops
        self.bus = bus
        self.me = me.lower()

    def _get(self, key: str) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(key, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def meta(self) -> dict[str, dict[str, Any]]:
        return self._get(_META)

    async def sweep(self, threads: list[dict[str, Any]]) -> dict[str, Any]:
        """File new promises from these sent threads; close the ones the user followed up on. Returns what changed."""
        now = self.clock.now()
        today = now.date()
        tracked, meta = self._get(_MAP), self._get(_META)
        added: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []
        open_whats = {_norm(lp.get("what", "")) for lp in self.loops.list()}
        for t in threads:
            tid, at = str(t.get("thread_id") or ""), str(t.get("my_last_at") or "")
            sent_at = _when(at)
            if not tid or sent_at is None:
                continue
            prior = tracked.get(tid)
            dropped = ""
            if prior:
                if at <= str(prior.get("at", "")):
                    continue
                loop = self.loops.get(int(prior["loop"])) if prior.get("loop") else None
                keep = 0
                if loop and loop.get("status") == "open":
                    closed.append(await self.loops.close(int(prior["loop"]), "closed"))  # he wrote back since
                    open_whats.discard(_norm(loop["what"]))
                elif loop and loop.get("status") == "dropped":
                    keep, dropped = loop["id"], _norm(loop["what"])
                tracked[tid] = {"loop": keep, "at": at}
            if sent_at.date() < today - timedelta(days=LOOK_BACK_DAYS):
                continue
            addr = str(t.get("to_addr") or "")
            if ROBOT.search(addr) or (self.me and addr.lower() == self.me):
                continue
            about = _subject(t.get("subject") or "")
            who = person(str(t.get("to") or ""), addr)
            found = find(_clean(t.get("snippet", "")), sent_at.date(), who, about)
            if not found:
                continue
            tracked.setdefault(tid, {"loop": 0, "at": at})
            what = _norm(found["what"])
            if date.fromisoformat(found["due"]) < today or what in open_whats or what == dropped:
                continue  # its day had passed before Basil saw it, or it's already a loop
            loop = await self.loops.add(found["what"], found["who"], "i_owe", found["due"])
            tracked[tid] = {"loop": loop["id"], "at": at}
            mission = mission_for(f"{t.get('subject') or ''} {found['said']}")
            meta[str(loop["id"])] = {"thread_id": tid, "subject": str(t.get("subject") or ""), "said": found["said"],
                                     "mission": mission or ""}
            open_whats.add(_norm(found["what"]))
            added.append({**loop, "mission": MISSION_NAMES.get(mission or "", "")})
        self.db.set_setting(_MAP, json.dumps(dict(list(tracked.items())[-300:])))
        self.db.set_setting(_META, json.dumps(dict(list(meta.items())[-300:])))
        if (added or closed) and self.bus is not None:
            await self.bus.publish("loops.promises", {"added": len(added), "closed": len(closed)})
        return {"added": added, "closed": closed}

    def promised(self) -> list[dict[str, Any]]:
        """Open loops this sweeper filed: what, who, due, the mission it serves and the words he wrote."""
        meta = self.meta()
        out = []
        for lp in self.loops.list():
            m = meta.get(str(lp["id"]))
            if m:
                out.append({"id": lp["id"], "what": lp["what"], "who": lp["who"], "due": lp["due"],
                            "mission": MISSION_NAMES.get(m.get("mission") or "", ""), "you_wrote": m.get("said", ""),
                            "subject": m.get("subject", "")})
        return out


def register_sent_promise_tools(registry: Any, sweeper: SentPromises) -> None:
    from ..skills.registry import Tool, obj_schema

    async def email_promises(a: dict[str, Any], c: Any) -> Any:
        rows = sweeper.promised()
        return {"promises": rows, "note": "" if rows else "Nothing you promised in sent mail is open."}

    registry.register(Tool("email_promises", "What the user promised people in his own sent email that's still open "
                                             "(\"I'll send it Monday\", \"I'll get back to you\"): what, to whom, "
                                             "when it's due, the mission it serves and the words he wrote.",
                           obj_schema({}), email_promises, category="info", timeout_s=10))
