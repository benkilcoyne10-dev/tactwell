"""Tool registry shared by built-in tools, self-written skills and MCP tools."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .schema import SchemaError, validate

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    session: str = "default"
    source: str = "chat"  # chat | voice | hud | autonomous | scheduler | skill
    room: str | None = None
    turn_id: int = 0
    user_text: str = ""  # the person's own words this turn; the unlock/open gate checks consent against it
    read_outside: tuple[str, ...] = ()  # the message itself carries other people's words (the briefing's mail)
    context_outside: bool = False  # this turn's context carries them too: calendar titles, senders (brain/taint.py)
    saw_outside: bool = False  # a tool or a web page has brought some in earlier this turn
    links: Any = None  # brain/linkguard.py: links in the reply after outside text must be ones it read


Handler = Callable[[dict[str, Any], ToolContext], Awaitable[Any]]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    category: str = "general"
    origin: str = "builtin"  # builtin | skill | mcp
    skill_callable: bool = True  # may a self-written skill call this tool?
    timeout_s: float = 60.0
    meta: dict[str, Any] = field(default_factory=dict)

    def api_dict(self, eager: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }
        if eager:
            data["eager_input_streaming"] = True
        return data

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "origin": self.origin,
            "input_schema": self.input_schema,
        }


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    data: Any = None


def obj_schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


def _serialize(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._listeners: list[Callable[[], Any]] = []

    def on_change(self, callback: Callable[[], Any]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        for callback in self._listeners:
            try:
                callback()
            except Exception:  # noqa: BLE001
                log.exception("registry listener failed")

    def register(self, tool: Tool, replace: bool = True) -> None:
        if not replace and tool.name in self._tools:
            raise ValueError(f"tool {tool.name} already registered")
        self._tools[tool.name] = tool
        self._changed()

    def add(
        self,
        name: str,
        description: str,
        schema: dict[str, Any],
        category: str = "general",
        **kwargs: Any,
    ) -> Callable[[Handler], Handler]:
        def decorator(fn: Handler) -> Handler:
            self.register(Tool(name, description, schema, fn, category=category, **kwargs))
            return fn

        return decorator

    def unregister(self, name: str) -> bool:
        removed = self._tools.pop(name, None) is not None
        if removed:
            self._changed()
        return removed

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def list(self, category: str | None = None) -> list[Tool]:
        tools = [self._tools[n] for n in sorted(self._tools)]
        return [t for t in tools if category is None or t.category == category]

    def api_tools(self, eager: bool = True) -> list[dict[str, Any]]:
        """Tool definitions sorted by name so the cached prompt prefix stays byte-stable."""
        return [t.api_dict(eager) for t in self.list()]

    async def execute(self, name: str, args: Any, ctx: ToolContext | None = None) -> ToolResult:
        ctx = ctx or ToolContext()
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(f"Unknown tool: {name}", is_error=True)
        if not isinstance(args, dict):
            return ToolResult(json.dumps({"INVALID_JSON": _serialize(args)}), is_error=True)
        try:
            validate(args, tool.input_schema)
        except SchemaError as exc:
            return ToolResult(
                json.dumps({"INVALID_INPUT": str(exc), "received": args}, default=str), is_error=True
            )
        try:
            value = await asyncio.wait_for(tool.handler(args, ctx), timeout=tool.timeout_s)
        except asyncio.TimeoutError:
            return ToolResult(f"Tool {name} timed out after {tool.timeout_s:.0f}s", is_error=True)
        except Exception as exc:  # noqa: BLE001 - errors go back to the model as tool errors
            log.exception("tool %s failed", name)
            return ToolResult(f"{type(exc).__name__}: {exc}", is_error=True)
        return ToolResult(_serialize(value), data=value)
