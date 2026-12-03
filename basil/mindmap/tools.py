"""Model tools for the mind map. They change only Basil's own map, so none needs approval.

What the user adds or edits is ``stated`` and pinned to their wording; anything added on
Basil's own initiative (autonomous, scheduler or skill sources) is ``inferred``.
"""
from __future__ import annotations

from typing import Any

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from .store import STATUSES, MindMapStore

USER_SOURCES = {"chat", "voice", "hud", "cli", "user"}


def register_mindmap_tools(registry: ToolRegistry, store: MindMapStore, updater: Any = None) -> None:
    def _parent(a: dict[str, Any]) -> dict[str, Any]:
        if a.get("parent_id") is not None:
            parent = store.get(int(a["parent_id"]))
            if parent is None:
                raise KeyError(f"no node {a['parent_id']}")
            return parent
        if a.get("branch"):
            branch = store.branch(a["branch"])
            if branch is None:
                root = store.root()
                if root is None:
                    raise ValueError("the mind map is empty")
                raise KeyError(f"no branch '{a['branch']}'. Branches: "
                               + ", ".join(b["label"] for b in store.branches()))
            return branch
        root = store.root()
        if root is None:
            raise ValueError("the mind map is empty")
        return root

    async def view(a: dict[str, Any], c: ToolContext) -> Any:
        if a.get("search"):
            return {"matches": store.search(a["search"])}
        stale = store.stale()
        return {"outline": store.outline(a.get("branch")), "counts": store.counts(),
                "stale": [f"[{n['id']}] {n['label']}" for n in stale[:15]],
                "last_refresh": updater.last_run.get("at") if updater and updater.last_run else None}

    async def add(a: dict[str, Any], c: ToolContext) -> Any:
        parent = _parent(a)
        by_user = c.source in USER_SOURCES
        return await store.add(a["label"], parent["id"], source="user" if by_user else "brain",
                               provenance="stated" if by_user else "inferred", notes=a.get("notes", ""),
                               due=a.get("due", ""))

    async def update(a: dict[str, Any], c: ToolContext) -> Any:
        fields = {k: a.get(k) for k in ("label", "notes", "status", "due")}
        if a.get("move_to_branch"):
            fields["parent_id"] = _parent({"branch": a["move_to_branch"]})["id"]
        if c.source in USER_SOURCES and (a.get("label") or a.get("move_to_branch")):
            fields["source"] = "user"  # their wording and placement now stick
            fields["provenance"] = "stated"
        node_id = int(a["id"])
        put_away = fields["status"] == "archived"
        if put_away:
            fields["status"] = None
        # what the user says by voice or chat holds through refreshes, like a save on the screen
        save = store.edit_by_owner if c.source in USER_SOURCES else store.update
        await save(node_id, **fields)
        if put_away:
            await store.archive(node_id)
        return await store.verify(node_id)

    async def archive(a: dict[str, Any], c: ToolContext) -> Any:
        return await store.archive(int(a["id"]))

    async def link(a: dict[str, Any], c: ToolContext) -> Any:
        return await store.link(int(a["src"]), int(a["dst"]), a.get("kind", "related"))

    async def refresh(a: dict[str, Any], c: ToolContext) -> Any:
        if updater is None:
            raise RuntimeError("the mind map updater isn't running")
        return await updater.refresh(f"asked ({c.source})")

    registry.register(Tool(
        "mindmap_view", "Show the user's mind map (their life's threads: branches and items) as an outline, "
        "optionally one branch, or search it. Items marked Basil's guess were placed by Basil.",
        obj_schema({"branch": {"type": "string"}, "search": {"type": "string"}}), view, category="mindmap"))
    registry.register(Tool(
        "mindmap_add", "Add an item to the mind map under a branch (by name) or a parent node id.",
        obj_schema({"label": {"type": "string", "minLength": 2, "maxLength": 80},
                    "branch": {"type": "string"}, "parent_id": {"type": "integer"},
                    "notes": {"type": "string", "maxLength": 300},
                    "due": {"type": "string", "description": "YYYY-MM-DD"}}, ["label"]), add, category="mindmap"))
    registry.register(Tool(
        "mindmap_update", "Rename, annotate, mark done, set a due date or move a mind map item to another branch.",
        obj_schema({"id": {"type": "integer"}, "label": {"type": "string", "maxLength": 80},
                    "notes": {"type": "string", "maxLength": 300}, "status": {"type": "string",
                                                                              "enum": list(STATUSES)},
                    "due": {"type": "string"}, "move_to_branch": {"type": "string"}}, ["id"]), update,
        category="mindmap"))
    registry.register(Tool(
        "mindmap_archive", "Archive a mind map item and everything under it (it leaves the map but is kept).",
        obj_schema({"id": {"type": "integer"}}, ["id"]), archive, category="mindmap"))
    registry.register(Tool(
        "mindmap_link", "Cross-link two mind map items that bear on each other (e.g. a job and the class it fits around).",
        obj_schema({"src": {"type": "integer"}, "dst": {"type": "integer"}, "kind": {"type": "string"}},
                   ["src", "dst"]), link, category="mindmap"))
    registry.register(Tool(
        "mindmap_refresh", "Update the mind map now from the calendar, email, tasks and memory.",
        obj_schema(), refresh, category="mindmap"))
