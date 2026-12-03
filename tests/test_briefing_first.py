"""A slow episode render or mind map refresh doesn't hold the spoken briefing back."""
from __future__ import annotations

import asyncio

from basil.events import EventBus
from basil.mindmap.updater import MindMapUpdater


async def test_publishing_returns_before_a_slow_mind_map_refresh() -> None:
    bus, gate, done = EventBus(), asyncio.Event(), []

    class Slow(MindMapUpdater):
        def __init__(self) -> None:
            self.bus, self._unsubs = bus, []

        async def _on_briefing(self, event) -> None:  # type: ignore[no-untyped-def]
            await gate.wait()
            done.append(1)

    Slow().attach()
    await asyncio.wait_for(bus.publish("briefing.ready", {"text": "Morning."}), 1)
    assert not done
    gate.set()
    await bus.drain()
    assert done
