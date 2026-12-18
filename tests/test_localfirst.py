"""Local-first by default: the first run finds (or starts) Ollama, picks a model that really answers, turns
BASIL_LOCAL_JOBS on once it does, and gives one plain list of what still goes online. No Claude key needed.
A fake Ollama on this machine; nothing is downloaded and nothing is started for real."""
from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import localfirst
from tests.conftest import FakeAnthropic
from tests.test_local_default_path import HERE, QWEN_CAPS, Ollama
from tests.test_local_engine import ndjson, tool_call, words

FAST = {"tactwell-fast:latest": {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS}}


class Answering(Ollama):
    """The fake Ollama, where /api/generate answers like the real one: ``silent`` models write nothing and
    ``broken`` ones fail to load. Asked to use a tool (the first run's tool test), a model calls it the way the
    test wants; a ``wordy`` one answers in words instead."""

    def __init__(self, installed: dict[str, dict[str, Any]], silent: tuple[str, ...] = (),
                 broken: tuple[str, ...] = (), wordy: tuple[str, ...] = ()) -> None:
        super().__init__([], "none", installed)
        self.silent, self.broken, self.wordy = silent, broken, wordy

    async def native_chat(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.requests.append(body)
        tools = [t["function"]["name"] for t in body.get("tools") or []]
        reply = tool_call(tools[0], {"minutes": 5}) if tools and body["model"] not in self.wordy else words("Sure.")
        return web.Response(body=ndjson(reply, body.get("stream", True)), content_type="application/x-ndjson")

    async def models(self, request: web.Request) -> web.Response:  # like Ollama: every installed model
        return web.json_response({"data": [{"id": name} for name in self.installed]})

    async def gen(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.generate.append(body)
        if body["model"] in self.broken:
            return web.json_response({"error": "model failed to load"}, status=500)
        if body["model"] in self.silent:
            return web.json_response({"response": "", "eval_count": 0, "eval_duration": 0})
        return web.json_response({"response": "I'm the model on this PC.", "load_duration": 2e9, "eval_count": 12,
                                  "eval_duration": 1e9, "prompt_eval_count": 20, "prompt_eval_duration": 5e8})


@pytest.fixture(autouse=True)
def _no_jobs_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(localfirst.ENV, raising=False)


async def _app(settings, clock, url, client=None):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    s = dataclasses.replace(settings, local_llm_url=url, local_llm_model="basil")
    basil = BasilApp(s, client, clock=clock, background=False, mcp_config={})
    await basil.start()
    return basil


async def test_no_key_first_run_picks_a_model_that_answers_and_turns_the_jobs_on(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}) as fake:
        basil = await _app(settings, clock, fake.url)  # no Claude key, and "basil" isn't installed
        try:
            assert not basil.brain.available and not await basil.local_mind.ready()
            assert (basil.brain.mode(), basil.brain.background_mode()) == ("claude", "claude")
            assert (await basil.state())["brain_local"] is False
            env: dict[str, str] = {}
            out = await localfirst.setup(basil, env)
            assert out["ok"] and out["ollama"] == "answering" and out["model"] == "tactwell-fast:latest"
            assert out["tried"] == [{"model": "tactwell-fast:latest", "ok": True, "why": "", "load_s": 2.0,
                                     "write_tps": 12.0}]
            assert env == {"BASIL_LOCAL_JOBS": "on"} and out["jobs"] is True
            assert (basil.brain.mode(), basil.brain.background_mode()) == ("local", "local")
            assert (await basil.state())["brain_local"] is True  # the HUD's light: no key is not a fault now
            assert basil.local_mind.model == "tactwell-fast:latest" and await basil.local_mind.ready()
            assert basil.db.get_setting("brain.local_model", "") == "tactwell-fast:latest"
            assert "tactwell-fast answers on this PC" in out["say"] and "now run on this PC" in out["say"]
            assert [g["model"] for g in fake.generate] == ["tactwell-fast:latest"] and fake.pulled == []
            saved = localfirst.last_result(basil, env)
            assert saved["ok"] and saved["model"] == out["model"] and saved["online"] == out["online"]
        finally:
            await basil.stop()


async def test_a_model_that_writes_nothing_or_fails_is_passed_over(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}, silent=("tactwell-fast:latest",)) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and out["model"] == "qwen3:4b-instruct-2507-q4_K_M"
            assert [(t["model"], t["ok"]) for t in out["tried"]] == [("tactwell-fast:latest", False),
                                                                     ("qwen3:4b-instruct-2507-q4_K_M", True)]
            assert out["tried"][0]["why"] == "it wrote nothing"
        finally:
            await basil.stop()


