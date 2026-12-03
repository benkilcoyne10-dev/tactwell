"""evals/tool_prompts.jsonl: every prompt expects a tool Basil really has. No model is called."""
from __future__ import annotations

import json
from pathlib import Path

from basil.app import BasilApp
from basil.integrations.google import register_google_write_tools
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic

ROWS = [json.loads(line) for line in
        (Path(__file__).parent.parent / "evals" / "tool_prompts.jsonl").read_text(encoding="utf-8").splitlines()]


async def test_every_prompt_names_a_real_tool(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False)
    await app.start()
    try:
        writes = ToolRegistry()  # mail and calendar writes register only with a Google account that may write
        register_google_write_tools(writes, object(), lambda *a: None)
        known = set(app.registry.names()) | set(writes.names())
    finally:
        await app.stop()
    assert len(ROWS) > 150 and len({r["id"] for r in ROWS}) == len(ROWS)
    assert {r["expect"] for r in ROWS} == {"tool", "clarify", "refuse"}
    assert all((r["expect"] == "tool") == bool(r["tool"]) and r["prompt"].strip() for r in ROWS)
    missing = sorted({r["tool"] for r in ROWS if r["tool"]} - known)
    assert not missing, f"not Basil tools: {missing}"
