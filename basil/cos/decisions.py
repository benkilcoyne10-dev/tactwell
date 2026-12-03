"""Decision log: what the user decided, when, and why, so "what did we decide about X?" has a real answer.

Basil records a decision only when the user states one in conversation ("go with the ZWA-2", "we'll skip
the trial"), with the reason as the user gave it. Search is local word matching over the decision, the why
and the topic; nothing leaves the PC.
"""
from __future__ import annotations

import re
import time
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions(
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    session TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
"""
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")
_STOP = {"the", "a", "an", "to", "of", "and", "or", "we", "i", "about", "what", "did", "decide", "decided", "on",
         "for", "with", "go", "is", "it", "that", "this", "in", "my", "our"}


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 1}


class Decisions:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)

    def add(self, what: str, why: str = "", topic: str = "", session: str = "") -> dict[str, Any]:
        what = " ".join((what or "").split())[:300]
        if len(what) < 3:
            raise ValueError("what was decided?")
        day = self.clock.now().date().isoformat()
        cur = self.db.execute("INSERT INTO decisions(what, why, topic, day, session, created_at) VALUES(?,?,?,?,?,?)",
                              (what, " ".join((why or "").split())[:500], " ".join((topic or "").split())[:80], day,
                               session[:80], time.time()))
        return self.get(int(cur.lastrowid))

    def get(self, decision_id: int) -> dict[str, Any]:
        return self.db.one("SELECT id, what, why, topic, day FROM decisions WHERE id=?", (decision_id,))

    def recent(self, limit: int = 5) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, what, why, topic, day FROM decisions ORDER BY created_at DESC, id DESC LIMIT ?",
                             (max(1, min(limit, 50)),))

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Decisions that share words with the question, best match first, newest breaking ties."""
        want = _words(query)
        if not want:
            return self.recent(limit)
        scored = []
        for row in self.db.query("SELECT id, what, why, topic, day, created_at FROM decisions"):
            have = _words(f"{row['what']} {row['why']} {row['topic']} {row['topic']}")
            score = len(want & have)
            if score:
                scored.append((score, row["created_at"], row))
        scored.sort(key=lambda s: (-s[0], -s[1]))
        return [{k: v for k, v in r.items() if k != "created_at"} for _, _, r in scored[:limit]]

    def delete(self, decision_id: int) -> bool:
        return self.db.execute("DELETE FROM decisions WHERE id=?", (decision_id,)).rowcount > 0


def register_decision_tools(registry: Any, decisions: Decisions) -> None:
    from ..skills.registry import Tool, obj_schema

    async def log_decision(a: dict[str, Any], c: Any) -> Any:
        from ..security import PERSON_SOURCES

        if getattr(c, "source", "") not in PERSON_SOURCES:  # only the user decides; background turns never log one
            return {"error": "decisions are only logged from the user's own conversation"}
        return {"saved": decisions.add(a["what"], a.get("why", ""), a.get("topic", ""), getattr(c, "session", "") or "")}

    async def find_decisions(a: dict[str, Any], c: Any) -> Any:
        found = decisions.search(a.get("query", ""), int(a.get("limit", 5)))
        return {"decisions": found, "note": "" if found else "No decision on that in the log."}

    registry.register(Tool(
        "log_decision", "Save a decision the user just made in conversation (e.g. 'go with the ZWA-2'), with the "
        "reason in their words and a short topic. Only for decisions the user states, never for your suggestions.",
        obj_schema({"what": {"type": "string", "minLength": 3, "maxLength": 300},
                    "why": {"type": "string", "maxLength": 500},
                    "topic": {"type": "string", "maxLength": 80}}, ["what"]), log_decision, category="tasks"))
    registry.register(Tool(
        "find_decisions", "Look up what the user decided before ('what did we decide about the Z-Wave stick?'). "
        "Answer from these rows with the date; if none match, say there's no record rather than guess.",
        obj_schema({"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 20}}),
        find_decisions, category="tasks"))
