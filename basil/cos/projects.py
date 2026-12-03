"""Project files: "Basil, start a project file on the school board run" makes a folder in Basil's workspace with
a mission link, notes, decisions, tasks and a timeline, and every later conversation that names the project
gets its latest lines as context, so Basil picks up where they left off.

Plain markdown files under ``<workspace>/projects/<slug>/`` that the user can open himself. Local only; nothing
leaves the PC. Writing to a project file is Basil's own workspace, so it's allowed from any source.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

SECTIONS = ("notes", "decisions", "tasks", "timeline")
ROOT = "projects"
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    s = _SLUG.sub("-", name.strip().lower()).strip("-")
    return s[:48] or "project"


class ProjectFiles:
    def __init__(self, workspace_dir: str | Path, now: Any = datetime.now) -> None:
        self.root = Path(workspace_dir) / ROOT
        self.now = now

    def _dir(self, name: str) -> Path:
        return self.root / slug(name)

    def _title(self, d: Path) -> str:
        head = (d / "README.md").read_text(encoding="utf-8").splitlines()[:1] if (d / "README.md").exists() else []
        return head[0].lstrip("# ").strip() if head else d.name

    def list(self) -> list[dict[str, Any]]:
        if not self.root.is_dir():
            return []
        out = []
        for d in sorted(p for p in self.root.iterdir() if p.is_dir()):
            counts = {s: sum(1 for ln in self._read(d, s) if ln.startswith("- ")) for s in SECTIONS}
            mission = next((ln[9:].strip() for ln in self._read(d, "README") if ln.startswith("Mission: ")), "")
            out.append({"slug": d.name, "title": self._title(d), "mission": mission, **counts,
                        "path": f"{ROOT}/{d.name}"})
        return out

    def _read(self, d: Path, section: str) -> list[str]:
        f = d / f"{section}.md"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def find(self, name: str) -> Path | None:
        d = self._dir(name)
        if d.is_dir():
            return d
        want = slug(name)
        for p in (self.root.iterdir() if self.root.is_dir() else []):
            if p.is_dir() and (want in p.name or p.name in want):
                return p
        return None

    def start(self, name: str, mission: str = "", why: str = "") -> dict[str, Any]:
        name = name.strip()
        if len(name) < 2:
            raise ValueError("a project needs a name")
        d = self._dir(name)
        if d.is_dir():
            return {"created": False, "slug": d.name, "path": f"{ROOT}/{d.name}", "text": f"{self._title(d)} already has a file."}
        d.mkdir(parents=True)
        today = self.now().strftime("%Y-%m-%d")
        readme = [f"# {name}", "", f"Started {today}."]
        if mission:
            readme.append(f"Mission: {mission}")
        if why:
            readme += ["", why.strip()]
        readme += ["", "Files: notes.md, decisions.md, tasks.md, timeline.md (Basil keeps them; edit freely)."]
        (d / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
        for s in SECTIONS:
            (d / f"{s}.md").write_text(f"# {name}: {s}\n\n", encoding="utf-8")
        self.add(name, "timeline", "Project file started" + (f" (mission: {mission})" if mission else ""))
        return {"created": True, "slug": d.name, "path": f"{ROOT}/{d.name}", "text": f"Started a project file on {name}."}

    def add(self, name: str, section: str, text: str) -> dict[str, Any]:
        if section not in SECTIONS:
            raise ValueError(f"section must be one of {', '.join(SECTIONS)}")
        d = self.find(name)
        if d is None:
            raise ValueError(f"no project file called {name!r}; start one first")
        line = re.sub(r"\s+", " ", text).strip()
        if not line:
            raise ValueError("nothing to add")
        stamp = self.now().strftime("%Y-%m-%d")
        with (d / f"{section}.md").open("a", encoding="utf-8") as f:
            f.write(f"- {stamp}: {line}\n")
        return {"slug": d.name, "section": section, "added": line}

    def brief(self, name: str, per_section: int = 3) -> str:
        d = self.find(name)
        if d is None:
            return ""
        parts = [f"Project file \"{self._title(d)}\" ({ROOT}/{d.name}):"]
        for s in SECTIONS:
            items = [ln[2:] for ln in self._read(d, s) if ln.startswith("- ")][-per_section:]
            if items:
                parts.append(f"{s}: " + " | ".join(items))
        return " ".join(parts)

    def context_for(self, text: str) -> str:
        """Latest lines of any project the message names (by title or slug words), for the brain's live context."""
        low = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "
        hits = []
        for p in self.list():
            title = re.sub(r"[^a-z0-9]+", " ", p["title"].lower()).strip()
            words = p["slug"].replace("-", " ")
            if (title and f" {title} " in low) or (words and f" {words} " in low):
                hits.append(self.brief(p["slug"]))
        return "\n".join(h for h in hits[:2] if h)


def register_project_tools(registry: ToolRegistry, projects: ProjectFiles) -> None:
    async def start(a: dict[str, Any], c: ToolContext) -> Any:
        return projects.start(a["name"], a.get("mission", ""), a.get("why", ""))

    async def add(a: dict[str, Any], c: ToolContext) -> Any:
        return projects.add(a["name"], a["section"], a["text"])

    async def show(a: dict[str, Any], c: ToolContext) -> Any:
        if a.get("name"):
            return {"brief": projects.brief(a["name"], per_section=10) or f"No project file called {a['name']!r}."}
        return {"projects": projects.list()}

    registry.register(Tool("start_project_file", "Start a project file: a workspace folder for one project with a "
                           "mission link, notes, decisions, tasks and a timeline. Use when the user says 'start a project "
                           "file on X'. Later conversations that name the project get its latest lines.",
                           obj_schema({"name": {"type": "string", "minLength": 2},
                                       "mission": {"type": "string", "description": "the mission it serves, if any"},
                                       "why": {"type": "string"}}, ["name"]), start, category="tasks"))
    registry.register(Tool("add_to_project_file", "Add a dated line to a project file's notes, decisions, tasks or "
                           "timeline.",
                           obj_schema({"name": {"type": "string"}, "section": {"type": "string", "enum": list(SECTIONS)},
                                       "text": {"type": "string", "minLength": 2}}, ["name", "section", "text"]),
                           add, category="tasks"))
    registry.register(Tool("project_files", "List the user's project files, or show one project's notes, decisions, "
                           "tasks and timeline.",
                           obj_schema({"name": {"type": "string"}}), show, category="tasks"))
