"""A frozen event loop leaves every thread's stack behind."""
import asyncio
import logging
import time

from basil.server import _record_stalls


async def test_a_frozen_loop_is_recorded(tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
    out = tmp_path / "logs" / "stalls.log"
    watching = asyncio.create_task(_record_stalls(out, stall_s=0.2))
    await asyncio.sleep(0.3)
    assert out.read_text(encoding="utf-8") == ""  # a loop that keeps moving leaves nothing
    with caplog.at_level(logging.WARNING):
        time.sleep(0.6)  # the freeze itself
        await asyncio.sleep(0.1)
    watching.cancel()
    assert "most recent call first" in out.read_text(encoding="utf-8")
    assert "stood still" in caplog.text
