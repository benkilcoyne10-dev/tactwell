"""Audit of Nov 30, R4 and R5, and Nov 29 item 10: long MCP replies, overrun helpers, failed contact searches."""
from __future__ import annotations

import asyncio
import sys

import pytest

from basil.integrations.mcp import StdioMCPClient
from basil.presence import communicate
from basil.telephony import Telephony

SERVER = r"""
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    size = m["params"]["size"]
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"text": "x" * size}}), flush=True)
"""


async def test_a_long_mcp_reply_arrives_and_the_server_stays_usable() -> None:
    client = StdioMCPClient(sys.executable, ["-c", SERVER], timeout_s=20)
    await client.start()
    try:
        assert len((await client.request("t", {"size": 200_000}))["text"]) == 200_000
        assert (await client.request("t", {"size": 5}))["text"] == "xxxxx"
    finally:
        await client.close()


async def test_a_helper_that_overruns_is_stopped() -> None:
    proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "import time; time.sleep(60)",
                                                stdout=asyncio.subprocess.PIPE)
    with pytest.raises(asyncio.TimeoutError):
        await communicate(proc, 0.2)
    await asyncio.wait_for(proc.communicate(), 10)  # reads the closed pipe out, so nothing is left open
    assert proc.returncode is not None


async def test_a_failed_contact_search_is_tried_again(tmp_path) -> None:  # type: ignore[no-untyped-def]
    mom = [{"name": "Mom", "numbers": [{"number": "+17155550102", "label": "mobile"}]}]
    answers = [[], mom]

    class Driver:
        async def lookup(self, terms):  # type: ignore[no-untyped-def]
            return answers.pop(0)

    phone = Telephony(None, driver=Driver())
    assert await phone.phone_lookup(["mom"]) == []
    assert await phone.phone_lookup(["mom"]) == mom
    assert await phone.phone_lookup(["mom"]) == mom and answers == []  # a find is remembered


async def test_a_helper_program_starts_off_the_loop() -> None:
    """Starting one can take Windows a second; on the loop that stalled the voice (Nov 30)."""
    import threading

    from basil import presence

    seen: list[bool] = []
    real = presence.subprocess.run

    def run(*a, **kw):  # type: ignore[no-untyped-def]
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*a, **kw)

    presence.subprocess.run = run  # type: ignore[assignment]
    try:
        assert (await presence.output_of([sys.executable, "-c", "print('ok')"], 30)).strip() == b"ok"
    finally:
        presence.subprocess.run = real  # type: ignore[assignment]
    assert seen == [False]
