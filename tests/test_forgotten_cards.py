"""A card forgotten on the user's word stays gone after the next refresh of its source."""
from __future__ import annotations

from types import SimpleNamespace

from basil.mindmap.store import MindMapStore
from basil.mindmap.updater import MindMapUpdater


async def test_forget_then_the_same_source_item_again(db, bus) -> None:  # type: ignore[no-untyped-def]
    store = MindMapStore(db, bus)
    root = await store.add("the user")
    branch = await store.add("House", root["id"])
    node, _ = await store.upsert("gmail:m1", "Quote from the roofer", branch["id"], source="gmail")
    updater = MindMapUpdater.__new__(MindMapUpdater)
    updater.store = store
    await updater._on_forgotten(SimpleNamespace(data={"forgot": "roofer"}))
    await store.upsert("gmail:m1", "Quote from the roofer", branch["id"], source="gmail")
    assert store.get(node["id"])["status"] == "archived"
