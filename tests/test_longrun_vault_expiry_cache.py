"""Long run: the heads-up round looks for expiring papers in the vault every 5 minutes. Each look read every file
again, and past 64 PDFs (the page cache's size) every PDF was parsed again each time. A file that hasn't changed is
read once; a changed, new or deleted file is still noticed."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from basil.tools import documents
from basil.tools.files import Workspace


def _paper(folder: Path, name: str, expires: str) -> Path:
    path = folder / name
    path.write_text(f"Placeholder warranty card\nExpires: {expires}\n", encoding="utf-8")
    return path


def test_unchanged_papers_are_read_once(tmp_path: Path, db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = Workspace(tmp_path / "ws")
    folder = ws.path(documents.FOLDER)
    folder.mkdir(parents=True)
    for i in range(80):
        _paper(folder, f"placeholder-{i:02d}.txt", "2027-02-20" if i == 5 else "2029-01-01")
    reads: list[str] = []
    real = documents.look

    def counting(path: Path, db: Any = None) -> Any:
        reads.append(path.name)
        return real(path, db)

    monkeypatch.setattr(documents, "look", counting)
    today = date(2027, 2, 1)
    first = documents.expiring(ws, db, today)
    assert [i["text"] for i in first] == ["placeholder-05.txt says it expires on February 20, 19 days out."]
    assert len(reads) == 80
    reads.clear()
    assert documents.expiring(ws, db, today) == first
    assert reads == []  # nothing changed: nothing read again

    changed = _paper(folder, "placeholder-07.txt", "2027-02-10")
    os.utime(changed, ns=(1, 1_800_000_000_000_000_000))
    _paper(folder, "placeholder-new.txt", "2027-02-15")
    (folder / "placeholder-05.txt").unlink()
    reads.clear()
    texts = [i["text"] for i in documents.expiring(ws, db, today)]
    assert sorted(reads) == ["placeholder-07.txt", "placeholder-new.txt"]
    assert texts == ["placeholder-07.txt says it expires on February 10, 9 days out.",
                     "placeholder-new.txt says it expires on February 15, 14 days out."]
