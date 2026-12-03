"""The MCP client: config loading, read/write classification, the stdio transport and the write gate."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from basil.hal.ha_mcp import MCPError
from basil.integrations.mcp import MCPHub, StdioMCPClient, expand_env, is_read_only, load_mcp_config
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import Recorder

FAKE_SERVER = r'''
import json, sys
TOOLS = [{"name": "read_note", "description": "Read a note", "inputSchema": {"type": "object",
          "properties": {"name": {"type": "string"}}}},
         {"name": "write_note", "description": "Write a note"}]
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    method, params = msg["method"], msg.get("params", {})
    if method == "initialize":
        result = {"protocolVersion": params["protocolVersion"], "serverInfo": {"name": "notes", "version": "1"}}
    elif method == "tools/list":
        if params.get("cursor"):
            result = {"tools": TOOLS[1:]}
        else:
            result = {"tools": TOOLS[:1], "nextCursor": "page2"}
    elif method == "tools/call":
        if params["name"] == "boom":
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -1, "message": "no such tool"}}))
            sys.stdout.flush()
            continue
        if params["name"] == "die":
            sys.stderr.write("fatal: dying now\n"); sys.stderr.flush(); sys.exit(3)
        result = {"content": [{"type": "text", "text": "note: " + params["arguments"].get("name", "?")}]}
    else:
        result = {}
    print("not json")
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}))
    sys.stdout.flush()
'''


def test_expand_env_and_config(tmp_path: Path) -> None:
    env = {"TOKEN": "abc"}
    assert expand_env({"a": ["Bearer ${TOKEN}", 3], "b": "${MISSING}x"}, env) == {"a": ["Bearer abc", 3], "b": "x"}
    assert load_mcp_config(tmp_path / "none.json") == {}
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {
        "drive": {"url": "https://example.invalid/mcp", "headers": {"Authorization": "Bearer ${TOKEN}"}},
        "files": {"command": "npx", "args": ["server"], "writes": "approval"},
        "old": {"command": "x", "disabled": True}}}))
    config = load_mcp_config(path, env)
    assert set(config) == {"drive", "files"} and config["drive"]["headers"]["Authorization"] == "Bearer abc"
    for bad in ({"mcpServers": []}, {"mcpServers": {"bad name!": {"url": "x"}}}, {"servers": {"x": {}}},
                {"servers": {"x": {"url": "u", "writes": "always"}}}):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            load_mcp_config(path, env)


@pytest.mark.parametrize("spec,read", [
    ({"name": "search_threads"}, True), ({"name": "get_event"}, True), ({"name": "list-files"}, True),
    ({"name": "send_message"}, False), ({"name": "create_event"}, False), ({"name": "get_and_delete"}, False),
    ({"name": "frobnicate"}, False), ({"name": "send_x", "annotations": {"readOnlyHint": True}}, True),
    ({"name": "get_x", "annotations": {"readOnlyHint": False}}, False),
    ({"name": "list_x", "annotations": {"destructiveHint": True}}, False),
])
def test_is_read_only(spec: dict[str, Any], read: bool) -> None:
    assert is_read_only(spec) is read


async def test_stdio_client_round_trip(tmp_path: Path) -> None:
    script = tmp_path / "server.py"
    script.write_text(FAKE_SERVER)
    client = StdioMCPClient(sys.executable, ["-I", str(script)], timeout_s=10)
    with pytest.raises(MCPError):
        await client.request("tools/list")  # not started yet
    info = await client.initialize()
    assert info["serverInfo"]["name"] == "notes"
    assert [t["name"] for t in await client.list_tools()] == ["read_note", "write_note"]
    result = await client.call_tool("read_note", {"name": "groceries"})
    assert result["content"][0]["text"] == "note: groceries"
    with pytest.raises(MCPError, match="no such tool"):
        await client.call_tool("boom", {})
    with pytest.raises(MCPError, match="exited"):
        await client.call_tool("die", {})
    await client.close()
    await client.close()  # closing twice is fine


async def test_a_server_gets_no_keys_it_was_not_given(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Security review, SR22: every value in .env was handed to every MCP server."""
    script = tmp_path / "env_server.py"
    script.write_text(
        "import json, os, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' in msg:\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {'env': sorted(os.environ)}}), flush=True)\n")
    for name in ("ANTHROPIC_API_KEY", "BASIL_API_TOKEN", "HA_TOKEN"):
        monkeypatch.setenv(name, "fake-value-not-for-children")
    client = StdioMCPClient(sys.executable, ["-I", str(script)], env={"NOTES_TOKEN": "fake-declared"}, timeout_s=10)
    await client.start()
    try:
        seen = set((await client.request("env"))["env"])
    finally:
        await client.close()
    assert "NOTES_TOKEN" in seen and "PATH" in {n.upper() for n in seen}
    assert not seen & {"ANTHROPIC_API_KEY", "BASIL_API_TOKEN", "HA_TOKEN"}


