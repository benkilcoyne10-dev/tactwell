"""A local tool server that exits is started again on the next call, so its tools don't stay dead."""
import asyncio
import sys

from basil.integrations.mcp import StdioMCPClient

SERVER = r'''
import json, os, sys
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    params = msg.get("params") or {}
    if params.get("name") == "die":
        os._exit(1)
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"pid": os.getpid()}}), flush=True)
'''


def test_the_next_call_after_an_exit_starts_the_server_again():
    async def run():
        client = StdioMCPClient(sys.executable, ["-I", "-c", SERVER], timeout_s=20)
        try:
            await client.initialize()
            first = (await client.call_tool("ok", {}))["pid"]
            try:
                await client.call_tool("die", {})
            except Exception:  # the call that killed it fails and is not sent again
                pass
            else:
                raise AssertionError("the dying call should fail")
            await client.proc.wait()
            assert (await client.call_tool("ok", {}))["pid"] != first
        finally:
            await client.close()

    asyncio.run(run())
