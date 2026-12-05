"""Seed the mind map.

1. From an export of the user's claude.ai whiteboard ("the user's mind map"): shapes joined by
   arrows. The export is either one JSON file ``{"meta": ..., "elements": {id: element}}``
   (``data/mindmap_seed.json``, written once from the board) or a folder in the
   ``board/meta.json`` + ``elements/<id>.json`` layout.
2. Otherwise from ``mind_map.branches`` in ``data/seed_profile.yaml`` (or eight default
   branches), so the map always has its skeleton.

Re-importing is safe: board nodes keep their ``board:<element id>`` reference, so a fresh
export updates labels in place, and anything the user edited by hand in Basil keeps his words.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

from .store import MindMapStore, clean_label

log = logging.getLogger(__name__)

DEFAULT_BRANCHES = ["Home", "Work", "Learning", "Health", "Family", "Projects", "Travel", "Money"]
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                      "nov", "dec"], start=1)}


def _as_of(texts: list[str], year: int) -> str | None:
    for text in texts:
        match = re.search(r"\bas of ([A-Za-z]{3})[a-z]*\.? (\d{1,2})\b", text)
        if match and match.group(1).lower() in MONTHS:
            try:
                return date(year, MONTHS[match.group(1).lower()], int(match.group(2))).isoformat()
            except ValueError:
                return None
    return None


def parse_whiteboard(elements: dict[str, dict[str, Any]], meta: dict[str, Any] | None = None,
                     year: int | None = None) -> dict[str, Any]:
    """Turn whiteboard elements into a tree. Shapes are nodes; arrows join parent to child.

    The centre is the shape with no parent that has the most shapes under it. Shapes no
    arrow reaches are returned in ``loose``.
    """
    shapes = {eid: el for eid, el in elements.items() if el.get("type") in ("shape", "note") and el.get("text")}
    children: dict[str, list[str]] = {}
    parents: dict[str, str] = {}
    for el in elements.values():
        if el.get("type") != "arrow":
            continue
        src, dst = el.get("from"), el.get("to")
        if src in shapes and dst in shapes and dst not in parents and src != dst:
            children.setdefault(src, []).append(dst)
            parents[dst] = src

    def size(eid: str, seen: set[str]) -> int:
        if eid in seen:
            return 0
        seen.add(eid)
        return 1 + sum(size(c, seen) for c in children.get(eid, []))

    tops = [eid for eid in shapes if eid not in parents]
    if not tops:
        raise ValueError("the board has no centre shape")
    root = max(tops, key=lambda eid: (size(eid, set()), -len(eid)))

    def order_key(eid: str) -> tuple[float, float]:
        el = shapes[eid]
        return (float(el.get("y", 0)), float(el.get("x", 0)))

    reached: set[str] = set()

    def build(eid: str) -> dict[str, Any]:
        reached.add(eid)
        kids = [c for c in sorted(children.get(eid, []), key=order_key) if c not in reached]
        return {"ref": f"board:{eid}", "label": clean_label(shapes[eid]["text"]),
                "children": [build(c) for c in kids]}

    tree = build(root)
    texts = [str(el.get("text", "")) for el in elements.values() if el.get("type") == "text"]
    year = year or date.today().year
    return {
        "title": (meta or {}).get("title") or next((t for t in texts if t), "Mind map"),
        "as_of": _as_of(texts, year),
        "tree": tree,
        "loose": [clean_label(shapes[e]["text"]) for e in shapes if e not in reached],
        "count": len(reached),
    }


def load_export(path: str | Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Read a board export: one JSON file, or a folder with board/meta.json and elements/*.json."""
    path = Path(path)
    if path.is_dir():
        meta_file = path / "board" / "meta.json"
        meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
        elements = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((path / "elements").glob("*.json"))}
        if not elements:
            raise ValueError(f"no elements in {path}")
        return elements, meta
    data = json.loads(path.read_text(encoding="utf-8"))
    elements = data.get("elements")
    if isinstance(elements, list):
        elements = {str(e.pop("id")): e for e in elements if isinstance(e, dict) and "id" in e}
    if not isinstance(elements, dict) or not elements:
        raise ValueError(f"{path} has no 'elements'")
    return elements, data.get("meta", {})


