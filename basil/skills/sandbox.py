"""Run skill code in a separate, restricted Python process with a hard timeout."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import procpipe

CHILD = Path(__file__).with_name("_child.py")

ToolCaller = Callable[[str, dict[str, Any]], Awaitable[tuple[bool, str]]]


class SkillRuntimeError(RuntimeError):
    pass


@dataclass
class SandboxResult:
    result: Any
    logs: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


def _minimal_env() -> dict[str, str]:
    """No API keys, tokens or passwords reach a skill process."""
    keep = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG", "TZ"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def run_sandboxed(
    code: str,
    args: dict[str, Any],
    call_tool: ToolCaller,
    allowed_tools: list[str],
    timeout_s: float = 10.0,
    max_tool_calls: int = 50,
) -> SandboxResult:
    # Windows can still hold the folder for a moment after the child exits; a leftover temp dir is
    # harmless, a skill run failing on its cleanup is not.
    with tempfile.TemporaryDirectory(prefix="basil-skill-", ignore_cleanup_errors=True) as workdir:
        proc = await procpipe.spawn(
            [sys.executable, "-I", str(CHILD)],
            stderr=subprocess.PIPE,
            cwd=workdir,
            env=_minimal_env(),
            limit=4 * 1024 * 1024,
        )
        assert proc.stdin and proc.stdout
        tool_calls: list[dict[str, Any]] = []

        async def converse() -> SandboxResult:
            init = {"code": code, "args": args, "allowed": allowed_tools}
            proc.stdin.write((json.dumps(init) + "\n").encode())
            await proc.stdin.drain()
            while True:
                line = await proc.stdout.readline()
                if not line:
                    stderr = (await proc.stderr.read()).decode(errors="replace") if proc.stderr else ""
                    raise SkillRuntimeError(f"skill process exited unexpectedly. {stderr[-500:]}")
                message = json.loads(line)
                kind = message.get("type")
                if kind == "call":
                    if len(tool_calls) >= max_tool_calls:
                        ok, content = False, f"skill exceeded {max_tool_calls} tool calls"
                    elif message.get("tool") not in allowed_tools:
                        ok, content = False, "tool not allowed for this skill"
                    else:
                        ok, content = await call_tool(message["tool"], message.get("args") or {})
                    tool_calls.append({"tool": message.get("tool"), "args": message.get("args"), "ok": ok})
                    reply = {"type": "result", "id": message.get("id"), "ok": ok, "content": content}
                    proc.stdin.write((json.dumps(reply) + "\n").encode())
                    await proc.stdin.drain()
                elif kind == "done":
                    return SandboxResult(message.get("result"), message.get("logs", []), tool_calls)
                elif kind == "error":
                    raise SkillRuntimeError(message.get("error", "skill failed"))

        try:
            return await asyncio.wait_for(converse(), timeout=timeout_s)
        except asyncio.TimeoutError as exc:
            raise SkillRuntimeError(f"skill timed out after {timeout_s:.0f}s") from exc
        finally:
            if proc.returncode is None:
                proc.kill()
            # Not wait(): that leaves the pipes open for the garbage collector, after the loop is gone.
            await proc.communicate()
