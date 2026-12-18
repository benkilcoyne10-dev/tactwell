"""Long-term memory: facts, preferences, learned routines and an episodic log."""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable

import numpy as np

from .. import chainlog
from ..db import Database
from ..security import mask_pin
from .embeddings import Embedder, HashingEmbedder, cosine

KINDS = ("fact", "preference", "rule", "routine", "note", "episode_summary", "profile")
LESSON = "lesson"  # what a correction taught (memory/corrections.py): saved here, but no tool may write one
PROVENANCE = ("stated", "inferred")
STATUSES = ("active", "proposed", "rejected")


def _to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def _from_blob(blob: bytes | None, dim: int) -> np.ndarray:
    if not blob:
        return np.zeros(dim, dtype=np.float32)
    return np.frombuffer(blob, dtype=np.float32)


def light_action(on: object, brightness: object = None) -> str:
    """How a light setting is logged: "off", "on", or "on 20%" when it was dimmed (the skill writer replays it)."""
    if on is False or brightness == 0:
        return "off"
    if isinstance(brightness, (int, float)) and 0 < brightness < 100:
        return f"on {round(brightness)}%"
    return "on"


class MemoryStore:
    def __init__(self, db: Database, embedder: Embedder | None = None, time_fn=time.time) -> None:
        self.db = db
        self.embedder = embedder or HashingEmbedder()
        self._time = time_fn

    # --------------------------------------------------------------- memories
    def remember(
        self,
        content: str,
        kind: str = "fact",
        tags: Iterable[str] | None = None,
        importance: float = 0.5,
        source: str = "user",
        key: str | None = None,
        dedupe_threshold: float = 0.92,
        provenance: str = "stated",
        status: str | None = None,
        evidence: str = "",
    ) -> int:
        """Save a memory. Inferred memories start as ``proposed`` and don't change behaviour
        until the user confirms them; stated ones are active at once."""
        content = content.strip()
        if not content:
            raise ValueError("memory content is empty")
        if kind not in KINDS and kind != LESSON:
            raise ValueError(f"kind must be one of {KINDS}")
        if provenance not in PROVENANCE:
            raise ValueError(f"provenance must be one of {PROVENANCE}")
        status = status or ("proposed" if provenance == "inferred" else "active")
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        now = self._time()
        vec = self.embedder.embed(content)
        tag_text = ",".join(sorted({t.strip().lower() for t in (tags or []) if t.strip()}))
        if key:
            existing = self.db.one("SELECT id FROM memories WHERE key=?", (key,))
            if existing:
                current = self.db.one("SELECT status, provenance, content FROM memories WHERE id=?", (existing["id"],))
                keep_status = current["status"]
                if provenance == "stated":
                    keep_status = "active"
                elif current["content"] != content and current["status"] == "rejected":
                    keep_status = "proposed"
                elif current["status"] == "rejected":
                    return int(existing["id"])  # he already said no to this exact guess
                self.db.execute(
                    "UPDATE memories SET content=?, kind=?, tags=?, importance=?, source=?, updated_at=?, embedding=?, "
                    "provenance=?, status=?, evidence=? WHERE id=?",
                    (content, kind, tag_text, importance, source, now, _to_blob(vec),
                     provenance if provenance == "stated" else current["provenance"], keep_status, evidence,
                     existing["id"]),
                )
                return int(existing["id"])
        else:
            words = re.findall(r"\w+", content.lower())
            for row in self.db.query("SELECT id, content, embedding, provenance, status FROM memories WHERE kind=?",
                                     (kind,)):
                # close is enough to stay quiet about a guess he said no to; only the same words may overwrite a row
                # (long facts that differ in one name or number score above the threshold)
                if (provenance == "inferred" and row["status"] == "rejected"
                        and cosine(vec, _from_blob(row["embedding"], self.embedder.dim)) >= dedupe_threshold):
                    return int(row["id"])
                if re.findall(r"\w+", row["content"].lower()) == words:
                    new_prov = "stated" if "stated" in (provenance, row["provenance"]) else "inferred"
                    new_status = "active" if provenance == "stated" else row["status"]
                    self.db.execute(
                        "UPDATE memories SET content=?, tags=?, importance=MAX(importance, ?), updated_at=?, embedding=?, "
                        "provenance=?, status=? WHERE id=?",
                        (content, tag_text, importance, now, _to_blob(vec), new_prov, new_status, row["id"]),
                    )
                    return int(row["id"])
        cursor = self.db.execute(
            "INSERT INTO memories(kind, content, tags, importance, source, key, created_at, updated_at, embedding, "
            "provenance, status, evidence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (kind, content, tag_text, importance, source, key, now, now, _to_blob(vec), provenance, status, evidence),
        )
        return int(cursor.lastrowid)

    def _row(self, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row.pop("embedding", None)
        row["tags"] = [t for t in row.get("tags", "").split(",") if t]
        return row

    def get(self, memory_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM memories WHERE id=?", (memory_id,))
        return self._row(row) if row else None

    def list(self, kind: str | None = None, limit: int = 200, status: str | None = None) -> list[dict[str, Any]]:
        clauses, params = [], []
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        if status:
            clauses.append("status=?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.query(f"SELECT * FROM memories {where} ORDER BY updated_at DESC LIMIT ?", (*params, limit))
        return [self._row(r) for r in rows]

    def set_status(self, memory_id: int, status: str) -> dict[str, Any]:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        if self.db.execute("UPDATE memories SET status=?, updated_at=? WHERE id=?",
                           (status, self._time(), memory_id)).rowcount == 0:
            raise KeyError(f"no memory {memory_id}")
        return self.get(memory_id)  # type: ignore[return-value]

    def confirm(self, memory_id: int) -> dict[str, Any]:
        """The user said a guess is right: it becomes stated and active."""
        if self.db.execute("UPDATE memories SET status='active', provenance='stated', updated_at=? WHERE id=?",
                           (self._time(), memory_id)).rowcount == 0:
            raise KeyError(f"no memory {memory_id}")
        return self.get(memory_id)  # type: ignore[return-value]

    def update(
        self,
        memory_id: int,
        content: str | None = None,
        tags: Iterable[str] | None = None,
        importance: float | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        current = self.db.one("SELECT * FROM memories WHERE id=?", (memory_id,))
        if current is None:
            raise KeyError(f"no memory {memory_id}")
        new_content = content.strip() if content is not None else current["content"]
        new_tags = ",".join(sorted({t.strip().lower() for t in tags if t.strip()})) if tags is not None else current["tags"]
        new_importance = importance if importance is not None else current["importance"]
        new_kind = kind or current["kind"]
        if new_kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        self.db.execute(
            "UPDATE memories SET content=?, tags=?, importance=?, kind=?, updated_at=?, embedding=? WHERE id=?",
            (new_content, new_tags, new_importance, new_kind, self._time(),
             _to_blob(self.embedder.embed(new_content)), memory_id),
        )
        return self.get(memory_id)  # type: ignore[return-value]

    def forget(self, memory_id: int) -> bool:
        return self.db.execute("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount > 0

    def recall(
        self,
        query: str,
        k: int = 5,
        kinds: Iterable[str] | None = None,
        min_score: float = 0.12,
        include_proposed: bool = False,
    ) -> list[dict[str, Any]]:
        qvec = self.embedder.embed(query)
        qwords = set(query.lower().split())
        kind_list = list(kinds or [])
        statuses = ("active", "proposed") if include_proposed else ("active",)
        status_sql = f"status IN ({','.join('?' * len(statuses))})"
        if kind_list:
            marks = ",".join("?" * len(kind_list))
            rows = self.db.query(f"SELECT * FROM memories WHERE kind IN ({marks}) AND {status_sql}",
                                 (*kind_list, *statuses))
        else:
            rows = self.db.query(f"SELECT * FROM memories WHERE {status_sql}", statuses)
        scored = []
        for row in rows:
            sim = cosine(qvec, _from_blob(row["embedding"], self.embedder.dim))
            overlap = len(qwords & set(row["content"].lower().split())) / (len(qwords) or 1)
            score = sim + 0.1 * overlap + 0.05 * float(row["importance"])
            if sim >= min_score or overlap > 0.5:
                item = self._row(row)
                item["score"] = round(score, 4)
                scored.append(item)
        scored.sort(key=lambda r: r["score"], reverse=True)
        return scored[:k]

    def stats(self) -> dict[str, int]:
        rows = self.db.query("SELECT kind, COUNT(*) AS n FROM memories GROUP BY kind")
        return {r["kind"]: r["n"] for r in rows}

    # --------------------------------------------------------------- episodes
    def log_episode(self, session: str, role: str, content: str, meta: dict[str, Any] | None = None) -> None:
        self.db.execute(
            "INSERT INTO episodes(ts, session, role, content, meta) VALUES(?,?,?,?,?)",
            (self._time(), session, role, mask_pin(content)[:20000], json.dumps(meta or {}, default=str)),
        )

    def recent_episodes(self, limit: int = 20, session: str | None = None) -> list[dict[str, Any]]:
        if session:
            rows = self.db.query("SELECT * FROM episodes WHERE session=? ORDER BY id DESC LIMIT ?", (session, limit))
        else:
            rows = self.db.query("SELECT * FROM episodes ORDER BY id DESC LIMIT ?", (limit,))
        for row in rows:
            row["meta"] = json.loads(row["meta"] or "{}")
            row["content"] = mask_pin(row["content"])  # rows kept before history was masked (0.1.6) are shown masked
        return list(reversed(rows))

    # --------------------------------------------------------------- routines
    def log_action(self, device: str, action: str, source: str = "user", ts: float | None = None) -> None:
        chainlog.append(self.db, "actions", {"ts": ts if ts is not None else self._time(), "device": device,
                                             "action": action, "source": source})

    def learn_routines(self, min_days: int = 3, window_minutes: int = 30, lookback_days: int = 21) -> list[dict[str, Any]]:
        """Find actions the user repeats at about the same time on different days.

        Only user-initiated actions count (not Basil's own). Each discovered routine is
        stored as a ``routine`` memory so Basil can mention or offer it later.
        """
        since = self._time() - lookback_days * 86400
        rows = self.db.query(
            "SELECT ts, device, action FROM actions WHERE ts>=? AND source IN ('user','hud','voice','chat')",
            (since,),
        )
        buckets: dict[tuple[str, str, int], dict[str, Any]] = defaultdict(lambda: {"days": set(), "minutes": []})
        for row in rows:
            moment = datetime.fromtimestamp(row["ts"])
            minute = moment.hour * 60 + moment.minute
            bucket = minute // window_minutes
            entry = buckets[(row["device"], row["action"], bucket)]
            entry["days"].add(moment.date())
            entry["minutes"].append(minute)
        routines = []
        for (device, action, bucket), entry in buckets.items():
            if len(entry["days"]) < min_days:
                continue
            avg = int(sum(entry["minutes"]) / len(entry["minutes"]))
            clock = f"{avg // 60:02d}:{avg % 60:02d}"
            text = f"Routine: around {clock}, {device} is usually set to {action} ({len(entry['days'])} days seen)."
            forgotten = getattr(self, "forgotten_check", None)  # LearningMemory's list: forgotten stays forgotten
            if forgotten is not None and forgotten(text):
                continue
            key = f"routine:{device}:{action}:{bucket}"
            if self.db.one("SELECT id FROM memories WHERE key=? AND status='rejected'", (key,)):
                continue  # he said no: another day of data doesn't make it a new question
            memory_id = self.remember(
                text, kind="routine", tags=["routine", device], importance=0.6,
                source="learned", key=key, provenance="inferred",
                evidence=f"{len(entry['days'])} days of {device} -> {action} near {clock}",
            )
            routines.append({"id": memory_id, "device": device, "action": action, "time": clock,
                             "days": len(entry["days"]), "status": self.get(memory_id)["status"]})
        return sorted(routines, key=lambda r: r["time"])
