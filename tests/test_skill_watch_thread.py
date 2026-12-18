"""The once-a-second skill watcher lists the folder off the event loop. Temp files only."""
from __future__ import annotations

import asyncio
import threading

from basil.skills.manager import SkillManager
from basil.skills.registry import ToolRegistry


async def test_the_watcher_lists_files_in_a_thread_and_still_reloads(tmp_path, bus) -> None:  # type: ignore[no-untyped-def]
    manager = SkillManager(tmp_path, ToolRegistry(), bus)
    manager.scan()
    real, threads = manager._file_snapshot, []

    def spy() -> dict[str, float]:
        threads.append(threading.current_thread())
        return real()

    manager._file_snapshot = spy  # type: ignore[method-assign]
    (tmp_path / "late.py").write_text("x = 1\n", encoding="utf-8")
    manager.start_watching(interval=0.01)
    try:
        for _ in range(300):
            if "late" in manager.skills:
                break
            await asyncio.sleep(0.01)
    finally:
        await manager.stop()
    assert "late" in manager.skills
    assert threads[0] is not threading.main_thread()
