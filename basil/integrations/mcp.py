"""Use the same MCP servers Claude does (Gmail, Calendar, Drive, GitHub, a filesystem server...).

Servers are listed in a local ``config/mcp.json`` in the same shape Claude Desktop uses::

    {
      "mcpServers": {
        "drive":  {"url": "https://example.invalid/mcp", "headers": {"Authorization": "Bearer ${DRIVE_MCP_TOKEN}"}},
        "files":  {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/you/Notes"],
                   "writes": "approval"}
      }
    }

Every server is **read-only by default**: only tools that declare ``readOnlyHint`` or are
named like reads (get, list, search, read, ...) are registered. Set ``"writes": "approval"``
on a server to also register its write tools; each write call then becomes a pending
action the user has to confirm, exactly like unlocking a door. ``allow`` and ``deny`` lists
of remote tool names override the classification: ``allow`` marks a tool as a safe read,
``deny`` hides it. ``${VAR}`` is replaced from the
environment so tokens stay in ``.env``, not in the JSON.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import procpipe
from ..claude_runner import clean_env
from ..hal.ha_mcp import PROTOCOL_VERSION, MCPClient, MCPError, mcp_result_text
from ..skills.registry import Tool, ToolContext, ToolRegistry

log = logging.getLogger(__name__)

READ_NAME = re.compile(
    r"(^|[_.\-])(get|list|search|read|fetch|find|query|lookup|describe|view|show|download|suggest|resolve|count|"
    r"check|status|preview|export)([_.\-]|$)", re.IGNORECASE)
WRITE_NAME = re.compile(
    r"(^|[_.\-])(send|create|update|delete|remove|trash|move|write|edit|post|reply|forward|share|upload|insert|"
    r"set|add|patch|put|archive|label|mark|merge|cancel|pay|place|exercise|approve|respond|copy|rename|schedule)"
    r"([_.\-]|$)", re.IGNORECASE)
ENV_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")
LINE_LIMIT = 16 * 1024 * 1024  # the longest reply one MCP message may be
# Hard rule: Basil never trades or moves money, not even with the user's yes,
# so any tool that acts on orders, trades or funds is never registered: not with "writes": "approval", not when
# it's on the allow list, and not when its server claims readOnlyHint. Reads that *start* with a read verb
# (get_equity_orders, preview_crypto_order, get_pnl_trade_history) stay, so Basil can still summarize numbers.
MONEY_WORDS = {"order", "orders", "trade", "trades", "trading", "buy", "sell", "swap", "exercise", "transfer",
               "transfers", "withdraw", "withdrawal", "deposit", "wire", "payout", "payment", "payments", "pay",
               "invest", "investment", "margin", "rebalance"}
READ_VERBS = {"get", "list", "search", "read", "fetch", "find", "query", "lookup", "describe", "view", "show",
              "preview", "count", "check", "status", "export"}


def _tokens(name: str) -> list[str]:
    parts = re.split(r"[_.\-\s]+|(?<=[a-z0-9])(?=[A-Z])", name)
    return [p.lower() for p in parts if p]


def moves_money(spec: dict[str, Any]) -> bool:
    """True for a tool that would place, change or cancel a trade or move money. These never register."""
    tokens = _tokens(str(spec.get("name", "")))
    if not tokens or tokens[0] in READ_VERBS:
        return False
    return any(t in MONEY_WORDS for t in tokens)
USER_SOURCES = {"chat", "voice", "hud", "cli", "user"}


def expand_env(value: Any, env: dict[str, str] | None = None) -> Any:
    env = os.environ if env is None else env
    if isinstance(value, str):
        return ENV_VAR.sub(lambda m: env.get(m.group(1), ""), value)
    if isinstance(value, list):
        return [expand_env(v, env) for v in value]
    if isinstance(value, dict):
        return {k: expand_env(v, env) for k, v in value.items()}
    return value


def load_mcp_config(path: str | Path, env: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    file = Path(path)
    if not file.is_file():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))
    servers = data.get("mcpServers", data.get("servers", {}))
    if not isinstance(servers, dict):
        raise ValueError(f"{file}: mcpServers must be an object")
    out = {}
    for name, cfg in servers.items():
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,32}", name):
            raise ValueError(f"{file}: server name '{name}' must be letters, digits, - or _")
        if cfg.get("disabled"):
            continue
        cfg = expand_env(cfg, env)
        if "url" not in cfg and "command" not in cfg:
            raise ValueError(f"{file}: server '{name}' needs a url or a command")
        if cfg.get("writes", "off") not in ("off", "approval"):
            raise ValueError(f"{file}: server '{name}' writes must be 'off' or 'approval'")
        out[name] = cfg
    return out


def is_read_only(spec: dict[str, Any]) -> bool:
    """Classify a remote tool. Declared hints win; otherwise go by its name; unknown counts as a write."""
    hints = spec.get("annotations") or {}
    if hints.get("readOnlyHint") is True:
        return True
    if hints.get("readOnlyHint") is False or hints.get("destructiveHint") is True:
        return False
    name = spec.get("name", "")
    if WRITE_NAME.search(name):
        return False
    return bool(READ_NAME.search(name))


CONNECT_S = 30.0  # a server gets this long to say hello and list its tools
RETRY_S = 60.0


class StdioMCPClient:
    """MCP over stdio: newline-delimited JSON-RPC to a local subprocess."""

    def __init__(self, command: str, args: list[str] | None = None, env: dict[str, str] | None = None,
                 cwd: str | None = None, timeout_s: float = 60.0) -> None:
        self.command = command
        self.args = list(args or [])
        self.env = env or {}
        self.cwd = cwd
        self.timeout_s = timeout_s
        self.proc: procpipe.PipedProcess | None = None
        self._id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader: asyncio.Task[Any] | None = None
        self._stderr: asyncio.Task[Any] | None = None
        self._write_lock = asyncio.Lock()
        self._revive_lock = asyncio.Lock()
        self.server_info: dict[str, Any] = {}
        self.stderr_tail: list[str] = []

    async def start(self) -> None:
        self.proc = await procpipe.spawn(
            [self.command, *self.args], stderr=subprocess.PIPE, cwd=self.cwd,
            # the Windows basics plus what the server's config declares: never Basil's keys (security review, SR22)
            env={**clean_env(), **self.env},
            limit=LINE_LIMIT)  # asyncio's 64 KiB default ends the read loop on one long reply
        self._reader = asyncio.get_running_loop().create_task(self._read_loop())
        self._stderr = asyncio.get_running_loop().create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        while line := await self.proc.stderr.readline():
            self.stderr_tail = (self.stderr_tail + [line.decode(errors="replace").rstrip()])[-20:]

    async def _read_loop(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            while line := await self.proc.stdout.readline():
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                future = self._pending.pop(message.get("id"), None) if "id" in message else None
                if future is not None and not future.done():
                    future.set_result(message)
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(MCPError("MCP server exited: " + " | ".join(self.stderr_tail[-3:])))
            self._pending.clear()

    async def _send(self, payload: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError("MCP server is not running")
        async with self._write_lock:
            self.proc.stdin.write((json.dumps(payload) + "\n").encode())
            await self.proc.stdin.drain()

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._id += 1
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[self._id] = future
        number = self._id  # another request moves self._id while this one waits
        try:
            await self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}})
            message = await asyncio.wait_for(future, self.timeout_s)
        finally:
            self._pending.pop(number, None)
        if "error" in message:
            raise MCPError(f"{method}: {message['error'].get('message', message['error'])}")
        return message.get("result")

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def initialize(self) -> dict[str, Any]:
        if self.proc is None:
            await self.start()
        result = await self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                                   "clientInfo": {"name": "basil", "version": "1.0.0"}})
        self.server_info = result or {}
        await self.notify("notifications/initialized")
        return self.server_info

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        while True:
            result = await self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools", []))
            cursor = result.get("nextCursor")
            if not cursor:
                return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with self._revive_lock:  # a server that exited is started again; a failed call is never re-sent
            if self.proc is not None and (self.proc.returncode is not None or (self._reader and self._reader.done())):
                await self.close()
                self.proc = None
                await self.initialize()
        return await self.request("tools/call", {"name": name, "arguments": arguments})

    async def close(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            if self.proc.stdin:
                self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 3)
            except asyncio.TimeoutError:
                self.proc.kill()
                await self.proc.wait()
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)


GateFn = Callable[[str, str, dict[str, Any], ToolContext, Callable[[], Awaitable[Any]]], Awaitable[Any]]


class MCPHub:
    def __init__(self, registry: ToolRegistry, config: dict[str, dict[str, Any]], gate: GateFn | None = None,
                 client_factory: Callable[[str, dict[str, Any]], Any] | None = None, bus: Any = None) -> None:
        self.registry = registry
        self.config = config
        self.gate = gate
        self.client_factory = client_factory or self._default_client
        self.bus = bus
        self.clients: dict[str, Any] = {}
        self.status: dict[str, dict[str, Any]] = {}
        self._retry: asyncio.Task[None] | None = None

    @staticmethod
    def _default_client(name: str, cfg: dict[str, Any]) -> Any:
        if "url" in cfg:
            return MCPClient(cfg["url"], cfg.get("token", ""), headers=cfg.get("headers"))
        return StdioMCPClient(cfg["command"], cfg.get("args"), cfg.get("env"), cfg.get("cwd"))

    async def start(self) -> dict[str, dict[str, Any]]:
        for name, cfg in self.config.items():
            try:
                await self._connect(name, cfg)
            except Exception as exc:  # noqa: BLE001 - one bad server must not stop Basil
                from ..redact import redact

                log.warning("MCP server %s failed: %s", name, exc)
                # the status goes to every screen, read-only tickets included, and the error can quote the server's
                # address with a ${TOKEN} from .env already filled in
                self.status[name] = {"name": name, "connected": False, "error": redact(f"{type(exc).__name__}: {exc}"),
                                     "read_tools": [], "write_tools": [], "skipped_writes": [], "blocked_money": [],
                                     "writes": cfg.get("writes", "off"),
                                     "transport": "http" if "url" in cfg else "stdio"}
        await self._publish()
        if any(not s["connected"] for s in self.status.values()):
            self._retry = asyncio.get_running_loop().create_task(self._retry_failed(), name="mcp-retry")
        return self.status

    async def _publish(self) -> None:
        if self.bus is not None:
            await self.bus.publish("mcp.status", {"servers": list(self.status.values())})

    async def _retry_failed(self) -> None:
        """A server that wasn't up when Basil started is tried again: after a minute, then less often, up to hourly."""
        delay = RETRY_S
        while failed := [n for n, s in self.status.items() if not s["connected"]]:
            await asyncio.sleep(delay)
            delay = min(delay * 2, 3600.0)
            for name in failed:
                try:
                    await self._connect(name, self.config[name])
                except Exception as exc:  # noqa: BLE001
                    log.info("MCP server %s still failing: %s", name, exc)
                else:
                    await self._publish()

    async def _connect(self, name: str, cfg: dict[str, Any]) -> None:
        client = self.client_factory(name, cfg)
        async def hello() -> list[dict[str, Any]]:
            await client.initialize()
            return await client.list_tools()

        try:
            specs = await asyncio.wait_for(hello(), CONNECT_S)
        except BaseException:  # a server that didn't start is closed, never left running (it holds its settings)
            with contextlib.suppress(Exception):
                await client.close()
            raise
        self.clients[name] = client
        allow = set(cfg.get("allow", []))
        deny = set(cfg.get("deny", []))
        writes = cfg.get("writes", "off")
        reads, gated, skipped, money = [], [], [], []
        for spec in specs:
            remote = spec["name"]
            if remote in deny:
                continue
            if moves_money(spec):  # never: trading and moving money stay with the user, whatever the config says
                money.append(remote)
                continue
            read_only = remote in allow or is_read_only(spec)
            if not read_only and writes != "approval":
                skipped.append(remote)
                continue
            local = re.sub(r"[^a-zA-Z0-9_]", "_", f"mcp_{name}_{remote}")[:64]
            schema = dict(spec.get("inputSchema") or {"type": "object", "properties": {}})
            schema.setdefault("type", "object")
            self.registry.register(Tool(
                name=local,
                description=(f"[{name} via MCP{'' if read_only else ', WRITE: needs the user to confirm'}] "
                             f"{spec.get('description', remote)}")[:1024],
                input_schema=schema,
                handler=self._handler(name, client, remote, read_only),
                category="mcp",
                origin="mcp",
                skill_callable=read_only,
                meta={"server": name, "remote": remote, "read_only": read_only},
            ))
            (reads if read_only else gated).append(local)
        self.status[name] = {"name": name, "connected": True, "error": None, "read_tools": reads,
                             "write_tools": gated, "skipped_writes": skipped, "blocked_money": money, "writes": writes,
                             "transport": "http" if "url" in cfg else "stdio",
                             "server": getattr(client, "server_info", {}).get("serverInfo", {})}

    def _handler(self, server: str, client: Any, remote: str, read_only: bool) -> Callable[..., Awaitable[Any]]:
        async def run_remote(args: dict[str, Any]) -> str:
            result = await client.call_tool(remote, args)
            if result.get("isError"):
                raise MCPError(mcp_result_text(result))
            return mcp_result_text(result)

        async def handler(args: dict[str, Any], ctx: ToolContext) -> Any:
            if read_only:
                return await run_remote(args)
            if ctx.source not in USER_SOURCES:
                return {"status": "refused", "reason": "writes through MCP only happen on the user's own request"}
            if self.gate is None:
                return {"status": "refused", "reason": "no confirmation gate is configured for MCP writes"}
            return await self.gate(server, remote, args, ctx, lambda: run_remote(args))

        return handler

    def servers(self) -> list[dict[str, Any]]:
        return list(self.status.values())

    async def stop(self) -> None:
        if self._retry is not None:
            self._retry.cancel()
            await asyncio.gather(self._retry, return_exceptions=True)
            self._retry = None
        for name, client in list(self.clients.items()):
            try:
                await client.close()
            except Exception:  # noqa: BLE001
                log.exception("closing MCP server %s failed", name)
        for tool in [t for t in self.registry.list() if t.category == "mcp"]:
            self.registry.unregister(tool.name)
        self.clients.clear()
