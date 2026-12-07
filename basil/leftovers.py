"""Files an older one-click release left behind when a new one was extracted over it.

Extracting a zip over the old folder replaces files but never removes any, so modules and dashboard files that the
new release dropped stay on disk (and old dashboard files stay served under /assets). The release's own file list,
MANIFEST.sha256, names every file it ships under the folders below; anything else there is a leftover. Only those
folders are looked at: data/, .env, voices/, installer/ (the terms note, the last-run note) and the dashboard's
source are never touched, nor are Python's own __pycache__ folders.

Run by the installer (``python -m basil leftovers --remove``) on a one-click install that isn't running.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "MANIFEST.sha256"
APP = "basil"
SHIPPED = (f"{APP}/", "hud/dist/", "runtime/")  # every file under these comes from the release
LINE = re.compile(r"^[0-9a-f]{64}  ([^\x00-\x1f]+)$")


def _listed(root: Path) -> set[str] | None:
    """The paths the release ships, or None when there's no usable list (a source install, or a damaged list)."""
    try:
        text = (root / MANIFEST).read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError):
        return None
    listed = {os.path.normcase(m.group(1)) for line in text.splitlines() if (m := LINE.match(line))}
    return listed if os.path.normcase(f"{APP}/__init__.py") in listed else None  # a list that doesn't name the app isn't trusted


def find(root: Path | None = None) -> list[str]:
    """Release files under the shipped folders that this release's list doesn't name, as relative paths."""
    root = Path(root or ROOT)
    listed = _listed(root)
    if listed is None:
        return []
    found = []
    for top in SHIPPED:
        base = root / top
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                rel = (Path(dirpath) / name).relative_to(root).as_posix()
                # normcase: extracting over an old file keeps the old name's capitals on Windows
                if os.path.normcase(rel) not in listed:
                    found.append(rel)
    return sorted(found)


def remove(root: Path | None = None) -> list[str]:
    """Delete the leftovers (and folders that end up empty). Returns what was removed; a file that can't be
    removed (in use) is skipped and found again next time."""
    root = Path(root or ROOT)
    gone = []
    for rel in find(root):
        path = root / rel
        try:
            path.unlink()
        except OSError:
            continue
        gone.append(rel)
        parent = path.parent
        while parent != root and not any(top.rstrip("/") == parent.relative_to(root).as_posix() for top in SHIPPED):
            try:
                parent.rmdir()  # only if empty
            except OSError:
                break
            parent = parent.parent
    return gone
