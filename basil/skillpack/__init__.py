"""Basil's starter skills: ready-made skills offered once, each waiting for the user's approval.

Every other file in this folder is a complete skill (``SKILL`` metadata and ``run``). ``offer`` copies the
ones not offered before into the skills folder, where they sit as **pending** exactly like a skill Basil
writes himself: nothing runs until the user approves it (Basil > Skills, ``python -m basil skills approve
NAME``, or by voice). Each is offered once, so a skill the user deletes stays deleted, and a skill of his own
with the same name is never overwritten.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..skills.safety import check_source

PACK = Path(__file__).resolve().parent
OFFERED_KEY = "skillpack.offered"
HEADER = "# Basil starter skill '{name}'. It runs only after you approve it.\n"


def pack_files() -> list[Path]:
    return sorted(p for p in PACK.glob("*.py") if not p.name.startswith("_"))


def offered(db: Any) -> set[str]:
    try:
        return set(json.loads(db.get_setting(OFFERED_KEY, "") or "[]"))
    except ValueError:
        return set()


def offer(skills_dir: Path | str, db: Any, skip: tuple[str, ...] = ()) -> list[str]:
    """Copy the starter skills not offered before into the skills folder (as pending). Returns the new ones."""
    done = offered(db)
    added: list[str] = []
    for path in pack_files():
        name = path.stem
        if name in done or name in skip:
            continue
        source = path.read_text(encoding="utf-8")
        report = check_source(source)
        if not report.ok or (report.meta or {}).get("name") != name:
            continue  # never offer a broken skill (tests/test_skillpack.py keeps this from happening)
        target = Path(skills_dir) / f"{name}.py"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(HEADER.format(name=name) + source, encoding="utf-8")
            added.append(name)
        done.add(name)
    db.set_setting(OFFERED_KEY, json.dumps(sorted(done)))
    return added
