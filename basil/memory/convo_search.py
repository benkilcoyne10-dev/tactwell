"""Search everything the user and Basil have said ("what did I decide about the gym floor?").

Runs over the ``episodes`` log (every chat and voice turn) with the same local embedder as memories, so it's
offline and costs no model call. Ranking blends meaning (cosine over hashed word/bigram/trigram features),
plain word overlap (so a name or a model number still hits) and a light nudge toward recent talk. Each hit is
returned as a *moment*: The user's line and Basil's answer together, with the date and a short snippet.

The vector index lives in memory and grows incrementally (only new episodes are embedded on each search);
"zz-test" sessions never appear, like everywhere else in the user's history.
"""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime
from typing import Any

import numpy as np

from ..db import Database
from ..security import mask_pin
from .embeddings import Embedder, HashingEmbedder

_WORD = re.compile(r"[a-z0-9']+")
_STOP = frozenset("a an the and or of to in on at for is are was were be it this that my me i you we what did "
                  "do about how when where who why with from have has had our your said say".split())
MAX_INDEX = 20000  # most recent episodes kept searchable in memory (~40 MB at 512 dims)


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


def snippet(text: str, terms: set[str], width: int = 220) -> str:
    """The part of ``text`` around the first query word, trimmed to ``width`` characters."""
    flat = " ".join(text.split())
    if len(flat) <= width:
        return flat
    low = flat.lower()
    hits = [low.find(t) for t in terms if t and low.find(t) >= 0]
    at = min(hits) if hits else 0
    start = max(0, at - width // 3)
    if start:
        space = flat.find(" ", start)
        start = space + 1 if 0 <= space < at else start
    piece = flat[start:start + width].rstrip()
    return ("…" if start else "") + piece + ("…" if start + width < len(flat) else "")


class ConversationSearch:
    def __init__(self, db: Database, embedder: Embedder | None = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.embedder = embedder or HashingEmbedder()
        self._time = time_fn
        self._ids: list[int] = []
        self._vecs = np.zeros((0, self.embedder.dim), dtype=np.float32)
        self._last_id = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ index
    def reset(self) -> None:
        """Drop the index (the history was forgotten)."""
        with self._lock:
            self._ids, self._last_id = [], 0
            self._vecs = np.zeros((0, self.embedder.dim), dtype=np.float32)

    def refresh(self) -> int:
        """Embed episodes logged since the last search. Returns how many were added."""
        with self._lock:
            rows = self.db.query("SELECT id, content FROM episodes WHERE id>? AND session NOT LIKE 'zz-test%' "
                                 "ORDER BY id LIMIT ?", (self._last_id, MAX_INDEX))
            if not rows:
                return 0
            fresh = np.vstack([self.embedder.embed(str(r["content"])[:4000]) for r in rows]).astype(np.float32)
            self._ids.extend(int(r["id"]) for r in rows)
            self._vecs = np.vstack([self._vecs, fresh]) if len(self._vecs) else fresh
            if len(self._ids) > MAX_INDEX:
                cut = len(self._ids) - MAX_INDEX
                self._ids, self._vecs = self._ids[cut:], self._vecs[cut:]
            self._last_id = int(rows[-1]["id"])
            return len(rows)

    # ------------------------------------------------------------------ search
    def search(self, query: str, k: int = 5, days: int | None = None, min_score: float = 0.12) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        self.refresh()
        if not self._ids:
            return []
        terms = _words(query)
        qvec = self.embedder.embed(query)
        sims = self._vecs @ qvec  # vectors are unit length
        now = self._time()
        since = now - days * 86400 if days else None
        if since:  # rank only the window: older, better-scoring talk must not crowd it out
            fresh = {int(r["id"]) for r in self.db.query("SELECT id FROM episodes WHERE ts>=?", (since,))}
            sims = np.where([i in fresh for i in self._ids], sims, -np.inf)
        order = np.argsort(-sims)[: max(60, k * 12)]
        cand_ids = [self._ids[i] for i in order]
        marks = ",".join("?" * len(cand_ids))
        rows = {int(r["id"]): r for r in self.db.query(
            f"SELECT id, ts, session, role, content FROM episodes WHERE id IN ({marks})", cand_ids)}
        scored: list[tuple[float, dict[str, Any]]] = []
        for i in order:
            row = rows.get(self._ids[i])
            if row is None or (since and row["ts"] < since):
                continue
            words = _words(str(row["content"]))
            overlap = len(terms & words) / len(terms) if terms else 0.0
            age_days = max(0.0, (now - float(row["ts"])) / 86400)
            score = float(sims[i]) + 0.25 * overlap + 0.05 * math.exp(-age_days / 60)
            if score >= min_score and (overlap > 0 or float(sims[i]) >= 0.3):
                scored.append((score, row))
        scored.sort(key=lambda s: -s[0])
        moments: list[dict[str, Any]] = []
        used: set[int] = set()
        for score, row in scored:
            if int(row["id"]) in used:
                continue
            moment = self._moment(row, terms, score)
            if any(x in used for x in moment["episode_ids"]):
                continue
            used.update(moment["episode_ids"])
            moments.append(moment)
            if len(moments) >= k:
                break
        return moments

    def _moment(self, row: dict[str, Any], terms: set[str], score: float) -> dict[str, Any]:
        """The hit plus the other half of the exchange (the user's question and Basil's answer)."""
        if row["role"] == "user":
            other = self.db.one("SELECT id, role, content FROM episodes WHERE session=? AND id>? ORDER BY id LIMIT 1",
                                (row["session"], row["id"]))
            pair = (row, other if other and other["role"] == "assistant" else None)
        else:
            other = self.db.one("SELECT id, role, content FROM episodes WHERE session=? AND id<? "
                                "ORDER BY id DESC LIMIT 1", (row["session"], row["id"]))
            pair = (other if other and other["role"] == "user" else None, row)
        owner, basil = pair
        when = datetime.fromtimestamp(float(row["ts"]))
        return {
            "id": int(row["id"]), "ts": float(row["ts"]), "date": when.strftime("%a %b ") + str(when.day),
            "session": row["session"], "score": round(score, 3),
            "matched": row["role"],
            "you": snippet(mask_pin(str(owner["content"])), terms) if owner else "",
            "basil": snippet(mask_pin(str(basil["content"])), terms) if basil else "",
            "episode_ids": [int(x["id"]) for x in pair if x],
        }


def describe(moments: list[dict[str, Any]]) -> str:
    """One line per moment, for voice or a quick reply."""
    if not moments:
        return "I couldn't find that in anything we've said."
    lines = []
    for m in moments:
        said = f"you said \"{m['you']}\"" if m["you"] else ""
        answer = f"I said \"{m['basil']}\"" if m["basil"] else ""
        lines.append(f"{m['date']}: " + "; ".join(x for x in (said, answer) if x))
    return "\n".join(lines)
