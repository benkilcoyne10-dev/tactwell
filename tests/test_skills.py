"""Tool registry, schema validation, skill safety checks, the sandbox and the approval gate."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from basil.skills.manager import SkillManager, render_skill_file
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from basil.skills.safety import check_source
from basil import procpipe
from basil.skills.sandbox import SkillRuntimeError, run_sandboxed
from basil.skills.schema import SchemaError, validate

GOOD = '''
def run(args, tools):
    import math
    total = tools.call("add", a=args["n"], b=1)
    print("adding")
    return {"sqrt": math.sqrt(args["n"]), "plus_one": total["sum"]}
'''


# ------------------------------------------------------------------ schema
def test_validate_types_enums_bounds_and_nesting() -> None:
    schema = {
        "type": "object", "additionalProperties": False, "required": ["name"],
        "properties": {
            "name": {"type": "string", "minLength": 2, "maxLength": 5},
            "level": {"type": "integer", "minimum": 0, "maximum": 10},
            "mode": {"enum": ["a", "b"]},
            "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
            "maybe": {"type": ["string", "null"]},
        },
    }
    validate({"name": "Sam", "level": 3, "mode": "a", "tags": ["x"], "maybe": None}, schema)
    validate({"name": "Sam", "level": 3.0}, schema)  # whole floats count as integers
    for bad in ({}, {"name": "B"}, {"name": "Benjamin"}, {"name": "Sam", "level": 11}, {"name": "Sam", "level": True},
                {"name": "Sam", "mode": "c"}, {"name": "Sam", "tags": [1]}, {"name": "Sam", "tags": ["a", "b", "c"]},
                {"name": "Sam", "extra": 1}, {"name": "Sam", "level": 2.5}):
        with pytest.raises(SchemaError):
            validate(bad, schema)
    validate("anything", {})


# ------------------------------------------------------------------ registry
async def test_registry_execute_validates_times_out_and_reports_errors() -> None:
    import asyncio
    registry = ToolRegistry()
    changes: list[int] = []
    registry.on_change(lambda: changes.append(1))

    @registry.add("echo", "Echo", obj_schema({"x": {"type": "integer"}}, ["x"]))
    async def echo(args, ctx):
        return {"x": args["x"], "source": ctx.source}

    async def slow(args, ctx):
        await asyncio.sleep(1)

    async def boom(args, ctx):
        raise RuntimeError("nope")

    registry.register(Tool("slow", "Slow", obj_schema(), slow, timeout_s=0.05))
    registry.register(Tool("boom", "Boom", obj_schema(), boom))
    assert registry.names() == ["boom", "echo", "slow"] and len(changes) == 3
    ok = await registry.execute("echo", {"x": 2}, ToolContext(source="voice"))
    assert not ok.is_error and ok.data == {"x": 2, "source": "voice"} and json.loads(ok.content)["x"] == 2
    assert "INVALID_INPUT" in (await registry.execute("echo", {"x": "2"})).content
    assert "INVALID_JSON" in (await registry.execute("echo", "not a dict")).content
    assert "Unknown tool" in (await registry.execute("nope", {})).content
    assert "timed out" in (await registry.execute("slow", {})).content
    failed = await registry.execute("boom", {})
    assert failed.is_error and "RuntimeError: nope" in failed.content
    api = registry.api_tools()
    assert [t["name"] for t in api] == ["boom", "echo", "slow"] and api[0]["eager_input_streaming"] is True
    assert "eager_input_streaming" not in registry.api_tools(eager=False)[0]
    with pytest.raises(ValueError):
        registry.register(Tool("echo", "dup", obj_schema(), echo), replace=False)
    assert registry.unregister("boom") and not registry.unregister("boom")
    assert registry.get("echo").info()["category"] == "general"


# ------------------------------------------------------------------ static safety
def _skill(code: str, name: str = "demo_skill") -> str:
    return render_skill_file(name, "demo", obj_schema(), [], None, code)


def test_safety_accepts_plain_code() -> None:
    report = check_source(_skill(GOOD))
    assert report.ok, report.errors
    assert report.meta["name"] == "demo_skill"


@pytest.mark.parametrize("code,needle", [
    ("import os\ndef run(args, tools):\n    return 1", "import of 'os'"),
    ("from subprocess import run as r\ndef run(args, tools):\n    return 1", "import from 'subprocess'"),
    ("def run(args, tools):\n    return open('x').read()", "'open'"),
    ("def run(args, tools):\n    return eval('1')", "'eval'"),
    ("def run(args, tools):\n    return ().__class__", "private attribute"),
    ("def run(args, tools):\n    return getattr(tools, 'x')", "'getattr'"),
    ("async def run(args, tools):\n    return 1", "async"),
    ("def run(args):\n    return 1", "exactly two"),
    ("def go(args, tools):\n    return 1", "missing top-level function"),
    ("print('hi')\ndef run(args, tools):\n    return 1", "top-level code"),
    ("def run(args, tools):\n    global x\n    return 1", "global"),
    ("def run(args, tools)\n    return 1", "syntax error"),
])
def test_safety_rejects_dangerous_code(code: str, needle: str) -> None:
    report = check_source(_skill(code))
    assert not report.ok and any(needle in e for e in report.errors), report.errors
    with pytest.raises(ValueError):
        report.raise_for_errors()


def test_safety_requires_literal_metadata_and_size_limit() -> None:
    assert any("missing module-level SKILL" in e for e in check_source("def run(args, tools):\n    return 1").errors)
    assert not check_source("SKILL = dict(name='x')\ndef run(args, tools):\n    return 1").ok
    assert not check_source("SKILL = {}\n" + "x = 1\n" * 5000 + "def run(args, tools):\n    return 1").ok


# ------------------------------------------------------------------ sandbox
async def test_sandbox_runs_tools_and_captures_logs() -> None:
    calls = []

    async def call_tool(name, args):
        calls.append((name, args))
        return True, json.dumps({"sum": args["a"] + args["b"]})

    code = _skill(GOOD)
    result = await run_sandboxed(code, {"n": 16}, call_tool, ["add"], timeout_s=20)
    assert result.result == {"sqrt": 4.0, "plus_one": 17}
    assert result.logs == ["adding"] and calls == [("add", {"a": 16, "b": 1})]
    assert result.tool_calls[0]["ok"] is True


async def test_sandbox_blocks_undeclared_tools_imports_and_slow_code() -> None:
    async def call_tool(name, args):
        return True, "{}"

    with pytest.raises(SkillRuntimeError, match="did not declare"):
        await run_sandboxed(_skill(GOOD), {"n": 1}, call_tool, [], timeout_s=20)
    sneaky = "def run(args, tools):\n    m = __import__('os')\n    return 1"
    with pytest.raises(SkillRuntimeError, match="not allowed|NameError"):
        await run_sandboxed(sneaky, {}, call_tool, [], timeout_s=20)
    spin = "def run(args, tools):\n    while True:\n        pass"
    with pytest.raises(SkillRuntimeError, match="timed out"):
        await run_sandboxed(spin, {}, call_tool, [], timeout_s=1.5)
    leaky = "def run(args, tools):\n    return open('/etc/hostname').read()"
    with pytest.raises(SkillRuntimeError, match="NameError"):
        await run_sandboxed(leaky, {}, call_tool, [], timeout_s=20)


async def test_sandbox_failed_tool_raises_inside_skill() -> None:
    async def call_tool(name, args):
        return False, "denied"

    code = "def run(args, tools):\n    try:\n        tools.call('add', a=1, b=2)\n    except RuntimeError as e:\n        return str(e)"
    assert (await run_sandboxed(code, {}, call_tool, ["add"], timeout_s=20)).result == "denied"


# ------------------------------------------------------------------ manager: the approval gate
@pytest.fixture
def manager(tmp_path: Path, bus) -> SkillManager:
    registry = ToolRegistry()

    @registry.add("add", "Add", obj_schema({"a": {"type": "number"}, "b": {"type": "number"}}, ["a", "b"]))
    async def add(args, ctx):
        return {"sum": args["a"] + args["b"], "source": ctx.source}

    registry.register(Tool("set_lock", "Lock", obj_schema(), add, skill_callable=False))
    m = SkillManager(tmp_path / "skills", registry, bus, timeout_s=20)
    m.register_tools()
    return m


async def test_skill_is_pending_until_approved_then_runs(manager: SkillManager, recorder) -> None:
    info = await manager.create_skill("root_plus", "Square root plus one", GOOD.strip(),
                                      input_schema=obj_schema({"n": {"type": "number"}}, ["n"]),
                                      uses_tools=["add"], test_args={"n": 9})
    assert info.status == "pending" and manager.registry.get("root_plus") is None
    with pytest.raises(PermissionError):
        await manager.run_skill("root_plus", {"n": 4})
    outcome = await manager.approve("root_plus", approver="test")
    assert outcome["ran"] and outcome["result"] == {"sqrt": 3.0, "plus_one": 10}
    tool = manager.registry.get("root_plus")
    assert tool is not None and tool.origin == "skill" and not tool.skill_callable
    ran = await manager.registry.execute("root_plus", {"n": 25})
    assert ran.data["result"]["sqrt"] == 5.0
    assert {"skills.pending", "skills.approved", "skills.ran"} <= set(recorder.topics())


async def test_approval_is_for_the_code_that_was_read(manager: SkillManager) -> None:
    info = await manager.create_skill("swap_me", "x", "def run(args, tools):\n    return 1")
    read = info.sha256
    info.path.write_text(info.path.read_text().replace("return 1", "return 2"))
    with pytest.raises(ValueError, match="changed since you read it"):
        await manager.approve("swap_me", reviewed=read)
    assert manager.skills["swap_me"].status == "pending" and not manager.approvals_path.exists()
    await manager.approve("swap_me", reviewed=manager.skills["swap_me"].sha256)
    assert manager.skills["swap_me"].status == "approved"


async def test_editing_an_approved_skill_drops_it_back_to_pending(manager: SkillManager) -> None:
    await manager.create_skill("edit_me", "x", "def run(args, tools):\n    return 1")
    await manager.approve("edit_me")
    assert manager.skills["edit_me"].status == "approved"
    path = manager.skills["edit_me"].path
    path.write_text(path.read_text().replace("return 1", "return 2"))
    with pytest.raises(PermissionError, match="changed since"):
        await manager.run_skill("edit_me", {})
    assert manager.skills["edit_me"].status == "pending" and manager.registry.get("edit_me") is None


async def test_hot_reload_revoke_delete(manager: SkillManager) -> None:
    await manager.create_skill("reload_me", "x", "def run(args, tools):\n    return 1")
    await manager.approve("reload_me")
    assert manager.check_for_changes() is False
    (manager.dir / "dropped_in.py").write_text(_skill("def run(args, tools):\n    return 3", "dropped_in"))
    assert manager.check_for_changes() is True
    assert manager.skills["dropped_in"].status == "pending"
    await manager.revoke("reload_me")
    assert manager.registry.get("reload_me") is None
    assert await manager.delete("reload_me") and not await manager.delete("reload_me")
    assert "reload_me" not in manager.skills
    statuses = {s["name"]: s["status"] for s in manager.list_dicts(include_code=False)}
    assert statuses == {"dropped_in": "pending"}


async def test_create_skill_rejections(manager: SkillManager) -> None:
    for kwargs, msg in [
        ({"name": "Bad Name"}, "snake_case"),
        ({"name": "add"}, "built-in"),
        ({"name": "lock_it", "uses_tools": ["set_lock"]}, "may not call"),
        ({"name": "ghost", "uses_tools": ["nope"]}, "unknown tool"),
        ({"name": "evil_one", "code": "import os\ndef run(args, tools):\n    return 1"}, "safety"),
        ({"name": "meta_one", "code": "SKILL = {}\ndef run(args, tools):\n    return 1"}, "metadata"),
        ({"name": "schema_one", "input_schema": {"type": "string"}}, "type 'object'"),
    ]:
        args = {"description": "d", "code": "def run(args, tools):\n    return 1", **kwargs}
        with pytest.raises(ValueError, match=msg):
            await manager.create_skill(**args)
    await manager.create_skill("twice", "d", "def run(args, tools):\n    return 1")
    with pytest.raises(ValueError, match="already exists"):
        await manager.create_skill("twice", "d", "def run(args, tools):\n    return 2")
    await manager.create_skill("twice", "d", "def run(args, tools):\n    return 2", overwrite=True)


async def test_invalid_file_cannot_be_approved_and_name_must_match(manager: SkillManager) -> None:
    (manager.dir / "evil.py").write_text("SKILL = {'name': 'evil'}\nimport os\ndef run(args, tools):\n    return 1\n")
    (manager.dir / "wrong_name.py").write_text(_skill("def run(args, tools):\n    return 1", "other_name"))
    manager.scan()
    assert manager.skills["evil"].status == "invalid"
    with pytest.raises(ValueError, match="cannot be approved"):
        await manager.approve("evil")
    assert manager.skills["other_name"].status == "invalid"
    with pytest.raises(KeyError):
        await manager.approve("missing")
    with pytest.raises(KeyError):
        await manager.run_skill("missing", {})


async def test_model_tools_create_and_list(manager: SkillManager) -> None:
    made = await manager.registry.execute("create_new_skill", {
        "name": "word_count", "description": "Count words", "test_args": {"text": "a b c"},
        "code": "def run(args, tools):\n    return len(args['text'].split())",
        "input_schema": obj_schema({"text": {"type": "string"}}, ["text"]),
    }, ToolContext())
    assert made.data["status"] == "pending" and "NOT run" in made.data["message"]
    listed = await manager.registry.execute("list_skills", {}, ToolContext())
    assert listed.data[0]["name"] == "word_count" and "code" not in listed.data[0]
    approved = await manager.approve("word_count")
    assert approved["result"] == 3


async def test_skill_tool_calls_run_with_skill_source(manager: SkillManager) -> None:
    code = "def run(args, tools):\n    return tools.call('add', a=1, b=2)"
    await manager.create_skill("who_calls", "x", code, uses_tools=["add"])
    await manager.approve("who_calls")
    result = await manager.run_skill("who_calls", {}, ToolContext(source="chat"))
    assert result["result"] == {"sum": 3, "source": "skill"}


def test_sandbox_closes_its_pipes(monkeypatch):
    real, procs = procpipe.spawn, []

    async def spy(*a, **k):
        procs.append(await real(*a, **k))
        return procs[-1]

    monkeypatch.setattr(procpipe, "spawn", spy)

    async def go():
        await run_sandboxed("def run(args, tools):\n    return 1\n", {}, None, [])
        proc = procs[0]
        for _ in range(100):  # stdin is closed from its own thread
            if proc.stdin.is_closing():
                break
            await asyncio.sleep(0.02)
        return [proc.stdin.is_closing(), proc.stdout.at_eof(), proc.stderr.at_eof(), proc.returncode is not None]

    assert asyncio.run(go()) == [True, True, True, True]
