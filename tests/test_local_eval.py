"""Local quality gate: The user's real questions, Claude's actual replies as the reference, plain-code grading, no
Claude call, and an honest verdict on Systems."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.brain.local_engine import LocalEngine
from basil.brain.localeval import (LocalEval, collect, facts, register_localeval_tools, run, score, summarize,
                                   systems_line)


class DB:
    def __init__(self, rows: list[tuple[str, str, str, dict[str, Any]]]) -> None:
        self.rows = [{"id": i + 1, "ts": 1000.0 + i, "session": s, "role": r, "content": c, "meta": json.dumps(m)}
                     for i, (s, r, c, m) in enumerate(rows)]

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        return sorted(self.rows, key=lambda r: (r["session"], r["id"]))


ROWS = [
    ("console", "user", "What does BASIL stand for", {"source": "hud"}),
    ("console", "assistant", "the user Always Succeeds In Life. You picked it today.", {"tools": [], "ms": 2400}),
    ("console", "user", "what's on my calendar tomorrow", {"source": "voice"}),
    ("console", "assistant", "Two things: the clerk call at 10 AM and lifting at 5 PM.", {"tools": ["calendar_events"]}),
    ("console", "user", "Ttyl.", {"source": "hud"}),  # one word: not a question worth grading
    ("console", "assistant", "Safe flight.", {"tools": []}),
    ("phone", "user", "How many ounces are in a pound again", {"source": "chat"}),
    ("phone", "assistant", "There are 16 ounces in a pound.", {"tools": [], "ms": 1800}),
    ("zz-test-1", "user", "test question here please", {"source": "chat"}),
    ("zz-test-1", "assistant", "a test answer for you", {"tools": []}),
    ("staff-garlic", "user", "staff question to answer", {"source": "chat"}),
    ("staff-garlic", "assistant", "staff answer to the question", {"tools": []}),
    ("phone", "user", "remind me what you can do", {"source": "autonomous"}),  # not a person
    ("phone", "assistant", "Lots of things.", {"tools": []}),
]


class Local:
    model = "gpt-oss:20b"

    def __init__(self, answers: dict[str, str], up: bool = True, slow: str = "") -> None:
        self.answers, self.up, self.slow = answers, up, slow
        self.asked: list[str] = []

    async def ready(self) -> bool:
        return self.up

    async def complete(self, system: str, user: str, max_tokens: int = 400) -> str:
        self.asked.append(user)
        if user == self.slow:
            await asyncio.sleep(1)
        return self.answers.get(user, "")


def _tick() -> Any:
    t = {"now": 0.0}

    def clock() -> float:
        t["now"] += 0.5
        return t["now"]
    return clock


def test_collects_only_owners_tool_free_questions() -> None:
    got = collect(DB(ROWS))
    qs = [p["q"] for p in got["pairs"]]
    assert qs == ["How many ounces are in a pound again", "What does BASIL stand for"]  # newest first
    assert got["skipped_tools"] == 1
    assert got["pairs"][0]["ref"] == "There are 16 ounces in a pound." and got["pairs"][0]["ref_ms"] == 1800


def test_the_local_and_backup_minds_never_grade_themselves() -> None:
    rows = []
    for engine in ("claude", "local", "backup"):
        rows += [("console", "user", f"a question for {engine}", {"source": "chat"}),
                 ("console", "assistant", f"the {engine} answer", {"tools": [], "engine": engine})]
    assert [p["ref"] for p in collect(DB(rows))["pairs"]] == ["the claude answer"]


def test_grading_in_plain_code() -> None:
    assert "16" in facts("There are 16 ounces in a pound.") and "dana" in facts("Call it with Dana at 3 PM")
    good = score("There are 16 ounces in a pound.", "A pound has 16 ounces.")
    bad = score("There are 16 ounces in a pound.", "I'm not sure, maybe 12 grams.")
    assert good["passed"] and good["facts"] == 1.0
    assert not bad["passed"] and bad["agreement"] < good["agreement"]
    assert score("Hello there friend", "")["passed"] is False


async def test_a_run_grades_and_writes_without_calling_claude(tmp_path: Path) -> None:
    local = Local({"How many ounces are in a pound again": "16 ounces make a pound.",
                   "What does BASIL stand for": "No idea, sorry."})
    out = await run(local, DB(ROWS), tmp_path, clock=_tick(), now=lambda: datetime(2026, 11, 29, 2, 0))
    assert out["ran"] and out["n"] == 2 and out["passed"] == 1 and out["skipped_tools"] == 1
    assert out["local_ms"] == 500 and out["claude_ms"] == 2100
    assert out["ready"] is False and out["verdict"].startswith("not yet: 1 of 2 pass")
    assert sorted(local.asked) == ["How many ounces are in a pound again", "What does BASIL stand for"]
    line = systems_line(tmp_path)
    assert line["name"] == "Local quality gate" and not line["ok"]
    assert "1/2 agree with Claude" in line["detail"] and "median 0.5 s vs Claude 2.1 s" in line["detail"]


async def test_ready_only_when_it_passes_and_is_fast() -> None:
    fast = [{"agreement": 0.9, "passed": True, "ms": 3000, "ref_ms": 2000}] * 9 + \
           [{"agreement": 0.1, "passed": False, "ms": 3000}]
    assert summarize(fast)["ready"] and summarize(fast)["verdict"] == "ready for Local first"
    slow = [{**i, "ms": 40_000} for i in fast]
    assert not summarize(slow)["ready"] and "median 40.0 s" in summarize(slow)["verdict"]


async def test_a_timeout_is_an_error_not_a_crash(tmp_path: Path) -> None:
    local = Local({"What does BASIL stand for": "The user Always Succeeds In Life."}, slow="How many ounces are in a pound again")
    out = await run(local, DB(ROWS), tmp_path, per_question_s=0.05)
    assert out["ran"] and out["errors"] == 1
    assert next(i for i in out["items"] if i.get("error"))["error"].startswith("no answer in")


async def test_no_server_no_eval(tmp_path: Path) -> None:
    out = await run(Local({}, up=False), DB(ROWS), tmp_path)
    assert out["ran"] is False and "isn't answering" in out["reason"]
    assert systems_line(tmp_path)["error"] == "the local model server isn't answering"
    assert (await run(None, DB(ROWS), tmp_path))["reason"] == "no local model is set up"


async def test_tool_runs_in_background_for_owner_only(tmp_path: Path) -> None:
    class Reg:
        tools: dict[str, Any] = {}

        def register(self, t: Any) -> None:
            self.tools[t.name] = t

    from types import SimpleNamespace

    ev = LocalEval(DB(ROWS), tmp_path, lambda: Local({"What does BASIL stand for": "The user Always Succeeds In Life."}))
    reg = Reg()
    register_localeval_tools(reg, ev)
    tool = reg.tools["local_quality_gate"]
    assert "error" in await tool.handler({"run": True}, SimpleNamespace(source="scheduler"))
    started = await tool.handler({"run": True}, SimpleNamespace(source="chat"))
    assert started["started"] is True
    assert (await tool.handler({"run": True}, SimpleNamespace(source="chat")))["started"] is False  # one at a time
    await ev.task
    last = (await tool.handler({}, SimpleNamespace(source="chat")))["last"]
    assert last["n"] == 2 and "items" not in last


async def test_switching_the_model_mid_run_stops_it_and_keeps_the_last_result(tmp_path: Path) -> None:
    asked, release = asyncio.Event(), asyncio.Event()

    class Paused(Local):
        model = "model-a"

        async def complete(self, system: str, user: str, max_tokens: int = 400) -> str:
            self.asked.append(self.model)
            asked.set()
            await release.wait()
            return "an answer"

    (tmp_path / "local_eval.json").write_text('{"model": "earlier"}', encoding="utf-8")
    local = Paused({})
    task = asyncio.create_task(run(local, DB(ROWS), tmp_path))
    await asyncio.wait_for(asked.wait(), 5)
    local.model = "model-b"
    release.set()
    out = await asyncio.wait_for(task, 5)
    assert local.asked == ["model-a"]  # model-b was never asked
    assert not out["ran"] and not out["items"] and "switched" in out["reason"]
    assert json.loads((tmp_path / "local_eval.json").read_text(encoding="utf-8")) == {"model": "earlier"}


@pytest.mark.parametrize("up", [True, False])
async def test_a_switch_during_the_readiness_check_saves_nothing(tmp_path: Path, up: bool) -> None:
    asked, release = asyncio.Event(), asyncio.Event()

    class Slow(Local):
        model = "model-a"

        async def ready(self) -> bool:
            asked.set()
            await release.wait()
            return up

    (tmp_path / "local_eval.json").write_text('{"model": "earlier"}', encoding="utf-8")
    local = Slow({})
    task = asyncio.create_task(run(local, DB(ROWS), tmp_path))
    await asyncio.wait_for(asked.wait(), 5)
    local.model = "model-b"
    release.set()
    out = await asyncio.wait_for(task, 5)
    assert not local.asked and not out["ran"] and "switched" in out["reason"]
    assert json.loads((tmp_path / "local_eval.json").read_text(encoding="utf-8")) == {"model": "earlier"}


@pytest.mark.parametrize("away_and_back", [True, False])
async def test_a_switch_around_the_last_answer_saves_no_verdict(tmp_path: Path, away_and_back: bool) -> None:
    """Away and back: model-b answers the last question and the name reads model-a again. Otherwise: the switch
    lands while model-a writes the last answer."""
    answered: list[str] = []
    last = len(collect(DB(ROWS))["pairs"])

    async def chat(request: web.Request) -> web.Response:
        answered.append((await request.json())["model"])
        if len(answered) == last:
            local.use("model-a" if away_and_back else "model-b")
        return web.json_response({"choices": [{"message": {"content": "16 ounces in a pound"}}]})

    ticks: list[int] = []

    def clock() -> float:  # read just before and just after each question
        ticks.append(1)
        if away_and_back and len(ticks) == 2 * last - 1:
            local.use("model-b")
        return 0.0

    class Engine(LocalEngine):
        async def ready(self) -> bool:
            return True

        async def keep_warm(self) -> bool:
            return True

    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat)
    (tmp_path / "local_eval.json").write_text('{"model": "earlier"}', encoding="utf-8")
    async with TestServer(app) as server:
        local = Engine(None, None, str(server.make_url("/v1")), "model-a", lambda: "S")
        out = await run(local, DB(ROWS), tmp_path, clock=clock)
    assert answered[-1] == ("model-b" if away_and_back else "model-a") and len(answered) == last
    assert not out["ran"] and not out["items"] and "switched" in out["reason"]
    assert json.loads((tmp_path / "local_eval.json").read_text(encoding="utf-8")) == {"model": "earlier"}