async def test_when_no_model_answers_nothing_changes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering(FAST, broken=("tactwell-fast:latest",)) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            env: dict[str, str] = {}
            out = await localfirst.setup(basil, env)
            assert not out["ok"] and not out["jobs"] and env == {} and out["how"]
            assert "failed to load" in out["tried"][0]["why"]
            assert basil.brain.background_mode() == "claude" and basil.local_mind.model == "basil"  # nothing changed
        finally:
            await basil.stop()


async def test_refused_and_chat_only_models_are_never_tried(settings, clock) -> None:  # type: ignore[no-untyped-def]
    only = {k: HERE[k] for k in ("llama3.2:latest", "huihui_ai/qwen3.5-abliterated:4b")}
    async with Answering(only) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            out = await localfirst.setup(basil, {})
            assert not out["ok"] and fake.generate == [] and fake.pulled == []  # no test run, and no download
            assert out["recommend"]["model"] in out["how"] and "Download" in out["how"]
        finally:
            await basil.stop()


async def test_with_a_claude_key_conversations_stay_and_only_the_jobs_move(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering(FAST) as fake:
        basil = await _app(settings, clock, fake.url, FakeAnthropic())
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and out["chat"] == "claude"
            assert (basil.brain.mode(), basil.brain.background_mode()) == ("claude", "local")
        finally:
            await basil.stop()


async def test_the_owners_off_switch_keeps_the_jobs_where_they_are(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering(FAST) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            env = {"BASIL_LOCAL_JOBS": "off"}
            out = await localfirst.setup(basil, env)
            assert out["ok"] and out["jobs"] is False and env == {"BASIL_LOCAL_JOBS": "off"}
            assert basil.brain.background_mode() == "claude" and "left as they are" in out["say"]
        finally:
            await basil.stop()


async def test_ollama_not_running_is_started_and_missing_is_said_plainly(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = await _app(settings, clock, "http://127.0.0.1:9/v1")  # nothing listens there
    started: list[str] = []

    async def starts(exe: str, local: Any) -> bool:
        started.append(exe)
        return False

    try:
        missing = await localfirst.setup(basil, {}, find_exe=lambda: "", start=starts)
        assert (missing["ok"], missing["ollama"]) == (False, "missing") and started == []
        assert localfirst.OLLAMA_DOWNLOAD in missing["how"] and "Check again" in missing["how"]
        stuck = await localfirst.setup(basil, {}, find_exe=lambda: "C:/x/ollama.exe", start=starts)
        assert (stuck["ok"], stuck["ollama"]) == (False, "installed") and started == ["C:/x/ollama.exe"]
    finally:
        await basil.stop()
    async with Answering(FAST) as fake:
        basil = await _app(settings, clock, fake.url)
        up = {"yet": False}
        real = basil.local_mind.models

        async def models() -> Any:  # down until "ollama serve" has been started
            if not up["yet"]:
                raise ConnectionError("refused")
            return await real()

        basil.local_mind.models = models

        async def comes_up(exe: str, local: Any) -> bool:
            up["yet"] = True
            return True

        try:
            out = await localfirst.setup(basil, {}, find_exe=lambda: "C:/x/ollama.exe", start=comes_up)
            assert out["ok"] and out["ollama"] == "started" and out["model"] == "tactwell-fast:latest"
        finally:
            await basil.stop()


async def test_start_ollama_runs_serve_with_no_window_and_waits_for_an_answer() -> None:
    ran: list[Any] = []

    class Local:
        tries = 0

        async def models(self) -> list[Any]:
            self.tries += 1
            if self.tries < 3:
                raise ConnectionError("not yet")
            return []

    async def no_sleep(s: float) -> None:
        return None

    local = Local()
    assert await localfirst.start_ollama("ollama.exe", local, popen=lambda *a, **k: ran.append((a, k)), sleep=no_sleep)
    assert ran[0][0] == (["ollama.exe", "serve"],) and local.tries == 3

    def refuses(*a: Any, **k: Any) -> None:
        raise OSError("not found")

    assert await localfirst.start_ollama("nope.exe", Local(), popen=refuses, sleep=no_sleep) is False
    assert await localfirst.start_ollama("ollama.exe", Local(), wait_s=0, popen=lambda *a, **k: None) is False


def test_ollama_is_found_on_the_path_or_where_the_windows_installer_puts_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert localfirst.ollama_exe({}, which=lambda n: "C:/bin/ollama.exe") == "C:/bin/ollama.exe"
    assert localfirst.ollama_exe({"LOCALAPPDATA": str(tmp_path)}, which=lambda n: None) == ""
    exe = tmp_path / "Programs" / "Ollama" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    assert localfirst.ollama_exe({"LOCALAPPDATA": str(tmp_path)}, which=lambda n: None) == str(exe)
    assert localfirst.on_this_pc("http://127.0.0.1:11434/v1") and localfirst.on_this_pc("http://localhost:11434")
    assert not localfirst.on_this_pc("http://192.168.1.20:11434/v1")  # another machine's Ollama is never started


async def test_the_jobs_switch_is_the_default_until_the_owner_chooses(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    assert localfirst.jobs_default({}) == "claude" and localfirst.jobs_default({"BASIL_LOCAL_JOBS": "on"}) == "local"
    assert localfirst.jobs_default({"BASIL_LOCAL_JOBS": "off"}) == "claude"
    assert localfirst.jobs_refused({"BASIL_LOCAL_JOBS": "off"}) and not localfirst.jobs_refused({})
    basil = await _app(settings, clock, "http://127.0.0.1:9/v1", FakeAnthropic())
    try:
        assert basil.brain.background_mode() == "claude"
        monkeypatch.setenv("BASIL_LOCAL_JOBS", "on")
        assert basil.brain.background_mode() == "local"
        basil.db.set_setting("brain.background", "claude")  # the owner's own choice on Systems wins over the switch
        assert basil.brain.background_mode() == "claude"
    finally:
        await basil.stop()


async def test_the_online_list_is_plain_and_says_what_is_set_up(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = await _app(settings, clock, "http://127.0.0.1:9/v1")
    try:
        rows = localfirst.online_list(basil, {})
        assert [r["name"] for r in rows] == ["Install count", "Update check", "Claude", "Web search", "Weather", "Mail and calendar", "Watch", "Music",
                                             "Cloud voice", "Downloads"]
        assert not any(r["on"] for r in rows)  # a fresh install from source with no key: nothing goes online
        assert all(r["what"] and "basil" not in (r["name"] + r["what"]).lower() for r in rows)
        basil.settings.weather_lat, basil.settings.weather_lon = "41.6", "-93.6"
        with_key = {r["name"]: r["on"] for r in localfirst.online_list(basil, {"ANTHROPIC_API_KEY": "k"})}
        assert with_key["Claude"] and with_key["Web search"] and with_key["Weather"] and not with_key["Watch"]
    finally:
        await basil.stop()


async def test_the_one_click_install_lists_its_count_and_update_check_as_on(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil import feedback, updates

    basil = await _app(settings, clock, "http://127.0.0.1:9/v1")
    try:
        monkeypatch.setattr(updates, "one_click", lambda root=None: True)
        monkeypatch.setattr(feedback, "site", lambda path=None: {"url": "https://site.test", "key": "fake"})
        for name in feedback.OFF_ENVS:
            monkeypatch.delenv(name, raising=False)
        on = {r["name"]: r["on"] for r in localfirst.online_list(basil, {})}
        assert on["Install count"] and on["Update check"] and not on["Claude"]
        monkeypatch.setenv("TACTWELL_NO_INSTALL_COUNT", "1")
        basil.db.set_setting(updates.CHECK_KEY, "off")
        off = {r["name"]: r["on"] for r in localfirst.online_list(basil, {})}
        assert not off["Install count"] and not off["Update check"]
    finally:
        await basil.stop()


async def test_the_api_runs_the_setup_and_keeps_the_result(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.server import create_app

    monkeypatch.setenv("BASIL_LOCAL_JOBS", "")  # the route sets the real switch: put it back after the test
    async with Answering(FAST) as fake:
        basil = await _app(settings, clock, fake.url)
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            before = await (await client.get("/api/local-first")).json()
            assert before["ok"] is False and "at" not in before and len(before["online"]) == 10
            out = await (await client.post("/api/local-first")).json()
            assert out["ok"] and out["model"] == "tactwell-fast:latest" and out["jobs"] is True
            after = await (await client.get("/api/local-first")).json()
            assert after["ok"] and after["model"] == "tactwell-fast:latest" and after["say"] == out["say"]
            brain = await (await client.get("/api/brain")).json()
            assert (brain["mode"], brain["background"], brain["claude"]) == ("local", "local", False)
            assert brain["local"]["ready"] and brain["local"]["model"] == "tactwell-fast:latest"
            assert json.loads(basil.db.get_setting(localfirst.KEY, ""))["ok"] is True
        finally:
            await client.close()
            await basil.stop()
