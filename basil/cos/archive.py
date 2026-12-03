"""Ask the archive (BACKLOG §23): one question across mail, notes, conversations, documents and decisions, answered
with a numbered citation to each source.

Plain code, no model call: each source is searched with what it already has (the inbox table for mail, the memory
store for notes and facts, conversation search for what was said, the reading shelf for saved documents, the
decision log), the best hits from each are interleaved so one noisy source can't crowd out the rest, and every hit
carries its citation: [1] Decision · Nov 27 … The brain can call the same search as a tool and quote the citations.

"search everything for the ZWA-2", "what do I have on Dana?", "ask the archive about the nomination papers"
are answered instantly.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Any, Callable

log = logging.getLogger(__name__)

SOURCES = ("decision", "mail", "note", "conversation", "document")
LABEL = {"decision": "Decision", "mail": "Mail", "note": "Note", "conversation": "Conversation",
         "document": "Document"}
PER_SOURCE = 3
MAX_HITS = 8
_WORD = re.compile(r"[a-z0-9][a-z0-9'+-]*")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "about", "with", "what", "do", "i", "have",
         "my", "me", "is", "was", "we", "did", "say", "said", "anything", "everything", "that", "this", "it", "any"}
_ASK = re.compile(r"^(?:basil[, ]+)?(?:search (?:everything|the archive|all my stuff|it all) (?:for|about) "
                  r"|ask the archive (?:about |for )?|what do (?:i|we) have on |find everything (?:on|about) )"
                  r"(?P<q>.{2,120}?)\??$")  # "what do you know about X?" stays the people dossier's
_WHEN = re.compile(r"^(?:(?:this|next|on) )?(?:today|tonight|tomorrow|(?:this |next )?(?:week|weekend|month)|"
                   r"(?:mon|tues|wednes|thurs|fri|satur|sun)day(?: morning| afternoon| night)?|my (?:plate|calendar|"
                   r"schedule)|deck|the calendar|the schedule)$")


def words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 1}


def _short(text: str, n: int = 160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _day(value: Any) -> str:
    """'Nov 27' from an ISO date/datetime string or a unix time; '' when it can't be read."""
    try:
        if isinstance(value, (int, float)) and value > 0:
            d = datetime.fromtimestamp(float(value))
        else:
            s = str(value or "").strip()
            if not s:
                return ""
            d = datetime.fromisoformat(s.replace("Z", "+00:00")[:25])
    except (ValueError, OSError, OverflowError):
        return ""
    return f"{d:%b} {d.day}"


