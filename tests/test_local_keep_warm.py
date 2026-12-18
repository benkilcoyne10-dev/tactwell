"""The local mind asks Ollama to keep the model loaded after a turn, through Ollama's native API (the OpenAI
endpoint ignores keep_alive), and a failure never breaks the turn. No network: a fake session."""
from __future__ import annotations

import asyncio

import pytest

from basil.brain import local_engine
from basil.brain.local_engine import KEEP_ALIVE, LocalEngine


class _Resp:
    def __init__(self, status: int) -> None:
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, calls: list, status: int = 200, boom: bool = False) -> None:
        self.calls, self.status, self.boom = calls, status, boom

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def post(self, url, json=None, timeout=None):
        if self.boom:
            raise OSError("connection refused")
        self.calls.append((url, json))
        return _Resp(self.status)


def _engine(calls: list, **kw) -> LocalEngine:
    return LocalEngine(None, None, "http://127.0.0.1:11434/v1", "basil", lambda: "",
                       session_factory=lambda: _Session(calls, **kw))


def test_keep_warm_uses_the_native_api_with_no_prompt():
    calls: list = []
    eng = _engine(calls)
    assert asyncio.run(eng.keep_warm()) is True
    assert calls == [("http://127.0.0.1:11434/api/generate",  # with the context a turn asks for, so it isn't reloaded
                      {"model": "basil", "keep_alive": KEEP_ALIVE, "options": {"num_ctx": 32768}})]
    assert "prompt" not in calls[0][1]  # loads and sets the timer only; never generates
    assert eng.status()["warm_at"] > 0 and eng.status()["keep_alive"] == "30m"


def test_keep_warm_failure_is_quiet():
    eng = _engine([], boom=True)
    assert asyncio.run(eng.keep_warm()) is False
    assert eng.error.startswith("keep-alive:")
    assert asyncio.run(_engine([], status=404).keep_warm()) is False


def test_unconfigured_engine_never_calls_out():
    calls: list = []
    eng = LocalEngine(None, None, "", "", lambda: "", session_factory=lambda: _Session(calls))
    assert asyncio.run(eng.keep_warm()) is False and calls == []


def test_native_url_strips_only_the_openai_suffix():
    assert _engine([]).native_url() == "http://127.0.0.1:11434"
    eng = LocalEngine(None, None, "http://box:11434", "basil", lambda: "")
    assert eng.native_url() == "http://box:11434"
    assert local_engine.KEEP_ALIVE.endswith("m")


class _Models:
    """GET /models answers with one listed model; leaving its context waits for the test."""
    status = 200

    def __init__(self, listed: str, leaving: asyncio.Event, release: asyncio.Event) -> None:
        self.listed, self.leaving, self.release = listed, leaving, release

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.leaving.set()
        await self.release.wait()
        return False

    async def json(self, content_type=None):
        return {"data": [{"id": self.listed}]}


class _ModelsSession:
    def __init__(self, resp: _Models) -> None:
        self.resp = resp

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get(self, url, timeout=None):
        return self.resp


@pytest.mark.parametrize("listed", ["A", "B"])
def test_a_check_overtaken_by_a_model_switch_is_not_kept(listed):
    async def run():
        leaving, release = asyncio.Event(), asyncio.Event()
        checks = []

        def factory():
            checks.append(1)
            return _ModelsSession(_Models(listed, leaving, release))

        eng = LocalEngine(None, None, "http://127.0.0.1:11434/v1", "A", lambda: "", session_factory=factory)
        first = asyncio.create_task(eng.ready())
        await leaving.wait()
        eng.use("B")
        release.set()
        assert await first is (listed == "B")       # the caller waiting across the switch gets B's answer too
        assert await eng.ready() is (listed == "B") # B is checked itself, not given A's answer
        assert len(checks) == 2

    asyncio.run(run())


@pytest.mark.parametrize("behind", [0, 1])  # the last inventory lists the model selected now, or the one before
def test_a_model_switched_during_both_checks_is_judged_on_the_last_inventory_and_not_kept(behind):
    async def run():
        release = asyncio.Event()
        release.set()
        checks = []

        class Switching(_Models):
            async def json(self, content_type=None):
                checks.append(1)
                eng.use(f"model-{len(checks)}")
                return {"data": [{"id": f"model-{len(checks) - behind}"}]}

        eng = LocalEngine(None, None, "http://127.0.0.1:11434/v1", "A", lambda: "",
                          session_factory=lambda: _ModelsSession(Switching("A", asyncio.Event(), release)))
        assert await eng.ready() is (behind == 0)
        assert len(checks) == 2 and eng._health == (float("-inf"), False)  # not cached: never checked

    asyncio.run(run())
