"""Audit of Nov 30, X3: What I keep lists the recordings, photos and files too."""
from __future__ import annotations

import pytest

from basil.db import Database
from basil.keep import Keep


@pytest.mark.parametrize("kind,path", [("recordings", "voice_tests/live/a.wav"), ("recordings", "voice_samples/b.wav"),
                                       ("pictures", "home_photos/c.jpg"), ("pictures", "scans/d.pdf"),
                                       ("papers", "records/candidacy/e.pdf"), ("briefings", "briefings/f.mp3")])
def test_files_are_listed_never_deleted_here_and_never_exported_whole(tmp_path, kind: str, path: str) -> None:
    db = Database(tmp_path / "basil.db")
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_bytes(b"private-bytes")
    keep = Keep(db, tmp_path / "ws", tmp_path / "basil.db")
    row = keep.kind(kind)
    assert row["count"] == 1 and not row["deletable"] and row["first"] and str(file.parent.name)
    assert path.split("/")[0] in row["where"]
    out = keep.export(kind)
    assert out["rows"][0]["bytes"] == 13 and "private-bytes" not in str(out)
    with pytest.raises(PermissionError):
        keep.arm(kind)
    assert file.exists()
    db.close()
