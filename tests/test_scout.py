"""The weekly GitHub scout: schedule, safety limits, dedupe and what it files."""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from basil.cos import Notifier, TaskBoard
from basil.cos.scout import GitHubScout, register_scout_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO, FakeAnthropic, text_message


def idea(repo: str, title: str = "Idea") -> dict[str, str]:
    return {"title": title, "repo_url": f"https://github.com/{repo}", "summary": "A thing.", "why": "Helps.",
            "effort": "small", "kind": "integration", "risks": "none noted"}


def scripted(*ideas: dict[str, str], notes: str = "Research notes about repos.") -> list[dict]:
    return [text_message(notes), text_message(json.dumps({"ideas": list(ideas)}))]


def make(settings, db, bus, clock, client: FakeAnthropic, registry: ToolRegistry | None = None):
    board = TaskBoard(db, bus)
    notifier = Notifier(db, bus, clock, speak=None)
    brain = SimpleNamespace(available=True, client=client)
    return GitHubScout(settings, db, bus, clock, board, notifier, brain, registry), board, notifier


async def test_run_files_one_task_and_uses_only_github_web_tools(settings, db, bus, clock):
    client = FakeAnthropic(script=scripted(idea("acme/voice-kit", "Voice kit"),
                                           {**idea("x/y"), "repo_url": "https://evil.example.com/x/y"},
                                           idea("Acme/Voice-Kit", "duplicate"),
                                           idea("home/mcp-thing", "HA MCP")))
    scout, board, notifier = make(settings, db, bus, clock, client)

    report = await scout.run()

    assert report["status"] == "ok"
    assert [i["title"] for i in report["ideas"]] == ["Voice kit", "HA MCP"]
    tasks = board.needs_you()
    assert len(tasks) == 1 and tasks[0]["id"] == report["task_id"]
    assert "acme/voice-kit" in tasks[0]["note"].lower() and "installed" in tasks[0]["note"]
    assert notifier.list()[0]["spoken"] == 0

    research, structure = client.stream_calls
    assert [t["type"] for t in research["tools"]] == ["web_search_20260209", "web_fetch_20260209"]
    assert research["tools"][0]["allowed_domains"] == ["github.com"]
    assert set(research["tools"][1]["allowed_domains"]) == {"github.com", "raw.githubusercontent.com"}
    assert "tools" not in structure
    assert structure["output_config"]["format"]["type"] == "json_schema"
    assert research["model"] == settings.model


async def test_already_proposed_repos_are_not_filed_again(settings, db, bus, clock):
    client = FakeAnthropic(script=scripted(idea("acme/voice-kit")) + scripted(idea("acme/voice-kit")))
    scout, board, _ = make(settings, db, bus, clock, client)
    await scout.run()
    second = await scout.run()
    assert second["ideas"] == [] and "task_id" not in second
    assert len(board.needs_you()) == 1
    assert "acme/voice-kit" in client.stream_calls[2]["messages"][0]["content"]


async def test_pause_turn_continues_the_research(settings, db, bus, clock):
    client = FakeAnthropic(script=[text_message("half", stop_reason="pause_turn"), text_message("rest"),
                                   text_message(json.dumps({"ideas": [idea("a/b")]}))])
    scout, _, _ = make(settings, db, bus, clock, client)
    report = await scout.run()
    assert len(report["ideas"]) == 1
    assert client.stream_calls[1]["messages"][-1]["role"] == "assistant"


async def test_errors_are_reported_not_raised(settings, db, bus, clock):
    client = FakeAnthropic(script=[text_message("notes"), text_message("not json")])
    scout, board, _ = make(settings, db, bus, clock, client)
    report = await scout.run()
    assert report["status"] == "error" and scout.last()["status"] == "error"
    assert board.needs_you() == []


async def test_weekly_schedule(settings, db, bus, clock):
    client = FakeAnthropic(script=scripted(idea("a/b")))
    scout, _, _ = make(settings, db, bus, clock, client)
    assert not scout.due()  # Thursday
    clock.freeze(datetime(2026, 11, 29, 19, 20, tzinfo=CHICAGO))  # Sunday 7:20 pm
    assert scout.due()
    assert (await scout.tick())["status"] == "ok"
    assert not scout.due()  # once per week
    clock.freeze(datetime(2026, 11, 29, 21, 0, tzinfo=CHICAGO))
    assert not scout.due()  # outside the hour
    settings.scout_enabled = False
    clock.freeze(datetime(2026, 12, 6, 19, 5, tzinfo=CHICAGO))
    assert not scout.due()


async def test_tool_refuses_runs_basil_starts_itself(settings, db, bus, clock):
    registry = ToolRegistry()
    scout, _, _ = make(settings, db, bus, clock, FakeAnthropic(script=scripted(idea("a/b"))), registry)
    register_scout_tools(registry, scout)
    run = registry.get("github_scout_run")
    assert run is not None and registry.get("github_scout_report") is not None
    refused = await run.handler({}, ToolContext(source="autonomous"))
    assert refused["status"] == "refused"
