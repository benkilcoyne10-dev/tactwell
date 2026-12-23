"""What the user has forgotten must not stay readable in the database files."""

from __future__ import annotations

from pathlib import Path

from basil.db import Database
from basil.memory.embeddings import HashingEmbedder
from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore


def _on_disk(folder: Path, words: bytes) -> list[str]:
    return [p.name for p in folder.iterdir() if words in p.read_bytes()]


def test_a_deleted_memory_leaves_the_files(tmp_path: Path) -> None:
    db = Database(tmp_path / "basil.db")
    db.execute("INSERT INTO memories(kind, content, created_at, updated_at) VALUES('fact', 'zebra-secret-77', 1, 1)")
    db.execute("INSERT INTO memories(kind, content, created_at, updated_at) VALUES('fact', 'stays', 1, 1)")
    assert _on_disk(tmp_path, b"zebra-secret-77")
    db.execute("DELETE FROM memories WHERE content='zebra-secret-77'")
    db.scrub()
    assert _on_disk(tmp_path, b"zebra-secret-77") == []
    assert [r["content"] for r in db.query("SELECT content FROM memories")] == ["stays"]
    db.close()
    assert _on_disk(tmp_path, b"zebra-secret-77") == []


async def test_forget_by_words_leaves_the_files(tmp_path: Path) -> None:
    db = Database(tmp_path / "basil.db")
    learning = LearningMemory(MemoryStore(db, HashingEmbedder()))
    learning.store.remember("The locker code is zebra-secret-77")
    assert (await learning.forget("locker code"))["deleted"] == 1
    assert _on_disk(tmp_path, b"zebra-secret-77") == []
