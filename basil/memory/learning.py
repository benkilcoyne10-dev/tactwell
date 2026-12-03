"""How Basil learns about its person without making things up.

* Facts are tagged ``stated`` (they said it) or ``inferred`` (Basil worked it out).
* Inferred memories start ``proposed``: they never reach the model's working context
  and never change behaviour until the user confirms one. Basil puts one proposal to them
  at a time, with the evidence, and a yes makes it stated.
* A correction ("don't call me sir", "stop reading the weather", "from now on ...") is
  stored as a ``rule`` in the user's own words, verbatim.
* "Forget X" deletes every active memory that matches X. Deleted means deleted: the
  phrase also goes on a do-not-relearn list so a learned routine doesn't come straight back.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .store import KINDS, MemoryStore

# (pattern, needs a standing cue). Nov 28-29: every "No, ..." and "I want you to ..." became a rule, so the context
# carried "No, I have much eye." (a song lyric), "I want you to fix this mic." and "No, I did it myself in Claude...".
RULE_PATTERNS: list[tuple[re.Pattern[str], bool]] = [
    (re.compile(r"^(?:basil[, ]+)?(?:please )?(don'?t|do not|never|stop|quit)\b.+", re.IGNORECASE), False),
    (re.compile(r"^(?:basil[, ]+)?(?:please )?(always|from now on|going forward|in future|in the future)\b.+",
                re.IGNORECASE), False),
    # "I want you to ..." is usually a request for right now ("I want you to fix this mic"): a rule only with a cue
    (re.compile(r"^(?:basil[, ]+)?(?:i (?:want|need|prefer|like) you to|you should|i'?d rather you)\b.+",
                re.IGNORECASE), True),
    # a fact he says is wrong ("that's wrong, my gym is in the garage"); a bare "No, ..." is a reply, never a rule
    (re.compile(r"^(?:basil[, ]+)?(?:that'?s wrong|wrong)[,.:!]+\s*.+", re.IGNORECASE), False),
]
STANDING_CUE = re.compile(r"\b(always|never|from now on|going forward|in (?:the )?future|every ?time|whenever|"
                          r"any ?more|again|when i'?m)\b", re.IGNORECASE)
# heard (not typed): a rule is about the two of them; a lyric or a TV line usually isn't ("don't stop believing")
ABOUT_US = re.compile(r"^basil\b|\b(you|your|me|my|i|i'?m)\b", re.IGNORECASE)
FORGET_PATTERN = re.compile(r"^(?:basil[, ]+)?(?:please )?forget (?:about |that |what i said about )?(.+?)[.!]?$",
                            re.IGNORECASE)
NOT_TOPICS = {"it", "that", "this", "everything i just said", "me", "you", "him", "her", "them", "us", "myself",
              "everything", "all", "all of it", "anything"}
HEARD_FORGET_MAX = 3  # a forget heard in passing deletes at most this many memories without asking
# the weekly "is this still true?": at most this many answers a week, on facts not checked or changed in this long
REVIEW_PER_WEEK = 5
REVIEW_AFTER_S = 30 * 86400
ONE_OFF_HINTS = re.compile(r"\b(this time|right now|for now|today|tonight|this once|just now)\b", re.IGNORECASE)
YES = {"yes", "yeah", "yep", "correct", "right", "that's right", "thats right", "true", "sure", "y"}
NO = {"no", "nope", "wrong", "not really", "nah", "false", "n"}


def detect_rule(text: str, source: str = "chat") -> str | None:
    """Return the user's words if the message is a standing correction or rule, else None.

    Plain commands ("turn off the lights"), one-offs ("don't bother this time"), replies ("No, I meant
    tomorrow"), requests ("I want you to fix this mic") and fragments ("always, remember that") aren't rules.
    The model can still save one it recognises with save_rule.
    """
    words = text.strip()
    if len(words) < 8 or len(words.split()) < 4 or words.endswith("?") or ONE_OFF_HINTS.search(words):
        return None
    if re.match(r"^(?:basil[, ]+)?(never ?mind|no worries|no thanks|nope)\b", words, re.IGNORECASE):
        return None
    for pattern, needs_cue in RULE_PATTERNS:
        if pattern.match(words):
            if needs_cue and not STANDING_CUE.search(words):
                return None
            if source == "voice" and not ABOUT_US.search(words):
                return None
            lowered = words.lower()
            # "stop the music", "don't turn it off" are commands for right now, not rules about Basil
            if re.match(r"^(?:basil[, ]+)?(stop|don'?t) (the|that|it|this|them|playing|turning|opening|closing)\b",
                        lowered):
                return None
            if re.match(r"^(?:basil[, ]+)?(?:don'?t|do not) (?:turn|switch|shut) (?:it|that|this|them)\b", lowered):
                return None
            return words
    return None


def detect_forget(text: str) -> str | None:
    match = FORGET_PATTERN.match(text.strip())
    if not match:
        return None
    target = match.group(1).strip()
    if target.lower().strip(" ,.!") in NOT_TOPICS:
        return None  # "forget about me" names no topic: the model asks what he means
    return target


def mentions(term: str, text: str) -> bool:
    """``term`` as whole words in ``text``: "me" is not in "home", "ed" is not in "Wednesday"."""
    return re.search(rf"(?<!\w){re.escape(term.strip().lower())}(?!\w)", text.lower()) is not None


class LearningMemory:
    def __init__(self, store: MemoryStore, bus: Any = None) -> None:
        self.store = store
        self.bus = bus
        store.forgotten_check = self.is_forgotten  # the routine scan saves straight to the store

    @property
    def db(self) -> Any:
        return self.store.db

    async def _emit(self, topic: str, data: dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish(topic, data)

    # -------------------------------------------------------------- stated vs inferred
    def stated(self, content: str, kind: str = "fact", tags: list[str] | None = None, key: str | None = None,
               importance: float = 0.6, source: str = "user") -> int:
        return self.store.remember(content, kind=kind, tags=tags, key=key, importance=importance,
                                   source=source, provenance="stated")

    def infer(self, content: str, evidence: str, kind: str = "preference", tags: list[str] | None = None,
              key: str | None = None) -> int | None:
        """Record a guess. It stays proposed until confirmed. Returns None if it's on the do-not-relearn list."""
        if self.is_forgotten(content):
            return None
        return self.store.remember(content, kind=kind, tags=tags, key=key, importance=0.4, source="inferred",
                                   provenance="inferred", evidence=evidence)

    def proposals(self) -> list[dict[str, Any]]:
        return self.store.list(status="proposed")

    def questions(self, limit: int = 5) -> list[dict[str, Any]]:
        """Basil's unconfirmed guesses as yes/no questions for the Us page: patterns from the user's data first (they
        carry evidence), then guesses from conversation; most important, then oldest. Nothing changes until he
        answers, and a "no" is kept so the same guess never comes back."""
        out = []
        for m in self.proposals():
            pattern = "insight" in (m.get("tags") or [])
            out.append({"id": m["id"], "text": m["content"], "evidence": m.get("evidence") or "",
                        "kind": "pattern" if pattern else "guess",
                        "_order": (0 if pattern else 1, -float(m.get("importance") or 0),
                                   float(m.get("created_at") or 0))})
        out.sort(key=lambda q: q["_order"])
        return [{k: v for k, v in q.items() if k != "_order"} for q in out[:limit]]

    def next_proposal(self) -> dict[str, Any] | None:
        """The one guess to put to the user next (highest importance, oldest first)."""
        rows = self.db.query("SELECT id FROM memories WHERE status='proposed' ORDER BY importance DESC, created_at ASC "
                             "LIMIT 1")
        return self.store.get(rows[0]["id"]) if rows else None

    async def answer_proposal(self, memory_id: int, answer: str, correction: str | None = None) -> dict[str, Any]:
        """yes -> confirmed (stated); no -> rejected (kept so it isn't proposed again); a correction
        replaces the guess with the user's own words as a stated memory."""
        current = self.store.get(memory_id)
        if current is None:
            raise KeyError(f"no memory {memory_id}")
        norm = answer.strip().lower().rstrip(".!")
        if correction:
            self.store.set_status(memory_id, "rejected")
            new_id = self.stated(correction, kind=current["kind"], tags=current["tags"])
            result = {"outcome": "corrected", "rejected": memory_id, "saved": new_id}
        elif norm in YES:
            self.store.confirm(memory_id)
            result = {"outcome": "confirmed", "id": memory_id}
        elif norm in NO:
            self.store.set_status(memory_id, "rejected")
            result = {"outcome": "rejected", "id": memory_id}
        else:
            raise ValueError("answer must be yes or no, or give a correction")
        if current["status"] == "active":  # a review answer: it counts against the week's few
            now = self.store._time()
            self.db.set_setting("memory.reviewed", json.dumps([*self._reviewed(now), now]))
        await self._emit("memory.proposal_answered", result)
        return result

    # -------------------------------------------------------------- the weekly review
    def _reviewed(self, now: float) -> list[float]:
        """When review questions were answered in the last week."""
        return [t for t in json.loads(self.db.get_setting("memory.reviewed", "[]") or "[]") if now - t < 7 * 86400]

    def review_queue(self) -> list[dict[str, Any]]:
        """"Is this still true?": the facts Basil uses most that haven't been checked or changed in a month."""
        now = self.store._time()
        return self.db.query(
            "SELECT id, content, updated_at, uses FROM memories WHERE status='active' "
            "AND kind IN ('fact','preference') AND ','||tags||',' NOT LIKE '%,insight,%' AND updated_at<=? "
            "ORDER BY uses DESC, importance DESC, updated_at LIMIT ?",
            (now - REVIEW_AFTER_S, max(0, REVIEW_PER_WEEK - len(self._reviewed(now)))))

    # -------------------------------------------------------------- rules and corrections
    def add_rule(self, words: str, source: str = "user") -> int:
        """Store a correction verbatim, in their words."""
        return self.store.remember(words.strip(), kind="rule", tags=["rule"], importance=0.9, source=source,
                                   provenance="stated", key=f"rule:{words.strip().lower()[:200]}")

    def rules(self) -> list[dict[str, Any]]:
        return self.store.list("rule", status="active")

    # -------------------------------------------------------------- forgetting
    def _forgotten(self) -> list[str]:
        return json.loads(self.db.get_setting("memory.forgotten", "[]") or "[]")

    def is_forgotten(self, content: str) -> bool:
        return any(mentions(term, content) for term in self._forgotten())

    async def forget(self, target: str, min_score: float = 0.35, limit: int | None = None) -> dict[str, Any]:
        """Delete every memory that matches ``target`` by words or by meaning. With ``limit`` (a forget Basil only
        heard), more matches than that delete nothing: The user is asked first ("held")."""
        term = target.strip().lower()
        if len(term) < 2:
            raise ValueError("say what to forget")
        deleted = []
        for row in self.db.query("SELECT id, content FROM memories WHERE kind != 'episode_summary'"):
            if mentions(term, row["content"]):
                deleted.append(row)
        for hit in self.store.recall(target, k=10, min_score=min_score, include_proposed=True):
            if hit["kind"] != "episode_summary" and hit["score"] >= min_score + 0.15 \
                    and all(hit["id"] != d["id"] for d in deleted):
                deleted.append({"id": hit["id"], "content": hit["content"]})
        if limit is not None and len(deleted) > limit:
            return {"forgot": target, "deleted": 0, "held": len(deleted), "items": [d["content"] for d in deleted]}
        for row in deleted:
            self.store.forget(int(row["id"]))
        # a conversation summary that mentions it goes too (never counted or read back: it's long, and not a fact)
        for row in self.db.query("SELECT id, content FROM memories WHERE kind = 'episode_summary'"):
            if mentions(term, row["content"]):
                self.store.forget(int(row["id"]))
        forgotten = self._forgotten()
        if term not in forgotten:
            forgotten.append(term)
            self.db.set_setting("memory.forgotten", json.dumps(forgotten))
        result = {"forgot": target, "deleted": len(deleted), "items": [d["content"] for d in deleted]}
        await self._emit("memory.forgotten", result)
        return result

    # -------------------------------------------------------------- incoming messages
    async def observe(self, text: str, source: str) -> dict[str, Any] | None:
        """Look at a user message before the model sees it. Returns what was learned, if anything.

        Only the user's own messages count (chat, voice, hud, cli), never email, pages or tools.
        """
        if source not in {"chat", "voice", "hud", "cli", "user"}:
            return None
        target = detect_forget(text)
        if target:  # said in passing (or heard from a song): a forget that reaches more than a few asks first
            return {"type": "forget", **(await self.forget(target, limit=HEARD_FORGET_MAX))}
        rule = detect_rule(text, source)
        if rule:
            rule_id = self.add_rule(rule)
            await self._emit("memory.rule_added", {"id": rule_id, "rule": rule})
            return {"type": "rule", "id": rule_id, "rule": rule}
        return None

    # -------------------------------------------------------------- context for the model
    def context_block(self, query: str, k: int = 6) -> str:
        """Rules, profile and relevant active memories. Proposed guesses are listed only as a
        question to ask, never as facts."""
        lines: list[str] = []
        rules = self.rules()
        if rules:
            lines.append("Rules from the user, in their words (follow these):")
            lines += [f"- {r['content']}" for r in rules[:30]]
        # conversation summaries can hold mail and web text, so they never ride in the context (security review, SR16)
        # filtered before the top-k cut, so piled-up summaries never crowd a stated fact out
        kinds = [x for x in KINDS if x not in ("rule", "profile", "episode_summary")]
        relevant = self.store.recall(query, k=k, kinds=kinds)
        if relevant:
            # how often a memory is leaned on: the weekly review asks about the most used first
            self.db.execute(f"UPDATE memories SET uses=uses+1 WHERE id IN ({','.join('?' * len(relevant))})",
                            [m["id"] for m in relevant])
            lines.append("Relevant memories:")
            lines += [f"- [{m['provenance']}] {m['content']}" for m in relevant]
        proposal = self.next_proposal()
        if proposal:
            lines.append("One unconfirmed guess you may check with the user if it fits naturally (it is NOT a "
                         f"fact; don't act on it): memory {proposal['id']}: {proposal['content']} "
                         f"(evidence: {proposal.get('evidence') or 'pattern seen'})")
        return "\n".join(lines)
