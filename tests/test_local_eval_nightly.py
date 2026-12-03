"""The quality gate runs itself at 2 AM, once a night, only when the PC can take it."""
from __future__ import annotations

import asyncio
from datetime import datetime

from basil.brain.localeval import NIGHT_KEY, LocalEval


class Local:
    model = "basil"

    def __init__(self, up: bool = True) -> None:
        self.up = up

    async def ready(self) -> bool:
        return self.up

    async def complete(self, system: str, user: str, max_tokens: int = 400) -> str:
        return ""


def gate(db, tmp_path, *, hour=2, plugged=True, used=10.0, local=None):
    when = {"now": datetime(2026, 11, 30, hour, 5)}
    ev = LocalEval(db, tmp_path, lambda: local, now_fn=lambda: when["now"],
                   battery_fn=lambda: {"plugged": plugged}, memory_fn=lambda: {"total_gb": 32.0, "used_gb": used})
    return ev, when


async def test_it_starts_once_at_2_am(db, tmp_path):
    ev, when = gate(db, tmp_path, local=Local())
    assert await ev.nightly() == "started"
    await ev.task
    assert db.get_setting(NIGHT_KEY, "") == "2026-11-30" and ev.last()["model"] == "basil"
    assert await ev.nightly() == "already ran tonight"  # the same night, even after a restart
    when["now"] = datetime(2026, 12, 1, 2, 15)
    assert await ev.nightly() == "started"
    await ev.stop()


async def test_it_waits_when_the_pc_cannot_take_it_and_keeps_the_last_result(db, tmp_path):
    for kw, why in (({"hour": 14}, "not 2 AM"), ({"plugged": False}, "on battery"),
                    ({"used": 29.0}, "not enough free memory"), ({"local": Local(up=False)}, "isn't answering"),
                    ({"local": None}, "isn't answering")):
        ev, _ = gate(db, tmp_path, **{"local": Local(), **kw})
        assert why in await ev.nightly()
        assert ev.task is None and ev.last() is None and db.get_setting(NIGHT_KEY, "") == ""


async def test_stopping_ends_the_loop(db, tmp_path):
    ev, _ = gate(db, tmp_path, local=Local())
    ev.start_loop()
    await asyncio.sleep(0)
    await ev.stop()
    assert ev._loop.done()
