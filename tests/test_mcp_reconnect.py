"""A remote MCP server that restarts, or isn't up yet at boot, comes back without restarting Basil."""
import asyncio
import json

from basil.hal.ha_mcp import MCPClient
from basil.integrations import mcp
from basil.skills.registry import ToolRegistry


class Reply:
    content_type = "application/json"

    def __init__(self, status, body=None, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def text(self):
        return json.dumps(self.body)


class Server:
    """Knows one session id at a time; ``restart()`` forgets it."""
    closed = False

    def __init__(self):
        self.sid, self.inits = None, 0

    def restart(self):
        self.sid = None

    def post(self, url, json, headers, timeout):
        assert timeout.total
        if json["method"] == "initialize":
            self.inits += 1
            self.sid = f"s{self.inits}"
            return Reply(200, {"id": json["id"], "result": {}}, {"Mcp-Session-Id": self.sid})
        if headers.get("Mcp-Session-Id") != self.sid:
            return Reply(404, "no such session")
        if "id" not in json:
            return Reply(202)
        return Reply(200, {"id": json["id"], "result": {"content": []}})


def test_an_expired_session_is_opened_again():
    server = Server()
    client = MCPClient("http://x", session=server)

    async def run():
        await client.initialize()
        server.restart()
        assert await client.call_tool("t", {}) == {"content": []}
        assert server.inits == 2

    asyncio.run(run())


def test_a_server_down_at_boot_is_tried_again(monkeypatch):
    monkeypatch.setattr(mcp, "RETRY_S", 0.01)
    tries = []

    class Client:
        server_info = {}

        async def initialize(self):
            tries.append(1)
            if len(tries) < 3:
                raise OSError("down")

        async def list_tools(self):
            return [{"name": "get_thing"}]

        async def close(self):
            pass

    registry = ToolRegistry()
    hub = mcp.MCPHub(registry, {"late": {"url": "http://x"}}, client_factory=lambda n, c: Client())

    async def run():
        status = await hub.start()
        assert not status["late"]["connected"]
        await asyncio.wait_for(hub._retry, 2)
        assert hub.status["late"]["connected"] and hub.status["late"]["read_tools"] == ["mcp_late_get_thing"]
        await hub.stop()

    asyncio.run(run())
