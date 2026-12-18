"""A small MCP client for Home Assistant's MCP server (streamable HTTP, JSON-RPC 2.0).

Home Assistant's "Model Context Protocol Server" integration exposes the Assist
API as MCP tools. Basil lists them and registers each as ``ha_<name>`` in the tool
registry. Anything that could unlock or open goes through the same confirmation
gate as Basil's own lock and garage tools.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

import aiohttp

from ..security import PERSON_SOURCES
from ..skills.registry import Tool, ToolContext, ToolRegistry

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
SENSITIVE = re.compile(r"unlock|open|garage|cover|door|gate|lock|alarm|disarm|valve", re.IGNORECASE)
UNSAFE_WORDS = re.compile(r"unlock|open|disarm", re.IGNORECASE)
# Home Assistant's own services that only lock, close or arm, by their whole name: "lock_release_door" and
# "front_door_lock_toggle" have the word and open things
SAFE_SERVICE = re.compile(r"^(?:lock_lock|cover_close_cover(?:_tilt)?|alarm_control_panel_alarm_arm_(?:home|away|night|"
                          r"vacation|custom_bypass))$")
# the tools that only read, by name: a script exposed as "get_the_garage" is a write like any other
READS = re.compile(r"^(?:GetLiveContext|GetDateTime|HassGet(?:State|Weather|CurrentDate|CurrentTime)|"
                   r"HassClimateGetTemperature|todo_get_items|calendar_get_events)$")
# writes that can only touch lights, climate, media, lists and timers, whatever they're pointed at
HARMLESS_TOOLS = re.compile(r"^Hass(?:LightSet|ClimateSetTemperature|SetVolume(?:Relative)?|Media[A-Za-z]+|"
                            r"List(?:Add|Complete)Item|ShoppingList[A-Za-z]+|[A-Za-z]*Timer[A-Za-z]*|FanSetSpeed|"
                            r"Nevermind)$")
SWITCHERS = {"HassTurnOn", "HassTurnOff", "HassToggle", "HassSetPosition"}  # act on whatever the target is
HARMLESS_DOMAINS = {"light", "fan", "media_player"}
GATED_DOMAINS = {"lock", "cover", "alarm_control_panel", "valve"}
HARMLESS_NAME = re.compile(r"\b(?:lights?|lamps?|fan)\b", re.IGNORECASE)


def is_read(remote: str) -> bool:
    return bool(READS.match(remote))


def needs_confirmation(remote: str, args: dict[str, Any]) -> bool:
    """Whether an MCP call could unlock, open or disarm something, so the user has to confirm it.

    Home Assistant's Assist tools don't say what they do to a lock or a cover: ``HassTurnOff`` on a lock
    unlocks it, ``HassTurnOn`` on a garage door opens it, ``HassSetPosition`` can open a cover, and a deadbolt
    can be named anything. So a write runs unasked only when it can't reach the house's security: a tool that
    only locks, closes or arms, one that only touches lights, climate, media, lists or timers, or an on/off
    aimed at a light, fan or player by its domain or its name. Every other write asks (security review, SR1).
    """
    if is_read(remote):
        return False
    text = f"{remote} {json.dumps(args, default=str)}"
    given = args.get("domain") or []
    domains = {str(d).lower() for d in (given if isinstance(given, list) else [given])}
    if SENSITIVE.search(text):
        return not SAFE_SERVICE.match(remote) or bool(UNSAFE_WORDS.search(text))
    if domains & GATED_DOMAINS:
        return True
    if HARMLESS_TOOLS.match(remote):
        return False
    if remote in SWITCHERS:
        if domains:
            return not domains <= HARMLESS_DOMAINS
        return not HARMLESS_NAME.search(str(args.get("name") or ""))
    return True


class MCPError(RuntimeError):
    pass


class SessionExpired(MCPError):
    """The server no longer knows our session id (it restarted, or the session timed out)."""


TIMEOUT_S = 60.0  # one request; aiohttp's own default is five minutes


def parse_sse(text: str) -> list[dict[str, Any]]:
    """Return the JSON objects in the ``data:`` lines of an SSE body."""
    messages: list[dict[str, Any]] = []
    buffer: list[str] = []
    for line in text.splitlines() + [""]:
        if line.startswith("data:"):
            buffer.append(line[5:].strip())
        elif not line.strip() and buffer:
            try:
                messages.append(json.loads("\n".join(buffer)))
            except json.JSONDecodeError:
                log.warning("bad SSE data: %r", buffer)
            buffer = []
    return messages


class MCPClient:
    def __init__(self, url: str, token: str = "", session: aiohttp.ClientSession | None = None,
                 headers: dict[str, str] | None = None) -> None:
        self.url = url
        self.token = token
        self.extra_headers = dict(headers or {})
        self._session = session
        self._own = session is None
        self.session_id: str | None = None
        self._id = 0
        self.server_info: dict[str, Any] = {}

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._own = True
        return self._session

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL_VERSION}
        headers.update(self.extra_headers)
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        async with self.session.post(self.url, json=payload, headers=self._headers(),
                                     timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as resp:
            if resp.status == 404 and self.session_id and payload.get("method") != "initialize":
                raise SessionExpired("MCP session expired")
            if resp.headers.get("Mcp-Session-Id"):
                self.session_id = resp.headers["Mcp-Session-Id"]
            if resp.status == 202 or "id" not in payload:
                return None
            if resp.status >= 400:
                raise MCPError(f"MCP HTTP {resp.status}: {await resp.text()}")
            body = await resp.text()
            if resp.content_type == "text/event-stream":
                for message in parse_sse(body):
                    if message.get("id") == payload["id"]:
                        return message
                raise MCPError("no response for request in SSE stream")
            return json.loads(body)

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._id += 1
        try:
            message = await self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        except SessionExpired:  # the server refused it unrun, so sending it once more is safe
            self.session_id = None
            await self.initialize()
            self._id += 1
            message = await self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        if message is None:
            raise MCPError(f"no response to {method}")
        if "error" in message:
            raise MCPError(f"{method}: {message['error'].get('message', message['error'])}")
        return message.get("result")

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._post({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def initialize(self) -> dict[str, Any]:
        result = await self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "basil", "version": "1.0.0"},
        })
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
        return await self.request("tools/call", {"name": name, "arguments": arguments})

    async def close(self) -> None:
        if self._own and self._session is not None:
            await self._session.close()


def mcp_result_text(result: dict[str, Any]) -> str:
    parts = []
    for block in result.get("content", []):
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
        else:
            parts.append(json.dumps(block)[:500])
    if result.get("structuredContent") and not parts:
        parts.append(json.dumps(result["structuredContent"]))
    return "\n".join(parts) or "(no content)"


ConfirmHook = Callable[[str, dict[str, Any], ToolContext, Callable[[], Awaitable[Any]]], Awaitable[Any]]


async def register_mcp_tools(client: MCPClient, registry: ToolRegistry, prefix: str = "ha_",
                             confirm: ConfirmHook | None = None) -> list[str]:
    """Register every MCP tool. ``confirm`` gates calls that could unlock, open or disarm (``needs_confirmation``);
    without a ``confirm`` hook those calls are refused, never run."""
    names = []
    for spec in await client.list_tools():
        remote = spec["name"]
        name = re.sub(r"[^a-zA-Z0-9_]", "_", f"{prefix}{remote}")[:64]
        schema = spec.get("inputSchema") or {"type": "object", "properties": {}}
        schema.setdefault("type", "object")

        def make_handler(remote_name: str) -> Callable[[dict[str, Any], ToolContext], Awaitable[Any]]:
            async def handler(args: dict[str, Any], ctx: ToolContext) -> Any:
                async def run() -> str:
                    result = await client.call_tool(remote_name, args)
                    if result.get("isError"):
                        raise MCPError(mcp_result_text(result))
                    return mcp_result_text(result)

                if not is_read(remote_name) and ctx.source not in PERSON_SOURCES:
                    return {"status": "refused", "message": "Changing the house through Home Assistant takes the user's "
                                                            "own request."}
                if needs_confirmation(remote_name, args):
                    if confirm is None:
                        return {"status": "refused", "message": "That could unlock, open or disarm something, "
                                                                "and there's no confirmation gate to ask the user."}
                    return await confirm(remote_name, args, ctx, run)
                return await run()

            return handler

        registry.register(Tool(
            name=name,
            description=f"[Home Assistant MCP] {spec.get('description', remote)}",
            input_schema=schema,
            handler=make_handler(remote),
            category="home_assistant",
            origin="mcp",
            skill_callable=False,
            meta={"read_only": is_read(remote)},  # a write is held after outside content (brain/taint.py)
        ))
        names.append(name)
    return names