class FakeClient:
    def __init__(self, tools: list[dict[str, Any]], fail: bool = False) -> None:
        self.tools = tools
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.server_info = {"serverInfo": {"name": "fake"}}
        self.closed = False

    async def initialize(self) -> dict[str, Any]:
        if self.fail:
            raise ConnectionError("refused")
        return self.server_info

    async def list_tools(self) -> list[dict[str, Any]]:
        return self.tools

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, args))
        if name == "get_broken":
            return {"isError": True, "content": [{"type": "text", "text": "quota exceeded"}]}
        return {"content": [{"type": "text", "text": f"{name} ok"}]}

    async def close(self) -> None:
        if self.tools and self.tools[0]["name"] == "explode_on_close":
            raise RuntimeError("bad close")
        self.closed = True


async def test_a_server_that_fails_to_start_is_closed(bus) -> None:  # type: ignore[no-untyped-def]
    client = FakeClient([], fail=True)
    await MCPHub(ToolRegistry(), {"x": {"url": "u"}}, bus=bus, client_factory=lambda n, c: client).start()
    assert client.closed


async def test_hub_registers_reads_gates_writes_and_survives_bad_servers(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "mcp.status")
    gmail = FakeClient([{"name": "search_threads", "description": "Search mail"}, {"name": "send_message"},
                        {"name": "get_broken"}, {"name": "label.thread"}, {"name": "frobnicate"},
                        {"name": "hidden_list", "description": "denied"}])
    files = FakeClient([{"name": "write_file", "inputSchema": {"properties": {"path": {"type": "string"}}}}])
    clients = {"gmail": gmail, "files": files, "down": FakeClient([], fail=True)}
    gated: list[tuple[str, str, dict[str, Any]]] = []

    async def gate(server: str, remote: str, args: dict[str, Any], ctx: ToolContext, run: Any) -> Any:
        gated.append((server, remote, args))
        return {"status": "pending_confirmation", "ran": await run()}

    reg = ToolRegistry()
    hub = MCPHub(reg, {"gmail": {"url": "https://x.invalid", "allow": ["frobnicate"], "deny": ["hidden_list"]},
                       "files": {"command": "npx", "writes": "approval"}, "down": {"url": "https://y.invalid"}},
                 gate=gate, client_factory=lambda name, cfg: clients[name], bus=bus)
    status = await hub.start()
    assert status["gmail"]["read_tools"] == ["mcp_gmail_search_threads", "mcp_gmail_get_broken", "mcp_gmail_frobnicate"]
    assert status["gmail"]["skipped_writes"] == ["send_message", "label.thread"] and status["gmail"]["write_tools"] == []
    assert status["files"]["write_tools"] == ["mcp_files_write_file"] and status["files"]["transport"] == "stdio"
    assert status["down"]["connected"] is False and "refused" in status["down"]["error"]
    assert len(rec.of("mcp.status")[0]["servers"]) == 3 and len(hub.servers()) == 3
    tool = reg.get("mcp_files_write_file")
    assert tool.input_schema["type"] == "object" and "WRITE" in tool.description and not tool.skill_callable

    user, auto = ToolContext(source="chat"), ToolContext(source="autonomous")
    read = await reg.execute("mcp_gmail_search_threads", {"q": "x"}, auto)
    assert read.content == "search_threads ok"
    broken = await reg.execute("mcp_gmail_get_broken", {}, user)
    assert broken.is_error and "quota exceeded" in broken.content
    refused = await reg.execute("mcp_files_write_file", {"path": "a"}, auto)
    assert refused.data["status"] == "refused" and files.calls == []
    ok = await reg.execute("mcp_files_write_file", {"path": "a"}, user)
    assert ok.data == {"status": "pending_confirmation", "ran": "write_file ok"} and gated == [("files", "write_file", {"path": "a"})]

    ungated = MCPHub(ToolRegistry(), {"files": {"command": "x", "writes": "approval"}},
                     client_factory=lambda n, c: FakeClient([{"name": "write_file"}]))
    await ungated.start()
    res = await ungated.registry.execute("mcp_files_write_file", {}, user)
    assert res.data["reason"].startswith("no confirmation gate")

    await hub.stop()
    assert gmail.closed and files.closed and not [t for t in reg.list() if t.category == "mcp"] and hub.clients == {}
    bad = MCPHub(ToolRegistry(), {"x": {"url": "u"}}, client_factory=lambda n, c: FakeClient([{"name": "explode_on_close"}]))
    await bad.start()
    await bad.stop()  # a failing close is logged, not raised


def test_default_client_choice() -> None:
    assert type(MCPHub._default_client("a", {"url": "https://x.invalid"})).__name__ == "MCPClient"
    stdio = MCPHub._default_client("b", {"command": "npx", "args": ["s"], "env": {"A": "1"}})
    assert isinstance(stdio, StdioMCPClient) and stdio.args == ["s"] and stdio.env == {"A": "1"}
