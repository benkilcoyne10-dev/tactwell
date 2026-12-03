"""Board meeting digests: the school district agenda or minutes, boiled down to what changed and why it
matters to the user's run.

The user pastes the text (or says "digest this" with it in chat); Claude reads it once with a strict JSON schema and
returns the decisions and proposals, each with a plain "why it matters", the numbers involved and the topics,
plus the questions a candidate should be ready for. The digest is saved by meeting date, so "what did the
board do about the referendum?" answers from every digest, and the digest's topics line up with the issues
voters raise (basil/cos/voter_talks.py). Only what's in the document goes in: anything not stated is left out
rather than guessed, and the source text's length and a short hash are kept so a digest can be traced back.
"""
from __future__ import annotations

from ..localpack import L

import hashlib
import json
import logging
import time
from datetime import date
from typing import Any

log = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS board_digests(
    id INTEGER PRIMARY KEY,
    meeting TEXT NOT NULL,             -- YYYY-MM-DD
    kind TEXT NOT NULL DEFAULT 'minutes',
    title TEXT NOT NULL DEFAULT '',
    digest TEXT NOT NULL,              -- JSON from the model, cleaned
    source_hash TEXT NOT NULL,
    source_chars INTEGER NOT NULL,
    created_at REAL NOT NULL
);
"""
KINDS = ("agenda", "minutes")
OUT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"what": {"type": "string"}, "status": {"type": "string", "enum": ["decided", "proposed", "discussed"]},
                           "why_it_matters": {"type": "string"}, "numbers": {"type": "string"},
                           "topics": {"type": "array", "items": {"type": "string"}}},
            "required": ["what", "status", "why_it_matters", "numbers", "topics"], "additionalProperties": False}},
        "questions": {"type": "array", "items": {"type": "string"}},
        "statements": {"type": "array", "items": {  # the board record tracker: only what the document attributes
            "type": "object",
            "properties": {"member": {"type": "string"}, "said": {"type": "string"}, "item": {"type": "string"}},
            "required": ["member", "said", "item"], "additionalProperties": False}},
    },
    "required": ["headline", "items", "questions", "statements"], "additionalProperties": False,
}
SYSTEM = (
    L("You digest the school district (Franklin) school board agenda or minutes for the user, who is running for "
    "the board. List what was decided, proposed or discussed, most consequential first, at most 8 items. For each: "
    "what it is in plain words, why it matters to families and taxpayers in one sentence, the dollar amounts, votes "
    "or dates stated (empty if none), and 1-3 short topics (budget, referendum, facilities, staffing, curriculum, "
    "safety, athletics, transportation, policy...). Then up to 3 questions a candidate should be ready to answer "
    "about it. Then, under statements, up to 8 positions the document attributes to a named board member (who, "
    "what they said in a short faithful paraphrase or quote, and the item); none if it attributes none. "
    "Use only what the document says; never guess figures, names or outcomes. A one-line headline first."))


def _text_of(message: Any) -> str:
    content = message.get("content") if isinstance(message, dict) else getattr(message, "content", [])
    return "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or ""
                   for b in content or [] if (b.get("type") if isinstance(b, dict) else getattr(b, "type", "")) == "text")


def clean_digest(raw: dict[str, Any]) -> dict[str, Any]:
    items = []
    for it in (raw.get("items") or [])[:8]:
        if not isinstance(it, dict) or not str(it.get("what") or "").strip():
            continue
        items.append({"what": " ".join(str(it["what"]).split())[:240],
                      "status": it.get("status") if it.get("status") in ("decided", "proposed", "discussed") else "discussed",
                      "why_it_matters": " ".join(str(it.get("why_it_matters") or "").split())[:300],
                      "numbers": " ".join(str(it.get("numbers") or "").split())[:160],
                      "topics": [" ".join(str(t).lower().split())[:30] for t in (it.get("topics") or [])[:3] if str(t).strip()]})
    statements = []
    for st in (raw.get("statements") or [])[:8]:
        if isinstance(st, dict) and str(st.get("member") or "").strip() and str(st.get("said") or "").strip():
            statements.append({k: " ".join(str(st.get(k) or "").split())[:cap]
                               for k, cap in (("member", 60), ("said", 300), ("item", 160))})
    return {"headline": " ".join(str(raw.get("headline") or "").split())[:200], "items": items,
            "questions": [" ".join(str(q).split())[:240] for q in (raw.get("questions") or [])[:3] if str(q).strip()],
            "statements": statements}


class BoardDigests:
    def __init__(self, db: Any, brain: Any, clock: Any, model: str = "") -> None:
        self.db = db
        self.brain = brain
        self.clock = clock
        self.model = model
        self.db.conn.executescript(SCHEMA_SQL)

    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "digest": json.loads(row["digest"])}

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        return [self._fmt(r) for r in self.db.query(
            "SELECT * FROM board_digests ORDER BY meeting DESC, id DESC LIMIT ?", (int(limit),))]

    def get(self, did: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM board_digests WHERE id=?", (int(did),))
        return self._fmt(row) if row else None

    def remove(self, did: int) -> bool:
        return self.db.execute("DELETE FROM board_digests WHERE id=?", (int(did),)).rowcount > 0

    def search(self, topic: str) -> list[dict[str, Any]]:
        """Items across every digest whose topics or text mention ``topic``, newest meeting first."""
        want = " ".join((topic or "").lower().split())
        out = []
        for d in self.list(200):
            for it in d["digest"]["items"]:
                hay = f"{it['what']} {it['why_it_matters']} {' '.join(it['topics'])}".lower()
                if want and want in hay:
                    out.append({"meeting": d["meeting"], "kind": d["kind"], **it})
        return out

    async def digest(self, text: str, meeting: str, kind: str = "minutes", title: str = "") -> dict[str, Any]:
        text = (text or "").strip()
        if len(text) < 200:
            raise ValueError("paste the agenda or minutes text (it's too short to digest)")
        if kind not in KINDS:
            raise ValueError("kind is agenda or minutes")
        try:
            meeting = date.fromisoformat(str(meeting)[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("meeting date must be YYYY-MM-DD") from exc
        source_hash = hashlib.sha1(text.encode()).hexdigest()[:12]
        dupe = self.db.one("SELECT id FROM board_digests WHERE source_hash=?", (source_hash,))
        if dupe:
            return {**self.get(int(dupe["id"])), "cached": True}  # type: ignore[dict-item]
        if self.brain is None or not getattr(self.brain, "available", False):
            raise RuntimeError("Digesting a board document needs the Anthropic API key")
        from ..brain.replies import room

        kwargs: dict[str, Any] = {
            "model": self.model or getattr(getattr(self.brain, "settings", None), "model", "") or "claude-opus-5-5",
            "max_tokens": room(4000, "medium"), "system": SYSTEM,  # the digest, plus room to think about a long document
            "messages": [{"role": "user", "content": f"{kind.capitalize()} for the {meeting} meeting"
                                                     f"{f' ({title})' if title else ''}:\n\n{text[:60000]}"}],
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": OUT_SCHEMA}},
        }
        async with self.brain.client.beta.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(kwargs["model"], message.get("usage") if isinstance(message, dict)
                              else getattr(message, "usage", None), "board_digest")
            except Exception:  # noqa: BLE001
                log.debug("usage ledger record failed", exc_info=True)
        try:
            digest = clean_digest(json.loads(_text_of(message) or "{}"))
        except json.JSONDecodeError:
            digest = {"headline": "", "items": [], "questions": []}
        if not digest["items"]:
            raise RuntimeError("Nothing to digest came out of that document")
        from .boardrecord import parse_votes

        digest["votes"] = parse_votes(text)  # each motion's roll call, read from the minutes in plain code
        cur = self.db.execute(
            "INSERT INTO board_digests(meeting, kind, title, digest, source_hash, source_chars, created_at) "
            "VALUES(?,?,?,?,?,?,?)", (meeting, kind, " ".join(title.split())[:120], json.dumps(digest), source_hash,
                                      len(text), time.time()))
        return {**self.get(int(cur.lastrowid)), "cached": False}  # type: ignore[dict-item]


def register_board_tools(registry: Any, digests: BoardDigests) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def board_digest(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "board documents are digested only when the user shares one"}
        try:
            return await digests.digest(str(a.get("text") or ""), str(a.get("meeting") or ""),
                                        str(a.get("kind") or "minutes"), str(a.get("title") or ""))
        except (ValueError, RuntimeError) as exc:
            return {"error": str(exc)}

    async def board_digests(a: dict[str, Any], c: Any) -> Any:
        if a.get("topic"):
            hits = digests.search(str(a["topic"]))
            return {"topic": a["topic"], "items": hits[:12],
                    "note": "From saved board digests only; if none, say the digests don't cover it."}
        rows = [{"id": d["id"], "meeting": d["meeting"], "kind": d["kind"], "headline": d["digest"]["headline"]}
                for d in digests.list(12)]
        return {"digests": rows, "note": "Saved the school district board digests, newest first."}

    registry.register(Tool(
        "board_digest", "Digest the school district board agenda or minutes that the user pasted or shared: what "
        "was decided or proposed, why it matters, the numbers, and questions to be ready for. Saved by meeting date.",
        obj_schema({"text": {"type": "string", "minLength": 200}, "meeting": {"type": "string", "description": "YYYY-MM-DD"},
                    "kind": {"type": "string", "enum": list(KINDS)}, "title": {"type": "string"}}, ["text", "meeting"]),
        board_digest, category="cos", skill_callable=False, timeout_s=120))
    registry.register(Tool(
        "board_digests", "Saved school board meeting digests, or every item on a topic across them ('what has the "
        "board done about the referendum?').", obj_schema({"topic": {"type": "string"}}, []), board_digests,
        category="cos"))
