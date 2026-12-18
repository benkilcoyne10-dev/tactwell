"""A model server in the test's own process for the faster first sound tests (BASIL_FAST_FIRST_SOUND): it plays an
Ollama with a Qwen3 model made with a 4,096-token context (the compact tier), keeps every chat request, and answers
each one with ``reply(body)``. No sockets."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

MODEL = "tactwell-fast"
_CTX = re.compile(r"^<context>.*?</context>\s*", re.S)


class _Resp:
    def __init__(self, status: int, payload: Any = None, lines: list[bytes] | None = None) -> None:
        self.status, self.payload, self.lines = status, payload, lines

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def json(self, content_type: Any = None) -> Any:
        return self.payload

    async def text(self) -> str:
        return json.dumps(self.payload)

    @property
    def content(self) -> Any:
        async def gen() -> Any:
            for line in self.lines or []:
                yield line
        return gen()


def said(messages: list[dict[str, Any]]) -> str:
    """The person's newest words in a request, without a context note."""
    for m in reversed(messages):
        if m.get("role") == "user" and (text := _CTX.sub("", str(m.get("content") or "")).strip()):
            return text
    return ""


class FakeOllama:
    def __init__(self, reply: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> None:
        self.reply = reply or (lambda body: {"role": "assistant", "content": "Okay."})
        self.chats: list[dict[str, Any]] = []
        self.on_line: Callable[[dict[str, Any]], None] | None = None  # called as each streamed line goes out

    def __call__(self) -> "FakeOllama":  # the engine's session_factory
        return self

    async def __aenter__(self) -> "FakeOllama":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def get(self, url: str, timeout: Any = None) -> _Resp:
        if url.endswith("/models"):
            return _Resp(200, {"data": [{"id": MODEL}]})
        if url.endswith("/api/tags"):
            return _Resp(200, {"models": [{"name": f"{MODEL}:latest", "size": 2.5e9,
                                           "details": {"parameter_size": "4.0B", "family": "qwen3"}}]})
        return _Resp(200, {"models": []})

    def delete(self, url: str, json: Any = None, timeout: Any = None) -> _Resp:
        return _Resp(404, {})

    def post(self, url: str, json: Any = None, timeout: Any = None) -> _Resp:
        body = json or {}
        if url.endswith("/api/show"):
            return _Resp(200, {"parameters": "num_ctx 4096", "capabilities": ["completion", "tools"],
                               "details": {"family": "qwen3", "parameter_size": "4.0B"}})
        if url.endswith("/api/generate"):
            return _Resp(200, {})
        reply = self.reply(body)
        self.chats.append({"body": body, "reply": reply})
        if not body.get("stream", True):
            return _Resp(200, {"message": reply, "done": True, "done_reason": "stop"})
        return _Streamed(self, reply)


class _Streamed(_Resp):
    def __init__(self, server: FakeOllama, reply: dict[str, Any]) -> None:
        lines = [{"message": {"role": "assistant", "content": w}, "done": False}
                 for w in re.findall(r"\S+\s*", reply.get("content") or "")]
        if reply.get("tool_calls"):
            lines.append({"message": {"role": "assistant", "content": "", "tool_calls": reply["tool_calls"]},
                          "done": False})
        lines.append({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"})
        super().__init__(200, None, [json.dumps(x).encode() + b"\n" for x in lines])
        self.server, self.raw = server, lines

    @property
    def content(self) -> Any:
        async def gen() -> Any:
            for line, raw in zip(self.lines or [], self.raw):
                if self.server.on_line is not None:
                    self.server.on_line(raw)
                yield line
        return gen()


def registry(names: tuple[str, ...] = ("set_light", "set_timer", "list_tasks", "add_task", "get_house_state",
                                        "set_reminder", "recall", "remember")) -> ToolRegistry:
    reg = ToolRegistry()

    async def run(a: dict[str, Any], c: ToolContext) -> Any:
        return {"ok": True}

    for name in names:
        reg.register(Tool(name, f"{name.replace('_', ' ')}: does that for the house or the day.", obj_schema(
            {"room": {"type": "string"}, "minutes": {"type": "integer"}, "title": {"type": "string"}}), run))
    return reg


def user(text: str, context: str = "") -> dict[str, Any]:
    blocks = [{"type": "text", "text": f"<context>\n{context}\n</context>"}] if context else []
    return {"role": "user", "content": [*blocks, {"type": "text", "text": text}]}
