"""Local files and notes, sandboxed to one workspace folder (``BASIL_WORKSPACE_DIR``)."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from ..atomic import write_text
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

MAX_READ = 1_000_000
CATEGORIES = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".svg"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Video": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    "Archives": {".zip", ".tar", ".gz", ".7z", ".rar"},
    "Code": {".py", ".js", ".ts", ".tsx", ".json", ".html", ".css", ".sh", ".ps1", ".yaml", ".yml", ".toml"},
    "Fitness": {".fit", ".gpx", ".tcx"},
}


class Workspace:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, rel: str = "") -> Path:
        rel = (rel or "").strip().replace("\\", "/")
        if rel.startswith("~") or re.match(r"^[a-zA-Z]:", rel):
            raise PermissionError("paths must be inside the Basil workspace")
        candidate = (self.root / rel.lstrip("/")).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise PermissionError("paths must be inside the Basil workspace")
        return candidate

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix() or "."

    def inside(self, path: Path) -> bool:
        """A listed or searched entry that really is in the workspace: a link inside it that points elsewhere on the
        PC (a symlink, or a junction on Windows) is skipped, never read or described."""
        try:
            real = path.resolve()
        except (OSError, RuntimeError):
            return False
        return real == self.root or self.root in real.parents

    def list(self, rel: str = "", recursive: bool = False, limit: int = 500) -> list[dict[str, Any]]:
        base = self.path(rel)
        if not base.exists():
            raise FileNotFoundError(f"{rel or '.'} does not exist")
        items = base.rglob("*") if recursive else base.iterdir()
        out = []
        for item in sorted(items):
            if item.name.startswith(".") or not self.inside(item):
                continue
            stat = item.stat()
            out.append({"path": self.rel(item), "type": "dir" if item.is_dir() else "file",
                        "size": stat.st_size if item.is_file() else None,
                        "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))})
            if len(out) >= limit:
                break
        return out

    def read(self, rel: str, max_chars: int = 20000) -> dict[str, Any]:
        path = self.path(rel)
        if not path.is_file():
            raise FileNotFoundError(f"{rel} is not a file")
        if path.stat().st_size > MAX_READ:
            raise ValueError("file is over 1 MB; ask for a smaller one")
        text = path.read_bytes().decode("utf-8", errors="replace")
        return {"path": self.rel(path), "content": text[:max_chars], "truncated": len(text) > max_chars,
                "chars": len(text)}

    def write(self, rel: str, content: str, overwrite: bool = False) -> dict[str, Any]:
        path = self.path(rel)
        if path.exists() and not overwrite:
            raise FileExistsError(f"{rel} exists; set overwrite to replace it")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, content, newline="")  # store exactly what was given, on every OS
        return {"path": self.rel(path), "chars": len(content)}

    def append(self, rel: str, content: str) -> dict[str, Any]:
        path = self.path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="") as handle:
            if path.stat().st_size and not content.startswith("\n"):
                handle.write("\n")
            handle.write(content)
        return {"path": self.rel(path), "size": path.stat().st_size}

    def move(self, src: str, dst: str) -> dict[str, Any]:
        source, target = self.path(src), self.path(dst)
        if not source.exists():
            raise FileNotFoundError(f"{src} does not exist")
        if target.is_dir():
            target = target / source.name
        if target.exists():
            raise FileExistsError(f"{self.rel(target)} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        return {"from": src, "to": self.rel(target)}

    def search(self, query: str, rel: str = "", limit: int = 50) -> list[dict[str, Any]]:
        needle = query.lower()
        hits = []
        for path in sorted(self.path(rel).rglob("*")):
            if not path.is_file() or path.name.startswith(".") or not self.inside(path):
                continue
            entry: dict[str, Any] | None = None
            if needle in path.name.lower():
                entry = {"path": self.rel(path), "match": "name"}
            elif path.stat().st_size <= MAX_READ:
                text = path.read_bytes().decode("utf-8", errors="ignore")
                index = text.lower().find(needle)
                if index >= 0:
                    start = max(0, index - 60)
                    entry = {"path": self.rel(path), "match": "content",
                             "snippet": text[start:index + len(needle) + 60].replace("\n", " ")}
            if entry:
                hits.append(entry)
                if len(hits) >= limit:
                    break
        return hits

    def organize(self, rel: str = "", dry_run: bool = True) -> dict[str, Any]:
        base = self.path(rel)
        moves = []
        for item in sorted(base.iterdir()):
            if not item.is_file() or item.name.startswith(".") or not self.inside(item):
                continue
            category = next((c for c, exts in CATEGORIES.items() if item.suffix.lower() in exts), "Other")
            target = base / category / item.name
            if target.exists():
                stem, suffix = item.stem, item.suffix
                target = base / category / f"{stem}-{int(time.time())}{suffix}"
            moves.append({"from": self.rel(item),
                          "to": (target.parent.relative_to(self.root) / target.name).as_posix()})
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(target))
        return {"dry_run": dry_run, "moves": moves}


def register_file_tools(registry: ToolRegistry, workspace: Workspace) -> None:
    ws = workspace

    async def list_files(a: dict[str, Any], c: ToolContext) -> Any:
        return await asyncio.to_thread(ws.list, a.get("path", ""), bool(a.get("recursive", False)))

    async def read_file(a: dict[str, Any], c: ToolContext) -> Any:
        return await asyncio.to_thread(ws.read, a["path"], int(a.get("max_chars", 20000)))

    async def write_note(a: dict[str, Any], c: ToolContext) -> Any:
        path = a.get("path")
        if not path:  # a second note in the same minute gets its own file, never erasing the first
            stem, n = f"notes/{time.strftime('%Y-%m-%d-%H%M')}", 2
            path = f"{stem}.md"
            while ws.path(path).exists():
                path, n = f"{stem}-{n}.md", n + 1
        return ws.write(path, a["content"], bool(a.get("overwrite", False)))

    async def append_to_file(a: dict[str, Any], c: ToolContext) -> Any:
        return ws.append(a["path"], a["content"])

    async def move_file(a: dict[str, Any], c: ToolContext) -> Any:
        return ws.move(a["src"], a["dst"])

    async def search_files(a: dict[str, Any], c: ToolContext) -> Any:
        return await asyncio.to_thread(ws.search, a["query"], a.get("path", ""))

    async def organize_folder(a: dict[str, Any], c: ToolContext) -> Any:
        return await asyncio.to_thread(ws.organize, a.get("path", ""), bool(a.get("dry_run", True)))

    specs = [
        ("list_files", "List files in the Basil workspace (or a sub-folder).",
         obj_schema({"path": {"type": "string"}, "recursive": {"type": "boolean"}}), list_files),
        ("read_file", "Read a text file from the workspace.",
         obj_schema({"path": {"type": "string"}, "max_chars": {"type": "integer", "minimum": 100,
                                                               "maximum": 200000}}, ["path"]), read_file),
        ("write_note", "Write a note or text file in the workspace (default notes/<timestamp>.md).",
         obj_schema({"path": {"type": "string"}, "content": {"type": "string"},
                     "overwrite": {"type": "boolean"}}, ["content"]), write_note),
        ("append_to_file", "Append text to a workspace file (creates it if missing).",
         obj_schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]), append_to_file),
        ("move_file", "Move or rename a file or folder inside the workspace.",
         obj_schema({"src": {"type": "string"}, "dst": {"type": "string"}}, ["src", "dst"]), move_file),
        ("search_files", "Search workspace file names and text contents.",
         obj_schema({"query": {"type": "string", "minLength": 1}, "path": {"type": "string"}}, ["query"]),
         search_files),
        ("organize_folder", "Sort a workspace folder's files into Documents, Images, Audio, Video, Archives, "
                            "Code, Fitness and Other. dry_run (default true) only shows the plan.",
         obj_schema({"path": {"type": "string"}, "dry_run": {"type": "boolean"}}), organize_folder),
    ]
    for name, description, schema, handler in specs:
        registry.register(Tool(name, description, schema, handler, category="files",
                               skill_callable=name in {"list_files", "read_file", "search_files", "write_note",
                                                       "append_to_file"}))


def workspace_from_env(default: str = "data/workspace") -> Workspace:
    return Workspace(os.environ.get("BASIL_WORKSPACE_DIR", default))
