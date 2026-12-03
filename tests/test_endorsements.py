"""Endorsement tracker: The user's names and answers only; asks are dated; drafts are never sent."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from basil.cos.endorsements import Endorsements, register_endorsement_tools
from basil.skills.registry import ToolContext, ToolRegistry


async def test_a_person_moves_from_could_to_yes_with_dates(db, clock) -> None:  # type: ignore[no-untyped-def]
    start = clock.now()
    now = [start]
    book = Endorsements(db, SimpleNamespace(now=lambda: now[0]))
    registry = ToolRegistry()
    register_endorsement_tools(registry, book)
    tool = registry.get("endorsements").handler
    me = ToolContext(source="user")
    assert "No one on your endorsement list" in (await tool({}, me))["say"]
    await tool({"action": "update", "name": "Pat Kim", "role": "retired principal"}, me)
    await tool({"action": "update", "name": "pat kim", "status": "asked", "ask": "a quote for my flyer"}, me)
    now[0] = start + timedelta(days=4)
    board = await tool({"action": "list"}, me)
    assert board["asked"][0]["days_waiting"] == 4 and board["asked"][0]["role"] == "retired principal"
    draft = await tool({"action": "draft", "name": "Pat Kim"}, me)
    assert draft["draft"].startswith("Hi Pat,") and "a quote for my flyer" in draft["draft"]
    assert "Never send" in draft["note"]
    done = await tool({"action": "update", "name": "Pat Kim", "status": "yes"}, me)
    assert done["saved"]["answered"] == now[0].date().isoformat() and done["saved"]["asked"] == start.date().isoformat()
    assert (await tool({}, me))["say"].endswith("Yes from Pat Kim.")
    assert "error" in await tool({"action": "draft", "name": "Nobody"}, me)
    assert "error" in await tool({"action": "update", "name": "X"}, me)
    assert "error" in await tool({}, ToolContext(source="mcp"))
