import asyncio

import pytest

from basil.autonomy.reactor import Reactor
from basil.integrations.mcp import StdioMCPClient


async def test_a_timed_out_mcp_request_is_forgotten() -> None:
    client = StdioMCPClient("unused", timeout_s=0.01)

    async def sent(payload) -> None:
        return None

    client._send = sent  # type: ignore[method-assign]
    with pytest.raises(asyncio.TimeoutError):
        await client.request("tools/list")
    assert client._pending == {}


def test_the_reactor_keeps_only_its_newest_outcomes() -> None:
    reactor = Reactor(None, None, None, "off")
    for n in range(500):
        reactor.log.append({"n": n})
    assert len(reactor.log) == 200 and reactor.log[-1]["n"] == 499
