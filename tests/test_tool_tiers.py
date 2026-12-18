"""Claude's tool tiers (brain/tool_tiers.py): always-on prefix, dormant tools found by search_tools, the usage
counter, and the night pass that promotes and demotes from it."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from basil.brain import tool_tiers
from basil.brain.persona import build_system_prompt
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, text_message, tool_message


def make_app(settings: Any, client: Any) -> Any:
    from basil.app import BasilApp

    return BasilApp(settings, client=client, background=False)


def names(tools: list[dict[str, Any]], deferred: bool) -> list[str]:
    return [t["name"] for t in tools if bool(t.get("defer_loading")) == deferred and "type" not in t]


def test_payload_always_prefix_then_search_then_dormant(settings) -> None:  # type: ignore[no-untyped-def]
    app = make_app(settings, FakeAnthropic())
    try:
        tools = app.brain.tools_payload()
        always, dormant = names(tools, False), names(tools, True)
        search_at = always.index("search_tools")
        assert always[:search_at] == sorted(always[:search_at])  # name order: the cached prefix holds
        assert always[search_at + 1:] == []  # nothing but deferred tools (and the web tools) after it
        assert "set_lock" in dormant and "tax_documents" in dormant
        if "lacrosse_drills" in app.registry.names():  # the private build only
            assert "lacrosse_drills" in dormant
        assert not tool_tiers.PINNED & set(dormant)
        assert {"mindmap_add", "spotify", "set_light", "calendar_events", "phone_call", "remember", "recall",
                "confirm_action", "camera_events", "get_house_state", "sync_garmin", "health_patterns"} <= set(always)
        prompt = build_system_prompt()
        named = {n for n in app.registry.names() if f"{n}" in prompt and len(n) > 7}
        assert not named & set(dormant), named & set(dormant)  # a tool the prompt names is always sent
        assert len(dormant) > 100 and len(always) < 200
    finally:
        app.db.close()


def test_switch_off_sends_everything(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_CLAUDE_TOOL_TRIM", "0")
    app = make_app(settings, FakeAnthropic())
    try:
        tools = app.brain.tools_payload()
        assert not any(t.get("defer_loading") for t in tools) and "search_tools" not in names(tools, False)
        assert names(tools, False) == [t["name"] for t in app.registry.api_tools(eager=True)]
    finally:
        app.db.close()


def test_small_registry_unchanged() -> None:
    reg = ToolRegistry()

    async def h(args: dict[str, Any], ctx: Any) -> Any:
        return "ok"

    reg.register(Tool("get_time", "time", obj_schema({}), h))
    assert tool_tiers.payload(reg) == reg.api_tools(eager=True)  # nothing dormant: no search tool, no change


async def test_dormant_tool_found_and_called_on_a_claude_turn(settings) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([
        tool_message(("s1", "search_tools", {"query": "tax documents"})),
        tool_message(("t1", "tax_documents", {})),
        text_message("Here are the forms."),
        text_message("second turn"),
    ])
    app = make_app(settings, client)
    try:
        reply = await app.brain.ask("which tax forms have come", session="console")
        assert reply.text == "Here are the forms."
        first, second, third = client.stream_calls
        found = second["messages"][-1]["content"][0]
        assert found["type"] == "tool_result" and found["tool_use_id"] == "s1"
        refs = [b["tool_name"] for b in found["content"]]
        assert "tax_documents" in refs and all(b["type"] == "tool_reference" for b in found["content"])
        ran = third["messages"][-1]["content"][0]
        assert ran["tool_use_id"] == "t1" and not ran["is_error"]
        counts = app.registry.usage.counts()
        assert counts["tax_documents"]["uses"] == 1 and counts["search_tools"]["uses"] == 1
        await app.brain.ask("again", session="console")
        assert first["tools"] == second["tools"] == third["tools"] == client.stream_calls[3]["tools"]
    finally:
        app.db.close()


async def test_search_finds_nothing_says_so(settings) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([tool_message(("s1", "search_tools", {"query": "zzqx"})), text_message("No.")])
    app = make_app(settings, client)
    try:
        await app.brain.ask("zzqx", session="console")
        result = client.stream_calls[1]["messages"][-1]["content"][0]
        assert isinstance(result["content"], str) and "No tool fits" in result["content"]
    finally:
        app.db.close()


async def test_dormant_lock_keeps_its_gate(settings) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([
        tool_message(("s1", "search_tools", {"query": "unlock the front door lock"})),
        tool_message(("t1", "set_lock", {"door": "front", "locked": False})),
        text_message("Say yes to unlock."),
    ])
    app = make_app(settings, client)
    try:
        await app.brain.ask("unlock the front door", session="console")
        refs = [b["tool_name"] for b in client.stream_calls[1]["messages"][-1]["content"][0]["content"]]
        assert "set_lock" in refs
        result = client.stream_calls[2]["messages"][-1]["content"][0]["content"]
        assert "pending_confirmation" in str(result) or "Nothing has changed" in str(result)
        listed = await app.registry.execute("list_pending_actions", {}, _ctx())
        assert listed.data and listed.data[0]["kind"] == "unlock"
    finally:
        app.db.close()


def _ctx() -> Any:
    from basil.skills.registry import ToolContext

    return ToolContext()


# ------------------------------------------------------------------ the counter and the night pass
def registry_with(*tools: tuple[str, str]) -> ToolRegistry:
    reg = ToolRegistry()

    async def h(args: dict[str, Any], ctx: Any) -> Any:
        return "ok"

    for name, origin in tools:
        reg.register(Tool(name, name, obj_schema({}), h, origin=origin))
    return reg


def usage_for(db: Any, reg: ToolRegistry, day: list[date]) -> tool_tiers.ToolUsage:
    usage = tool_tiers.ToolUsage(db, reg, today=lambda: day[0])
    reg.usage = usage  # type: ignore[attr-defined]
    return usage


def test_counter_increments(db) -> None:  # type: ignore[no-untyped-def]
    reg = registry_with(("get_time", "builtin"))
    day = [date(2026, 12, 15)]
    usage = usage_for(db, reg, day)
    tool_tiers.record(reg, "get_time")
    tool_tiers.record(reg, "get_time")
    day[0] += timedelta(days=1)
    tool_tiers.record(reg, "get_time")
    assert usage.counts() == {"get_time": {"uses": 3, "last_used": "2026-12-16"}}
    assert usage.counts(1)["get_time"]["uses"] == 1
    assert usage.report()["tools"][0] == {"name": "get_time", "tier": "always", "uses": 3, "last_used": "2026-12-16"}


def test_promotion_after_two_uses_in_14_days(db, caplog) -> None:  # type: ignore[no-untyped-def]
    reg = registry_with(("lacrosse_drills", "builtin"), ("plate_math", "skill"), ("get_time", "builtin"))
    day = [date(2026, 12, 1)]
    usage = usage_for(db, reg, day)
    assert tool_tiers.tiers(reg) == {"lacrosse_drills": "dormant", "plate_math": "dormant", "get_time": "always"}
    usage.record("lacrosse_drills")
    usage.record("plate_math")
    assert usage.nightly() == []  # one use is not enough
    day[0] = date(2026, 12, 10)
    usage.record("lacrosse_drills")
    tool_tiers.record(reg, "plate_math")
    usage.record("plate_math")
    with caplog.at_level(logging.INFO, logger="basil.brain.tool_tiers"):
        changes = usage.nightly()
    assert sorted(changes) == ["tool tiers: lacrosse_drills -> always (used 2 times in 14 days)",
                               "tool tiers: plate_math -> always (used 3 times in 14 days)"]
    assert sum("tool tiers:" in r.message for r in caplog.records) == 2
    assert tool_tiers.tiers(reg)["lacrosse_drills"] == "always"
    payload = tool_tiers.payload(reg)
    assert not any(t.get("defer_loading") for t in payload)  # nothing dormant now
    assert usage.nightly() == []  # at most once a day


def test_old_uses_dont_promote(db) -> None:  # type: ignore[no-untyped-def]
    reg = registry_with(("lacrosse_drills", "builtin"))
    day = [date(2026, 11, 1)]
    usage = usage_for(db, reg, day)
    usage.record("lacrosse_drills")
    usage.record("lacrosse_drills")
    day[0] = date(2026, 11, 20)  # both uses are 19 days back
    assert usage.nightly() == [] and tool_tiers.tiers(reg)["lacrosse_drills"] == "dormant"


def test_demotion_after_45_quiet_days_except_pinned(db) -> None:  # type: ignore[no-untyped-def]
    reg = registry_with(("get_time", "builtin"), ("used_lately", "builtin"), ("phone_call", "builtin"),
                        ("camera_events", "builtin"), ("remember", "builtin"), ("health_patterns", "builtin"))
    day = [date(2026, 10, 1)]
    usage = usage_for(db, reg, day)
    assert usage.nightly() == []  # first night: every tool's quiet time starts counting now
    day[0] = date(2026, 11, 1)
    usage.record("used_lately")
    day[0] = date(2026, 11, 14)  # 44 days since the first night
    assert usage.nightly() == []
    day[0] = date(2026, 11, 15)  # 45 days
    assert usage.nightly() == ["tool tiers: get_time -> dormant (no use in 45 days)"]
    tier = tool_tiers.tiers(reg)
    assert tier["get_time"] == "dormant" and tier["used_lately"] == "always"
    assert all(tier[n] == "always" for n in ("phone_call", "camera_events", "remember", "health_patterns"))
    names_sent = [t["name"] for t in tool_tiers.payload(reg) if not t.get("defer_loading")]
    assert names_sent == sorted(n for n in tier if tier[n] == "always") + ["search_tools"]
    day[0] = date(2026, 11, 16)
    usage.record("get_time")
    usage.record("get_time")
    day[0] = date(2026, 11, 17)
    assert usage.nightly() == ["tool tiers: get_time -> always (used 2 times in 14 days)"]  # the user uses it again


def test_backfill_from_logged_turns(db) -> None:  # type: ignore[no-untyped-def]
    import json
    import time

    db.execute("INSERT INTO episodes(session, role, content, ts, meta) VALUES(?,?,?,?,?)",
               ("console", "assistant", "ok", time.time(), json.dumps({"tools": ["get_time", "get_time"]})))
    db.execute("INSERT INTO episodes(session, role, content, ts, meta) VALUES(?,?,?,?,?)",
               ("zz-test-x", "assistant", "ok", time.time(), json.dumps({"tools": ["get_time"]})))
    reg = registry_with(("get_time", "builtin"))
    usage = usage_for(db, reg, [date.today()])
    assert usage.counts()["get_time"]["uses"] == 2
    tool_tiers.ToolUsage(db, reg)  # once only
    assert usage.counts()["get_time"]["uses"] == 2


async def test_silent_night_pass_rechecks_tiers(settings) -> None:  # type: ignore[no-untyped-def]
    app = make_app(settings, FakeAnthropic())
    try:
        called: list[int] = []
        app.registry.usage.nightly = lambda: called.append(1) or []  # type: ignore[method-assign]
        await app.silent.nightly(force=True)
        assert called == [1]
    finally:
        app.db.close()
