"""A rollback never calls a file new just because snapshots leave it out."""
from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "snapshot_tool", Path(__file__).resolve().parent.parent / "scripts" / "snapshot.py")
snap = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
spec.loader.exec_module(snap)  # type: ignore[union-attr]


def test_a_left_out_file_is_not_called_new_and_the_exit_says_so(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "basil").mkdir()
    (tmp_path / "basil" / "secret_names.py").write_text("x = 1", encoding="utf-8")
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("basil/mine.py", "old")
    monkeypatch.setattr(snap, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["snapshot.py", "--restore", str(archive), "--only", "basil/mine.py",
                                     "basil/secret_names.py"])
    monkeypatch.setattr("sys.stdout.reconfigure", lambda **_: None, raising=False)
    assert snap.main() == 1
    out = capsys.readouterr().out
    assert "NOT restored" in out and "delete it if your change made it): basil/secret_names.py" not in out