class Archive:
    def __init__(self, db: Any = None, memory: Any = None, convo: Any = None, reading: Any = None,
                 decisions: Any = None, vault: Callable[[str], list[dict[str, Any]]] | None = None) -> None:
        self.db, self.memory, self.convo, self.reading, self.decisions = db, memory, convo, reading, decisions
        self.vault = vault  # the document vault's passage search: [{file, passage}]

    # ------------------------------------------------------------------ one finder per source
    def _decisions(self, q: str) -> list[dict[str, Any]]:
        if self.decisions is None or not words(q):
            return []
        return [{"source": "decision", "date": _day(r.get("day")), "title": _short(r.get("what"), 120),
                 "text": _short(r.get("why") or r.get("topic") or ""), "ref": {"decision": r.get("id")}}
                for r in self.decisions.search(q, limit=PER_SOURCE)]

    def _mail(self, q: str) -> list[dict[str, Any]]:
        want = words(q)
        if self.db is None or not want:
            return []
        try:
            rows = self.db.query("SELECT msg_id, sender, subject, snippet, summary, received FROM inbox_items "
                                 "ORDER BY received DESC LIMIT 600")
        except Exception:  # noqa: BLE001  (no inbox table yet)
            return []
        scored = []
        for r in rows:
            subject = words(str(r["subject"] or ""))
            have = words(f"{r['sender']} {r['snippet']} {r['summary']}") | subject
            score = len(want & have) + 0.5 * len(want & subject)
            if score and len(want & have) >= max(1, (len(want) + 1) // 2):
                scored.append((score, r))
        scored.sort(key=lambda s: -s[0])  # stable: newest first among equals
        out = []
        for _, r in scored[:PER_SOURCE]:
            sender = re.sub(r"\s*<[^>]+>", "", str(r["sender"] or "")).strip().strip('"') or "someone"
            out.append({"source": "mail", "date": _day(r["received"]), "title": _short(f"{sender}: {r['subject']}", 120),
                        "text": _short(r["summary"] or r["snippet"] or ""), "ref": {"mail": r["msg_id"]}})
        return out

    def _notes(self, q: str) -> list[dict[str, Any]]:
        if self.memory is None:
            return []
        want = words(q)
        out = []
        for r in self.memory.recall(q, k=PER_SOURCE * 2, min_score=0.3):
            text = str(r.get("content") or "")
            if want and not (want & words(text)) and float(r.get("score") or 0) < 0.45:
                continue  # a loose semantic match with no shared word isn't worth citing
            out.append({"source": "note", "date": _day(r.get("created_at")), "title": _short(text, 120), "text": "",
                        "ref": {"memory": r.get("id")}})
        return out[:PER_SOURCE]

    def _conversations(self, q: str) -> list[dict[str, Any]]:
        if self.convo is None:
            return []
        out = []
        for m in self.convo.search(q, k=PER_SOURCE):
            said = m.get("you") or m.get("basil") or ""
            out.append({"source": "conversation", "date": str(m.get("date") or ""), "title": _short(said, 120),
                        "text": _short(m.get("basil") if m.get("you") else ""), "ref": {"episode": m.get("id")}})
        return out

    def _documents(self, q: str, vault: Callable[[str], list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
        """His own papers (the vault: closing docs, letters, syllabi) first, then the reading shelf."""
        if not words(q):
            return []
        filed: list[dict[str, Any]] = []
        if vault is not None:
            try:
                filed = [{"source": "document", "date": "", "title": _short(m["file"], 120),
                          "text": _short(m["passage"]), "ref": {"file": m["file"]}} for m in vault(q)]
            except Exception:  # noqa: BLE001  (an unreadable vault never hides the reading shelf)
                log.debug("archive: vault search failed", exc_info=True)
        shelf = [] if self.reading is None else [
            {"source": "document", "date": _day(r.get("day")), "title": _short(r.get("title"), 120),
             "text": _short(r.get("summary")), "ref": {"reading": r.get("id"), "url": r.get("url") or ""}}
            for r in self.reading.search(q, limit=PER_SOURCE)]
        return (filed[:PER_SOURCE - 1] + shelf + filed[PER_SOURCE - 1:])[:PER_SOURCE]  # neither crowds the other out

    # ------------------------------------------------------------------ the question
    async def ask_off_loop(self, question: str, sources: list[str] | None = None) -> dict[str, Any]:
        """``ask`` with the vault searched on a thread first: it hashes and parses PDFs, which stalled voice."""
        q = " ".join(str(question or "").split())[:200]
        found: list[dict[str, Any]] = []
        if self.vault is not None and len(q) >= 2 and (not sources or "document" in sources
                                                       or not set(sources) & set(SOURCES)):
            try:
                found = await asyncio.to_thread(self.vault, q)
            except Exception:  # noqa: BLE001  (an unreadable vault never hides the other sources)
                log.debug("archive: vault search failed", exc_info=True)
        return self.ask(question, sources, vault=lambda _q: found)

    def ask(self, question: str, sources: list[str] | None = None,
            vault: Callable[[str], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        q = " ".join(str(question or "").split())[:200]
        if len(q) < 2:
            raise ValueError("what should I look for?")
        finders: dict[str, Callable[[str], list[dict[str, Any]]]] = {
            "decision": self._decisions, "mail": self._mail, "note": self._notes,
            "conversation": self._conversations,
            "document": lambda text: self._documents(text, vault or self.vault)}
        want = [s for s in (sources or SOURCES) if s in finders] or list(SOURCES)
        found: dict[str, list[dict[str, Any]]] = {}
        missing: list[str] = []
        for s in want:
            try:
                found[s] = finders[s](q)
            except Exception:  # noqa: BLE001  (one broken source never sinks the answer)
                log.debug("archive: %s search failed", s, exc_info=True)
                missing.append(s)
        hits: list[dict[str, Any]] = []
        for rank in range(PER_SOURCE):  # round robin: each source's best first
            for s in want:
                row = (found.get(s) or [])[rank:rank + 1]
                if row and len(hits) < MAX_HITS:
                    hits.append(row[0])
        for i, h in enumerate(hits, 1):
            h["cite"] = i
            h["label"] = LABEL[h["source"]]
        return {"question": q, "hits": hits, "searched": [s for s in want if s not in missing],
                "unavailable": missing, "say": self.say(q, hits)}

    @staticmethod
    def say(q: str, hits: list[dict[str, Any]]) -> str:
        if not hits:
            return f"Nothing in your mail, notes, conversations, documents or decisions mentions {q}."
        bits = []
        for h in hits[:5]:
            when = f" · {h['date']}" if h.get("date") else ""
            bits.append(f"[{h['cite']}] {h['label']}{when}: {h['title']}")
        more = f" And {len(hits) - 5} more." if len(hits) > 5 else ""
        kinds = sorted({h["source"] for h in hits}, key=SOURCES.index)
        return (f"On {q}, {len(hits)} hit{'s' if len(hits) != 1 else ''} across "
                f"{', '.join(LABEL[k].lower() for k in kinds)}. " + " ".join(bits) + more)

    # ------------------------------------------------------------------ instantly, by voice or chat
    def question_in(self, text: str) -> str | None:
        orig = re.sub(r"\s+", " ", str(text or "").strip()).rstrip("!.")
        t = orig.lower()
        m = _ASK.match(t)
        if not m:
            return None
        q = (orig[m.start("q"):m.end("q")] if len(orig) == len(t) else m.group("q")).strip(" ?\"'")  # The user's casing
        if _WHEN.match(q.lower()) or not words(q):  # "what do I have on Monday?" is the calendar's question
            return None
        return q

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        q = self.question_in(t)
        if not q:
            return None
        try:
            return (await self.ask_off_loop(q))["say"], "archive"
        except ValueError:
            return None


def register_archive_tools(registry: Any, archive: Archive) -> None:
    from ..skills.registry import Tool, obj_schema

    async def ask_archive(a: dict[str, Any], c: Any) -> Any:
        try:
            return await archive.ask_off_loop(str(a.get("question") or ""), list(a.get("sources") or []) or None)
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "ask_archive", "Search everything the user has at once: mail (the inbox), notes and facts Basil remembers, past "
                       "conversations, documents (the vault and the reading shelf) and the decision log. Returns hits with a "
                       "citation number, source, date and title; answer with those citations ([1], [2]) so the user can "
                       "see where each fact came from. Optional sources narrows it: decision, mail, note, "
                       "conversation, document.",
        obj_schema({"question": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string", "enum": list(SOURCES)}}},
                   required=["question"]),
        # not for self-written skills: it returns vault passages, and search_documents is closed to them
        ask_archive, category="info", timeout_s=20, skill_callable=False))
