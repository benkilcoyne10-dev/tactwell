"""The export, insights and change-history pages read on a worker thread, so speech and requests don't wait."""
from __future__ import annotations

import threading
from typing import Any

from tests.support_server import ok


async def test_slow_pages_read_off_the_event_loop(api: Any, monkeypatch) -> None:
    loop_thread = threading.current_thread()
    ran: dict[str, bool] = {}

    def spy(obj: Any, name: str) -> None:
        real = getattr(obj, name)

        def wrapped(*args: Any, **kwargs: Any) -> Any:
            ran[name] = threading.current_thread() is not loop_thread
            return real(*args, **kwargs)

        monkeypatch.setattr(obj, name, wrapped)

    spy(api.basil.keep, "export")
    spy(api.basil.insights, "scan")
    spy(api.basil.evolution, "view")
    await ok(await api.get("/api/keep/notes/export"))
    await ok(await api.get("/api/insights?rescan=1"))
    await ok(await api.get("/api/roadmap/evolution"))
    assert ran == {"export": True, "scan": True, "view": True}
