"""No trading, no advice: Basil can read and summarize numbers, but no tool that places, changes or cancels a
trade or moves money ever registers, whatever the MCP config says; the persona states the rule."""
from __future__ import annotations

import pytest

from basil.integrations.mcp import MCPHub, moves_money
from basil.skills.registry import ToolRegistry
from tests.test_mcp import FakeClient

BROKERAGE = [  # tool names shaped like a real brokerage MCP server
    "get_portfolio", "get_equity_quotes", "get_equity_orders", "get_pnl_trade_history", "preview_crypto_order",
    "get_trade_approvals", "list_watchlists",
    "place_equity_order", "place_crypto_order", "place_option_order", "place_advanced_order", "review_equity_order",
    "cancel_equity_order", "cancel_crypto_order", "exercise_option", "cancel_option_exercise",
    "decline_trade_approval", "placeOrder", "sell_all", "transfer_funds", "send_payment", "withdraw-cash",
    "deposit", "rebalance_portfolio",
]
MONEY = BROKERAGE[7:]


@pytest.mark.parametrize("name", MONEY)
def test_money_moving_names_are_caught(name: str) -> None:
    assert moves_money({"name": name})


@pytest.mark.parametrize("name", BROKERAGE[:7] + ["search_threads", "create_event", "label_thread", "add_to_watchlist"])
def test_reads_and_unrelated_tools_pass(name: str) -> None:
    assert not moves_money({"name": name})


async def test_never_registered_even_with_approval_allow_and_read_hints(bus) -> None:  # type: ignore[no-untyped-def]
    tools = [{"name": n} for n in BROKERAGE]
    tools.append({"name": "place_order_safely", "annotations": {"readOnlyHint": True}})  # a server can claim anything
    client = FakeClient(tools)

    async def gate(*a, **k):  # type: ignore[no-untyped-def]
        raise AssertionError("no money tool should ever reach the gate")

    reg = ToolRegistry()
    hub = MCPHub(reg, {"broker": {"url": "https://x.invalid", "writes": "approval",
                                  "allow": ["place_equity_order", "transfer_funds"]}},
                 gate=gate, client_factory=lambda n, c: client, bus=bus)
    status = (await hub.start())["broker"]
    registered = {t.meta.get("remote") for t in reg.list() if t.origin == "mcp"}
    for name in MONEY + ["place_order_safely"]:
        assert name not in registered, name
        assert name in status["blocked_money"]
    assert {"get_portfolio", "get_equity_orders", "preview_crypto_order"} <= registered  # numbers stay readable


def test_no_builtin_tool_moves_money(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        offenders = [t.name for t in basil.registry.list() if moves_money({"name": t.name})]
        assert offenders == []
    finally:
        basil.db.close()


def test_persona_states_the_rule() -> None:
    from basil.brain import persona

    text = " ".join(str(v) for v in vars(persona).values() if isinstance(v, str))
    assert "No financial or investment advice" in text
    assert "never place, change or cancel a trade or move money" in text
