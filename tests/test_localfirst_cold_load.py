"""A model's first load on a small machine with no graphics card can outlast the test (an EC2 clean install, 2 vCPUs:
"The operation has timed out"). That is said as still loading, never as a failed setup, and it finishes later."""
from __future__ import annotations

import asyncio
from typing import Any

from basil import localfirst
from tests.test_localfirst import FAST, HERE, Answering, _app


def _fast_bench(local: Any, monkeypatch: Any) -> None:
    async def bench(name: str) -> dict[str, Any]:
        return {"write_tps": 9.0, "sample": "hi", "load_s": 1.0}
    monkeypatch.setattr(local, "bench", bench)


async def test_a_smoke_test_that_times_out_twice_is_still_loading_not_a_failure(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            _fast_bench(basil.local_mind, monkeypatch)
            tries: list[str] = []

            async def smoke(name: str) -> dict[str, Any]:
                tries.append(name)
                return {"ok": False, "why": "It didn't answer the tool test (TimeoutError: )", "timeout": True}
            monkeypatch.setattr(basil.local_mind, "smoke", smoke)
            out = await localfirst.setup(basil, {})
            assert len(tries) == 2 and len(set(tries)) == 1  # one retry, and no other model loaded meanwhile
            assert out["loading"] and not out["ok"] and out["say"] == localfirst.STILL_LOADING[0]
            assert "first answer can take a few minutes" in out["say"] and "failed" not in out["say"] + out["how"]
            assert out["loading_model"] == tries[0] and localfirst.resume_due(basil)
            assert localfirst.last_result(basil)["say"] == localfirst.STILL_LOADING[0]
        finally:
            await basil.stop()


async def test_a_load_that_outlasts_the_bench_is_still_loading(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            async def bench(name: str) -> dict[str, Any]:
                raise asyncio.TimeoutError
            monkeypatch.setattr(basil.local_mind, "bench", bench)
            out = await localfirst.setup(basil, {})
            assert out["loading"] and out["say"] == localfirst.STILL_LOADING[0] and len(out["tried"]) == 0
        finally:
            await basil.stop()


async def test_the_click_answers_while_the_model_loads_and_the_setup_finishes_after(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            _fast_bench(basil.local_mind, monkeypatch)
            loaded = asyncio.Event()

            async def smoke(name: str) -> dict[str, Any]:
                await loaded.wait()  # the cold load
                return {"ok": True, "why": ""}
            monkeypatch.setattr(basil.local_mind, "smoke", smoke)
            out = await localfirst.setup(basil, {}, wait_s=0.05)  # the caller's wait runs out first
            assert out["loading"] and not out["ok"] and localfirst.resume_due(basil)
            again = await localfirst.setup(basil, {}, wait_s=0.05)  # a second click joins the same run
            assert again["loading"]
            loaded.set()
            done = await asyncio.wait_for(basil._local_setup, 5)
            assert done["ok"] and "passed the tool test" in done["say"]
            saved = localfirst.last_result(basil)
            assert saved["ok"] and not saved.get("loading") and not localfirst.resume_due(basil)
        finally:
            await basil.stop()
