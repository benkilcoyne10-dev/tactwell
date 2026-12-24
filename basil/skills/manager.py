"""Self-writing skills: create, approve, hot-reload and run.

Life of a skill:
1. Basil calls ``create_new_skill``; the code is AST-checked and saved as
   ``<skills_dir>/<name>.py`` with status **pending**. It does not run.
2. You read the code in the HUD (or ``python -m basil skills show NAME``) and approve it
   in the HUD, with ``python -m basil skills approve NAME``, or by voice
   ("Basil, approve skill NAME", plus your PIN if one is set).
3. Approval stores the SHA-256 of the file. Only then is the skill registered as a
   tool, and its ``test_args`` run immediately in the sandbox.
4. Editing the file changes its hash, so it drops back to pending until re-approved.
   The folder is polled, so added, edited and deleted files hot-reload.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import pprint
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..events import EventBus
from .registry import Tool, ToolContext, ToolRegistry, obj_schema
from .safety import check_source
from .sandbox import SkillRuntimeError, run_sandboxed

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
APPROVALS_FILE = ".approvals.json"


@dataclass
class SkillInfo:
    name: str
    path: Path
    code: str
    sha256: str
    status: str  # approved | pending | invalid
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=lambda: obj_schema())
    uses_tools: list[str] = field(default_factory=list)
    test_args: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)
    approved_by: str | None = None
    approved_at: float | None = None

    def to_dict(self, include_code: bool = True) -> dict[str, Any]:
        data = {
            "name": self.name,
            "status": self.status,
            "description": self.description,
            "input_schema": self.input_schema,
            "uses_tools": self.uses_tools,
            "test_args": self.test_args,
            "errors": self.errors,
            "sha256": self.sha256,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "path": str(self.path),
        }
        if include_code:
            data["code"] = self.code
        return data


def render_skill_file(
    name: str,
    description: str,
    input_schema: dict[str, Any],
    uses_tools: list[str],
    test_args: dict[str, Any] | None,
    code: str,
) -> str:
    meta = {
        "name": name,
        "description": description,
        "input_schema": input_schema,
        "uses_tools": sorted(set(uses_tools)),
        "test_args": test_args or {},
    }
    header = (
        f"# Basil skill '{name}', written by Basil on {time.strftime('%Y-%m-%d %H:%M')}.\n"
        "# It runs only after you approve it, inside a restricted subprocess.\n"
    )
    return f"{header}SKILL = {pprint.pformat(meta, sort_dicts=True, width=100)}\n\n\n{code.strip()}\n"


class SkillManager:
    def __init__(
        self,
        skills_dir: Path,
        registry: ToolRegistry,
        bus: EventBus | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        self.dir = Path(skills_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.bus = bus
        self.timeout_s = timeout_s
        self.skills: dict[str, SkillInfo] = {}
        self._snapshot: dict[str, float] = {}
        self._watch_task: asyncio.Task[Any] | None = None
        self.running = 0  # skills running right now: The user's Confirm and approval routes refuse local calls meanwhile

    # ------------------------------------------------------------------ approvals
    @property
    def approvals_path(self) -> Path:
        return self.dir / APPROVALS_FILE

    def _load_approvals(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.approvals_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):  # ValueError covers bad JSON and bad encoding
            data = None
        if not isinstance(data, dict):
            log.error("%s can't be read: every skill counts as unapproved until it is fixed", self.approvals_path)
            return {}
        return data

    def _save_approvals(self, approvals: dict[str, dict[str, Any]]) -> None:
        # never saved over a file that can't be read (it would drop every other approval), and never half written
        if self.approvals_path.exists():
            try:
                json.loads(self.approvals_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeError) as exc:
                raise ValueError(f"{self.approvals_path.name} is damaged; fix or remove it first") from exc
        draft = self.approvals_path.with_name(self.approvals_path.name + ".tmp")
        draft.write_text(json.dumps(approvals, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(draft, self.approvals_path)

    # ------------------------------------------------------------------ loading
    def _file_snapshot(self) -> dict[str, float]:
        files = {str(p): p.stat().st_mtime for p in self.dir.glob("*.py")}
        if self.approvals_path.exists():
            files[str(self.approvals_path)] = self.approvals_path.stat().st_mtime
        return files

    def _read_skill(self, path: Path, approvals: dict[str, dict[str, Any]]) -> SkillInfo:
        code = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(code.encode()).hexdigest()
        report = check_source(code)
        meta = report.meta or {}
        name = meta.get("name") or path.stem
        if not isinstance(name, str):
            raise TypeError("SKILL name must be text")
        if not isinstance(meta.get("input_schema") or {}, dict):
            raise TypeError("SKILL input_schema must be a dictionary")  # a bad one would break every model call
        info = SkillInfo(
            name=name,
            path=path,
            code=code,
            sha256=digest,
            status="pending",
            description=str(meta.get("description", "")),
            input_schema=meta.get("input_schema") or obj_schema(),
            uses_tools=list(meta.get("uses_tools", [])),
            test_args=meta.get("test_args") or None,
            errors=list(report.errors),
        )
        if name != path.stem:
            info.errors.append(f"SKILL name '{name}' must match the file name '{path.stem}'")
        for tool_name in info.uses_tools:
            tool = self.registry.get(tool_name)
            if tool is not None and (not tool.skill_callable or tool.origin == "skill"):
                info.errors.append(f"skills may not call '{tool_name}'")
        if info.errors:
            info.status = "invalid"
            return info
        approval = approvals.get(name)
        if approval and approval.get("sha256") == digest:
            info.status = "approved"
            info.approved_by = approval.get("by")
            info.approved_at = approval.get("at")
        return info

    def scan(self) -> dict[str, SkillInfo]:
        """(Re)load every skill file; register approved ones, unregister the rest."""
        approvals = self._load_approvals()
        found: dict[str, SkillInfo] = {}
        for path in sorted(self.dir.glob("*.py")):
            try:
                info = self._read_skill(path, approvals)
            except Exception as exc:  # noqa: BLE001 - one bad file never stops the others, or Basil starting
                log.warning("could not read skill %s: %s", path, exc)
                info = SkillInfo(name=path.stem, path=path, code="", sha256="", status="invalid",
                                 errors=[f"can't be read: {type(exc).__name__}: {exc}"[:200]])
            found[info.name] = info
        previous = set(self.skills)
        self.skills = found
        for name in previous - set(found):
            tool = self.registry.get(name)
            if tool is not None and tool.origin == "skill":
                self.registry.unregister(name)
        for info in found.values():
            existing = self.registry.get(info.name)
            if info.status == "approved":
                if existing is not None and existing.origin != "skill":
                    info.status = "invalid"
                    info.errors.append(f"name clashes with built-in tool '{info.name}'")
                    continue
                self.registry.register(self._make_tool(info))
            elif existing is not None and existing.origin == "skill":
                self.registry.unregister(info.name)
        self._snapshot = self._file_snapshot()
        return found

    def check_for_changes(self, current: dict[str, float] | None = None) -> bool:
        """Hot reload: rescan if any skill file or the approvals file changed."""
        if (self._file_snapshot() if current is None else current) != self._snapshot:
            self.scan()
            return True
        return False

    async def watch(self, interval: float = 1.0) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                # the folder listing runs in a thread: a slow disk can hold the event loop for half a second
                current = await asyncio.to_thread(self._file_snapshot)
                if self.check_for_changes(current):
                    await self._emit("skills.reloaded", {"skills": self.list_dicts(False)})
            except Exception:  # noqa: BLE001
                log.exception("skill hot-reload failed")

    def start_watching(self, interval: float = 1.0) -> None:
        if self._watch_task is None:
            self._watch_task = asyncio.get_running_loop().create_task(self.watch(interval))

    async def stop(self) -> None:
        if self._watch_task:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except asyncio.CancelledError:
                pass
            self._watch_task = None

    # ------------------------------------------------------------------ running
    def _make_tool(self, info: SkillInfo) -> Tool:
        async def handler(args: dict[str, Any], ctx: ToolContext) -> Any:
            result = await self.run_skill(info.name, args, ctx)
            return {"result": result["result"], "logs": result["logs"]}

        return Tool(
            name=info.name,
            description=f"[self-written skill] {info.description}",
            input_schema=info.input_schema,
            handler=handler,
            category="skill",
            origin="skill",
            skill_callable=False,
            timeout_s=self.timeout_s + 5,
            meta={"uses_tools": list(info.uses_tools)},  # staff policy reads it: a skill is only as safe as its calls
        )

    async def run_skill(self, name: str, args: dict[str, Any], ctx: ToolContext | None = None) -> dict[str, Any]:
        info = self.skills.get(name)
        if info is None:
            raise KeyError(f"no skill named {name}")
        if info.status != "approved":
            raise PermissionError(f"skill '{name}' is {info.status}; it must be approved before it runs")
        # Re-hash right before running so a file edited since approval never runs.
        current = info.path.read_text(encoding="utf-8")
        if hashlib.sha256(current.encode()).hexdigest() != info.sha256:
            self.scan()
            raise PermissionError(f"skill '{name}' changed since it was approved; approve it again")
        sub_ctx = ToolContext(
            session=(ctx.session if ctx else "default"),
            source="skill",
            room=(ctx.room if ctx else None),
            turn_id=(ctx.turn_id if ctx else 0),
        )

        async def call_tool(tool: str, tool_args: dict[str, Any]) -> tuple[bool, str]:
            result = await self.registry.execute(tool, tool_args, sub_ctx)
            return (not result.is_error, result.content)

        self.running += 1
        try:
            outcome = await run_sandboxed(
                current, args, call_tool, info.uses_tools, timeout_s=self.timeout_s
            )
        finally:
            self.running -= 1
        await self._emit("skills.ran", {"name": name, "args": args, "result": outcome.result,
                                        "logs": outcome.logs, "tool_calls": outcome.tool_calls})
        return {"result": outcome.result, "logs": outcome.logs, "tool_calls": outcome.tool_calls}

    # ------------------------------------------------------------------ authoring
    async def create_skill(
        self,
        name: str,
        description: str,
        code: str,
        input_schema: dict[str, Any] | None = None,
        uses_tools: list[str] | None = None,
        test_args: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> SkillInfo:
        if not NAME_RE.match(name):
            raise ValueError("skill name must be snake_case, 3 to 41 characters, starting with a letter")
        existing_tool = self.registry.get(name)
        if existing_tool is not None and existing_tool.origin != "skill":
            raise ValueError(f"'{name}' is already a built-in tool")
        path = self.dir / f"{name}.py"
        if path.exists() and not overwrite:
            raise ValueError(f"a skill named '{name}' already exists; set overwrite to replace it")
        if re.search(r"^SKILL\s*=", code, flags=re.MULTILINE):
            raise ValueError("pass metadata as fields; the code must not define SKILL itself")
        uses = list(uses_tools or [])
        for tool_name in uses:
            tool = self.registry.get(tool_name)
            if tool is None:
                raise ValueError(f"unknown tool '{tool_name}' in uses_tools")
            if not tool.skill_callable or tool.origin == "skill":
                raise ValueError(f"skills may not call '{tool_name}'")
        schema = input_schema or obj_schema()
        if schema.get("type") != "object":
            raise ValueError("input_schema must be a JSON schema with type 'object'")
        source = render_skill_file(name, description, schema, uses, test_args, code)
        report = check_source(source)
        if not report.ok:
            raise ValueError("skill failed safety checks: " + "; ".join(report.errors))
        path.write_text(source, encoding="utf-8")
        self.scan()
        info = self.skills[name]
        await self._emit("skills.pending", {"skill": info.to_dict()})
        return info

    async def approve(self, name: str, approver: str = "hud", reviewed: str | None = None) -> dict[str, Any]:
        """``reviewed`` is the sha256 of the code the person read: a file that changed since is refused."""
        self.scan()
        info = self.skills.get(name)
        if info is None:
            raise KeyError(f"no skill named {name}")
        if info.status == "invalid":
            raise ValueError("this skill fails safety checks and cannot be approved: " + "; ".join(info.errors))
        if reviewed is not None and reviewed != info.sha256:
            raise ValueError(f"skill '{name}' changed since you read it; read the new code, then approve")
        approvals = self._load_approvals()
        approvals[name] = {"sha256": info.sha256, "by": approver, "at": time.time()}
        self._save_approvals(approvals)
        self.scan()
        info = self.skills[name]
        outcome: dict[str, Any] = {"skill": info.to_dict(False), "ran": False}
        if info.test_args is not None:
            try:
                result = await self.run_skill(name, dict(info.test_args))
                outcome.update(ran=True, result=result["result"], logs=result["logs"])
            except (SkillRuntimeError, PermissionError) as exc:
                outcome.update(ran=True, error=str(exc))
        await self._emit("skills.approved", outcome)
        return outcome

    async def revoke(self, name: str) -> None:
        approvals = self._load_approvals()
        approvals.pop(name, None)
        self._save_approvals(approvals)
        self.scan()
        await self._emit("skills.revoked", {"name": name})

    async def delete(self, name: str) -> bool:
        info = self.skills.get(name)
        if info is None:
            return False
        info.path.unlink(missing_ok=True)
        approvals = self._load_approvals()
        if approvals.pop(name, None) is not None:
            self._save_approvals(approvals)
        self.scan()
        await self._emit("skills.deleted", {"name": name})
        return True

    def list_dicts(self, include_code: bool = True) -> list[dict[str, Any]]:
        return [s.to_dict(include_code) for s in sorted(self.skills.values(), key=lambda s: s.name)]

    async def _emit(self, topic: str, data: dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish(topic, data)

    # ------------------------------------------------------------------ model tools
    def register_tools(self) -> None:
        manager = self

        async def create_new_skill(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
            info = await manager.create_skill(
                name=args["name"],
                description=args["description"],
                code=args["code"],
                input_schema=args.get("input_schema"),
                uses_tools=args.get("uses_tools"),
                test_args=args.get("test_args"),
                overwrite=bool(args.get("overwrite", False)),
            )
            return {
                "status": info.status,
                "name": info.name,
                "message": (
                    "Saved and safety-checked. It will NOT run until the user approves the code "
                    "(HUD Skills panel, 'python -m basil skills approve " + info.name + "', or by voice). "
                    "Once approved it runs with test_args right away. Tell the user it is waiting for approval."
                ),
            }

        async def list_skills(args: dict[str, Any], ctx: ToolContext) -> list[dict[str, Any]]:
            manager.check_for_changes()
            return manager.list_dicts(include_code=False)

        self.registry.register(Tool(
            name="create_new_skill",
            description=(
                "Write a new Python tool for something no existing tool can do. The code must define "
                "`def run(args, tools):` and return JSON-serialisable data. `args` matches input_schema. "
                "Call other Basil tools only through `tools.call('tool_name', **kwargs)` and list them in "
                "uses_tools. Allowed imports: math, json, re, datetime, time, statistics, random, itertools, "
                "functools, collections, string, textwrap, decimal, fractions, uuid, hashlib, base64, calendar, "
                "html, zoneinfo, operator, dataclasses, typing, enum, heapq, bisect, copy, urllib.parse. "
                "No file, network, os or subprocess access; no dunder or private attributes; no eval/exec/open/"
                "getattr. The skill is saved as pending and runs only after the user approves it."
            ),
            input_schema=obj_schema({
                "name": {"type": "string", "description": "snake_case tool name"},
                "description": {"type": "string", "description": "What the tool does, for future you."},
                "code": {"type": "string", "description": "Python source defining run(args, tools)."},
                "input_schema": {"type": "object", "description": "JSON schema (type object) for args."},
                "uses_tools": {"type": "array", "items": {"type": "string"}},
                "test_args": {"type": "object", "description": "Args to run with right after approval."},
                "overwrite": {"type": "boolean"},
            }, ["name", "description", "code"]),
            handler=create_new_skill,
            category="skills",
            skill_callable=False,
        ))
        self.registry.register(Tool(
            name="list_skills",
            description="List self-written skills with their status (approved, pending approval, invalid).",
            input_schema=obj_schema(),
            handler=list_skills,
            category="skills",
            skill_callable=False,
        ))
