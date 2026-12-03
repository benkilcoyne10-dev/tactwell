"""Local graph store for the mind map.

Nodes form a tree: one root (the person), branches (House, School, ...) and items under
them, plus optional cross-links in ``mindmap_edges``. Every node records where it came
from (``source``: user, board, profile, calendar, gmail, tasks, memory, brain), an
optional ``source_ref`` so an updater can find it again, whether it is ``stated`` (the
user said or drew it) or ``inferred`` (Basil placed it), and when it was last verified.

Writes here change only Basil's own database, so they need no approval. Nothing in this
module talks to an outside service.
"""
from __future__ import annotations

import re
import time
from datetime import date
from typing import Any

from ..db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS mindmap_nodes(
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    parent_id INTEGER REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    level INTEGER NOT NULL DEFAULT 0,
    branch TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    source_ref TEXT,
    provenance TEXT NOT NULL DEFAULT 'stated',
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_verified TEXT NOT NULL DEFAULT '',
    user_fields TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS mindmap_ref ON mindmap_nodes(source_ref) WHERE source_ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS mindmap_parent ON mindmap_nodes(parent_id);
CREATE TABLE IF NOT EXISTS mindmap_edges(
    id INTEGER PRIMARY KEY,
    src INTEGER NOT NULL REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    dst INTEGER NOT NULL REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'related',
    created_at REAL NOT NULL,
    UNIQUE(src, dst, kind)
);
"""

PROVENANCES = ("stated", "inferred")
STATUSES = ("active", "done", "archived")
MAX_NOTES = 600
MAX_LABEL = 80
# Long digit runs are application, account or ID numbers: the map never keeps them.
_LONG_NUMBER = re.compile(r"\b\d{5,}\b")
_URL = re.compile(r"https?://\S+")


def clean_label(text: str, limit: int = 0) -> str:
    """Plain text for the map: no markdown, links or long numbers (an ID or account number stays off it)."""
    limit = limit or MAX_LABEL
    text = re.sub(r"\*\*|__|`", "", text or "")
    text = _URL.sub("", text)
    text = _LONG_NUMBER.sub("(number withheld)", text)
    text = re.sub(r"\s+", " ", text).strip(" -:,")
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text


class MindMapStore:
    def __init__(self, db: Database, bus: Any = None, time_fn: Any = time.time, today_fn: Any = date.today) -> None:
        self.db = db
        self.bus = bus
        self._time = time_fn
        self._today = today_fn
        self.db.conn.executescript(SCHEMA)
        if "user_fields" not in {c["name"] for c in self.db.query("PRAGMA table_info(mindmap_nodes)")}:
            self.db.execute("ALTER TABLE mindmap_nodes ADD COLUMN user_fields TEXT NOT NULL DEFAULT ''")

    async def _emit(self, change: str, node: dict[str, Any] | None = None, **extra: Any) -> None:
        if self.bus is not None:
            await self.bus.publish("mindmap.changed", {"change": change, "node": node, **extra})

    # ------------------------------------------------------------------ reads
    def get(self, node_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM mindmap_nodes WHERE id=?", (node_id,))

    def by_ref(self, source_ref: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM mindmap_nodes WHERE source_ref=?", (source_ref,))

    def root(self) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM mindmap_nodes WHERE parent_id IS NULL ORDER BY id LIMIT 1")

    def branches(self) -> list[dict[str, Any]]:
        root = self.root()
        if root is None:
            return []
        return self.children(root["id"])

    def branch(self, name: str) -> dict[str, Any] | None:
        wanted = name.strip().lower()
        for node in self.branches():
            if node["label"].lower() == wanted:
                return node
        return None

    def children(self, node_id: int, include_archived: bool = False) -> list[dict[str, Any]]:
        extra = "" if include_archived else " AND status != 'archived'"
        return self.db.query(f"SELECT * FROM mindmap_nodes WHERE parent_id=?{extra} ORDER BY position, id",
                             (node_id,))

    def nodes(self, include_archived: bool = False, branch: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM mindmap_nodes WHERE 1=1"
        params: list[Any] = []
        if not include_archived:
            sql += " AND status != 'archived'"
        if branch:
            sql += " AND lower(branch)=?"
            params.append(branch.lower())
        return self.db.query(sql + " ORDER BY level, position, id", params)

    def edges(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM mindmap_edges ORDER BY id")

    def search(self, text: str, limit: int = 20) -> list[dict[str, Any]]:
        like = f"%{text.strip().lower()}%"
        return self.db.query("SELECT * FROM mindmap_nodes WHERE status != 'archived' AND "
                             "(lower(label) LIKE ? OR lower(notes) LIKE ?) ORDER BY level, id LIMIT ?",
                             (like, like, limit))

    def is_empty(self) -> bool:
        return self.db.one("SELECT COUNT(*) AS n FROM mindmap_nodes")["n"] == 0  # type: ignore[index]

    def counts(self) -> dict[str, int]:
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM mindmap_nodes GROUP BY status")
        return {r["status"]: r["n"] for r in rows}

    def stale(self, days: int = 14) -> list[dict[str, Any]]:
        """Active items (not the root or branches) not verified in ``days`` days."""
        today = self._today()
        out = []
        for node in self.nodes():
            if node["level"] < 2:
                continue
            try:
                verified = date.fromisoformat(node["last_verified"])
            except ValueError:
                out.append(node)
                continue
            if (today - verified).days > days:
                out.append(node)
        return out

    def tree(self, include_archived: bool = False) -> dict[str, Any] | None:
        nodes = self.nodes(include_archived=include_archived)
        by_parent: dict[int | None, list[dict[str, Any]]] = {}
        for node in nodes:
            by_parent.setdefault(node["parent_id"], []).append(node)

        def build(node: dict[str, Any]) -> dict[str, Any]:
            return {**node, "children": [build(c) for c in by_parent.get(node["id"], [])]}

        root = self.root()
        return build(root) if root else None

    def graph(self) -> dict[str, Any]:
        """Nodes and edges for the HUD (tree links plus cross-links)."""
        nodes = self.nodes()
        ids = {n["id"] for n in nodes}
        links = [{"src": n["parent_id"], "dst": n["id"], "kind": "child"} for n in nodes
                 if n["parent_id"] in ids]
        links += [{"src": e["src"], "dst": e["dst"], "kind": e["kind"]} for e in self.edges()
                  if e["src"] in ids and e["dst"] in ids]
        return {"nodes": nodes, "edges": links, "counts": self.counts(),
                "stale": [n["id"] for n in self.stale()]}

    def outline(self, branch: str | None = None, max_items: int = 200) -> str:
        """Plain-text outline for the model and the CLI."""
        tree = self.tree()
        if tree is None:
            return "(the mind map is empty)"
        lines: list[str] = []

        def walk(node: dict[str, Any], depth: int) -> None:
            if len(lines) >= max_items:
                return
            if depth == 1 and branch and node["label"].lower() != branch.lower():
                return
            marks = []
            if node["status"] == "done":
                marks.append("done")
            if node["provenance"] == "inferred":
                marks.append("Basil's guess")
            if node["due"]:
                marks.append(f"due {node['due']}")
            suffix = f" ({', '.join(marks)})" if marks else ""
            lines.append(f"{'  ' * depth}- [{node['id']}] {node['label']}{suffix}")
            for child in node["children"]:
                walk(child, depth + 1)

        walk(tree, 0)
        return "\n".join(lines)

    # ------------------------------------------------------------------ writes (local only)
    async def add(self, label: str, parent_id: int | None = None, source: str = "user",
                  provenance: str = "stated", source_ref: str | None = None, notes: str = "", due: str = "",
                  status: str = "active", verified: str | None = None, emit: bool = True) -> dict[str, Any]:
        label = clean_label(label)
        if not label:
            raise ValueError("a node needs a label")
        if provenance not in PROVENANCES:
            raise ValueError(f"provenance must be one of {PROVENANCES}")
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        level, branch = 0, ""
        if parent_id is not None:
            parent = self.get(parent_id)
            if parent is None:
                raise KeyError(f"no node {parent_id}")
            level = parent["level"] + 1
            branch = parent["branch"] or (label if level == 1 else "")
            if level == 1:
                branch = label
        elif self.root() is not None:
            raise ValueError("the map already has a centre; give a parent")
        now = self._time()
        position = self.db.one("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM mindmap_nodes WHERE "
                               "parent_id IS ?", (parent_id,))["p"]  # type: ignore[index]
        cur = self.db.execute(
            "INSERT INTO mindmap_nodes(label, parent_id, level, branch, source, source_ref, provenance, status, "
            "notes, due, position, created_at, updated_at, last_verified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (label, parent_id, level, branch, source, source_ref, provenance, status, clean_label(notes, MAX_NOTES)
             if notes else "", due, position, now, now, verified or self._today().isoformat()))
        node = self.get(int(cur.lastrowid))
        if emit:
            await self._emit("added", node)
        return node  # type: ignore[return-value]

    async def update(self, node_id: int, emit: bool = True, **fields: Any) -> dict[str, Any]:
        node = self.get(node_id)
        if node is None:
            raise KeyError(f"no node {node_id}")
        allowed = {"label", "notes", "status", "due", "provenance", "last_verified", "source", "parent_id",
                   "user_fields"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"can't change {sorted(unknown)}")
        changes = {k: v for k, v in fields.items() if v is not None}
        if "label" in changes:
            changes["label"] = clean_label(changes["label"])
            if not changes["label"]:
                raise ValueError("a node needs a label")
        if "notes" in changes:
            changes["notes"] = clean_label(changes["notes"], MAX_NOTES) if changes["notes"] else ""
        if changes.get("status") and changes["status"] not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        if changes.get("provenance") and changes["provenance"] not in PROVENANCES:
            raise ValueError(f"provenance must be one of {PROVENANCES}")
        if "parent_id" in changes:
            parent = self.get(int(changes["parent_id"]))
            if parent is None:
                raise KeyError(f"no node {changes['parent_id']}")
            if parent["id"] == node_id or parent["id"] in self._descendants(node_id):
                raise ValueError("a node can't move under itself")
        if not changes:
            return node
        sets = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE mindmap_nodes SET {sets}, updated_at=? WHERE id=?",
                        (*changes.values(), self._time(), node_id))
        if "parent_id" in changes or ("label" in changes and node["level"] == 1):
            self._relevel(node_id)
        updated = self.get(node_id)
        if emit:
            await self._emit("updated", updated, fields=sorted(changes))
        return updated  # type: ignore[return-value]

    def _descendants(self, node_id: int) -> set[int]:
        out: set[int] = set()
        frontier = [node_id]
        while frontier:
            current = frontier.pop()
            for row in self.db.query("SELECT id FROM mindmap_nodes WHERE parent_id=?", (current,)):
                if row["id"] not in out:
                    out.add(row["id"])
                    frontier.append(row["id"])
        return out

    def _relevel(self, node_id: int) -> None:
        """Recompute level and branch for a node and everything under it."""
        node = self.get(node_id)
        assert node is not None
        parent = self.get(node["parent_id"]) if node["parent_id"] is not None else None
        level = parent["level"] + 1 if parent else 0
        branch = node["label"] if level == 1 else (parent["branch"] if parent else "")
        self.db.execute("UPDATE mindmap_nodes SET level=?, branch=? WHERE id=?", (level, branch, node_id))
        for child in self.db.query("SELECT id FROM mindmap_nodes WHERE parent_id=?", (node_id,)):
            self._relevel(child["id"])

    async def edit_by_owner(self, node_id: int, **fields: Any) -> dict[str, Any]:
        """A save from the HUD. The notes, due date or Done he actually changed stay his through later refreshes."""
        node = self.get(node_id)
        if node is None:
            raise KeyError(f"no node {node_id}")
        held = set(filter(None, node["user_fields"].split(",")))
        for key in ("notes", "due", "status"):
            value = fields.get(key)
            if key == "notes" and value:
                value = clean_label(value, MAX_NOTES)
            if value is not None and value != node[key]:
                held.add(key)
        return await self.update(node_id, user_fields=",".join(sorted(held)), **fields)

    async def verify(self, node_id: int, emit: bool = False) -> dict[str, Any]:
        return await self.update(node_id, last_verified=self._today().isoformat(), emit=emit)

    async def archive(self, node_id: int, revivable: bool = False) -> dict[str, Any]:
        """Archive a node and its children. A deliberate archive (from the user, the HUD, or Basil tidying its
        own map) is final: the node is handed to the user so an updater's upsert can't revive it. Only
        updaters pass ``revivable=True`` (e.g. a calendar event that left the window and may come back)."""
        current = self.get(node_id)
        if current is not None and not revivable and current["source"] != "user":
            await self.update(node_id, source="user", emit=False)
        elif current is not None and current["status"] != "archived":
            held = current["user_fields"].split(",")
            if "status" in held:  # remember the status the user set, to give it back if the card returns
                kept = [f for f in held if f and not f.startswith("was:")] + [f"was:{current['status']}"]
                await self.update(node_id, user_fields=",".join(sorted(kept)), emit=False)
        node = await self.update(node_id, status="archived", emit=False)
        for child in self._descendants(node_id):
            self.db.execute("UPDATE mindmap_nodes SET status='archived', updated_at=? WHERE id=?",
                            (self._time(), child))
        await self._emit("archived", node)
        return node

    async def delete(self, node_id: int) -> bool:
        node = self.get(node_id)
        if node is None:
            return False
        self.db.execute("DELETE FROM mindmap_nodes WHERE id=?", (node_id,))
        await self._emit("deleted", node)
        return True

    async def link(self, src: int, dst: int, kind: str = "related") -> dict[str, Any]:
        if self.get(src) is None or self.get(dst) is None:
            raise KeyError("both nodes must exist")
        if src == dst:
            raise ValueError("a node can't link to itself")
        self.db.execute("INSERT OR IGNORE INTO mindmap_edges(src, dst, kind, created_at) VALUES(?,?,?,?)",
                        (src, dst, kind, self._time()))
        edge = self.db.one("SELECT * FROM mindmap_edges WHERE src=? AND dst=? AND kind=?", (src, dst, kind))
        await self._emit("linked", None, edge=edge)
        return edge  # type: ignore[return-value]

    async def upsert(self, source_ref: str, label: str, parent_id: int, source: str,
                     provenance: str = "inferred", notes: str = "", due: str = "",
                     status: str = "active") -> tuple[dict[str, Any], str]:
        """Add or refresh the node an outside source owns. Returns (node, "added"|"updated"|"same").

        A node the user edited by hand (source changed to user) keeps their wording.
        """
        existing = self.by_ref(source_ref)
        if existing is None:
            node = await self.add(label, parent_id, source=source, provenance=provenance, source_ref=source_ref,
                                  notes=notes, due=due, status=status)
            return node, "added"
        today = self._today().isoformat()
        seen_today = existing["last_verified"] == today  # then an unchanged card needs no write at all
        if existing["source"] == "user":
            if seen_today:
                return existing, "same"
            refreshed = await self.update(existing["id"], last_verified=today, emit=False)
            return refreshed, "same"
        wanted = {"label": clean_label(label), "due": due, "status": status,
                  "notes": clean_label(notes, MAX_NOTES) if notes else ""}
        held = set(existing["user_fields"].split(","))
        if not wanted["notes"]:
            held.add("notes")  # a source with nothing to say never blanks a note
        if existing["status"] == "archived":
            home = self.get(existing["parent_id"]) if existing["parent_id"] is not None else None
            was = next((f[4:] for f in held if f.startswith("was:")), "")
            if home and home["status"] == "archived":
                held.add("status")  # under a card that was put away
            elif was and was != "done":
                held.discard("status")
                wanted["status"] = was
            # otherwise a status the user set holds (done stays put away), and any other card can come back
        changed = {k: v for k, v in wanted.items() if k not in held and existing[k] != v}
        if not changed:
            if seen_today:
                return existing, "same"
            return await self.update(existing["id"], last_verified=today, emit=False), "same"
        node = await self.update(existing["id"], last_verified=today, **changed)
        return node, "updated"
