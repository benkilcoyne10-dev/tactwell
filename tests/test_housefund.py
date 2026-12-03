"""First-year surprises fund: The user's figures only, a running total, nothing guessed."""
from __future__ import annotations

from basil.cos.housefund import HouseFund, register_housefund_tools
from basil.skills.registry import ToolContext, ToolRegistry


async def test_running_total_against_the_set_aside(db, clock) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_housefund_tools(registry, HouseFund(db, clock))
    read, write = registry.get("house_fund").handler, registry.get("house_fund_log").handler
    me = ToolContext(source="user")
    assert (await write({"action": "spend", "amount": 180, "what": "water heater part"}, me))["say"] == (
        "House repairs so far: $180 on 1 repair. No set-aside figure yet.")
    await write({"action": "set_aside", "amount": 3000}, me)
    await write({"action": "spend", "amount": 3000.5, "what": "furnace"}, me)
    assert (await read({}, me))["say"] == "House fund: $3,000 set aside, $3,180.50 on 2 repairs, -$180.50 left."
    undone = await write({"action": "undo"}, me)
    assert undone["removed"]["what"] == "furnace" and undone["left"] == 2820
    for bad in ({"action": "spend", "what": "x"}, {"action": "spend", "amount": -5, "what": "x"},
                {"action": "spend", "amount": float("nan"), "what": "x"}, {"action": "spend", "amount": 5}):
        assert "error" in await write(bad, me)
    assert "error" in await write({"action": "undo"}, ToolContext(source="mcp"))
    assert (await read({}, me))["spent"] == 180  # nothing refused was stored