async def import_whiteboard(store: MindMapStore, elements: dict[str, dict[str, Any]],
                            meta: dict[str, Any] | None = None, year: int | None = None) -> dict[str, Any]:
    parsed = parse_whiteboard(elements, meta, year)
    verified = parsed["as_of"]
    stats = {"added": 0, "updated": 0, "same": 0}

    async def place(spec: dict[str, Any], parent_id: int | None) -> None:
        existing = store.by_ref(spec["ref"])
        if parent_id is None and existing is None and store.root() is not None:
            node = store.root()
            assert node is not None
            if node["source"] != "user":
                node = await store.update(node["id"], label=spec["label"], emit=False)
            stats["same"] += 1
        elif existing is None and parent_id is not None and store.branch(spec["label"]) is not None \
                and store.get(parent_id)["level"] == 0:  # type: ignore[index]
            node = store.branch(spec["label"])  # adopt a branch the profile seeded
            assert node is not None
            self_ref = node["source_ref"]
            if self_ref is None or self_ref.startswith("profile:"):
                store.db.execute("UPDATE mindmap_nodes SET source_ref=?, source='board' WHERE id=?",
                                 (spec["ref"], node["id"]))
            stats["same"] += 1
        elif existing is None:
            node = await store.add(spec["label"], parent_id, source="board", provenance="stated",
                                   source_ref=spec["ref"], verified=verified, emit=False)
            stats["added"] += 1
        else:
            node = existing
            if existing["source"] != "user" and existing["label"] != spec["label"]:
                node = await store.update(existing["id"], label=spec["label"], emit=False)
                stats["updated"] += 1
            else:
                stats["same"] += 1
        for child in spec["children"]:
            await place(child, node["id"])

    await place(parsed["tree"], None)
    await store._emit("imported", None, source="board", **stats)
    return {"source": "board", "title": parsed["title"], "as_of": verified, "nodes": parsed["count"],
            "loose": parsed["loose"], **stats}


async def seed_from_profile(store: MindMapStore, profile: dict[str, Any] | None) -> dict[str, Any]:
    profile = profile or {}
    section = profile.get("mind_map") or {}
    branches = [clean_label(str(b)) for b in (section.get("branches") or DEFAULT_BRANCHES) if str(b).strip()]
    name = clean_label(str(section.get("centre") or section.get("center") or profile.get("name") or "Me"))
    root = store.root() or await store.add(name, None, source="profile", provenance="stated",
                                           source_ref="profile:root", emit=False)
    added = 0
    for label in branches:
        if store.branch(label) is None:
            await store.add(label, root["id"], source="profile", provenance="stated",
                            source_ref=f"profile:{label.lower()}", emit=False)
            added += 1
    await store._emit("imported", None, source="profile", added=added)
    return {"source": "profile", "branches": branches, "added": added}


async def import_seed(store: MindMapStore, seed_path: str | Path | None, profile: dict[str, Any] | None,
                      year: int | None = None) -> dict[str, Any]:
    """Seed an empty map: the board export when there is one, else the profile's branches."""
    if seed_path and Path(seed_path).exists():
        try:
            elements, meta = load_export(seed_path)
            return await import_whiteboard(store, elements, meta, year)
        except (ValueError, json.JSONDecodeError) as exc:
            log.warning("mind map export %s unusable (%s); seeding from the profile", seed_path, exc)
            result = await seed_from_profile(store, profile)
            return {**result, "note": f"board export unusable: {exc}"}
    result = await seed_from_profile(store, profile)
    return {**result, "note": "no board export found, so only the branches were seeded"}
