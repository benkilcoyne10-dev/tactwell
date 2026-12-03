"""What rides in Basil's context."""
from __future__ import annotations

import threading

from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.memory_tools import register_memory_tools


def test_piled_up_summaries_never_crowd_out_a_stated_fact(db, bus) -> None:  # type: ignore[no-untyped-def]
    store = MemoryStore(db)
    for i in range(10):
        store.remember(f"porch light zz{i}", kind="episode_summary", dedupe_threshold=2.0)
    store.remember("zz-test the porch light is a smart bulb", dedupe_threshold=2.0)
    assert "smart bulb" in LearningMemory(store, bus).context_block("porch light", k=3)


async def test_conversation_search_runs_off_the_loop() -> None:
    seen: list[bool] = []

    class _Search:
        def search(self, query: str, k: int = 5, days: int | None = None) -> list:
            seen.append(threading.current_thread() is threading.main_thread())
            return []

    registry = ToolRegistry()
    register_memory_tools(registry, None, _Search())  # type: ignore[arg-type]
    await registry.execute("search_conversations", {"query": "zz-test"}, ToolContext(session="zz-test", source="chat"))
    assert seen == [False]
