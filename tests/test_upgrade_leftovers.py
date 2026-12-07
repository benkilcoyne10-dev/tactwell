"""Extracting a new one-click zip over the old folder (README: "Already on 0.1.0 or 0.1.1?") replaces files but never
removes them. 0.1.1's zip had 15 app modules and about 190 dashboard files that 0.1.2's doesn't: they stayed on
disk, and the old dashboard files were still served under /assets. The installer now removes app files that the
release's own file list (MANIFEST.sha256) doesn't name, and nothing else."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from basil import leftovers
from basil.__main__ import main

ROOT = Path(__file__).resolve().parent.parent

LISTED = ["basil/__init__.py", "basil/cos/kept.py", "hud/dist/index.html", "hud/dist/assets/new-B2.js",
          "runtime/python/python.exe", "installer/install.ps1"]
STALE = ["basil/cos/oldfeature.py", "hud/dist/assets/OldCard-A1.js", "hud/dist/assets/OldCard-A1.js.gz",
         "runtime/python/Lib/site-packages/gone/__init__.py"]
YOURS = [".env", "data/basil.db", "data/workspace/notes.md", "installer/terms-accepted.txt", "installer/last-run.txt",
         "basil/__pycache__/kept.cpython-314.pyc", "hud/src/App.tsx", "voices/supertonic/onnx/a.onnx"]


def folder(tmp_path: Path, manifest: str | None = None) -> Path:
    for rel in LISTED + STALE + YOURS:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(rel, encoding="utf-8")
    if manifest is None:
        manifest = "".join(f"{'0' * 64}  {rel}\n" for rel in LISTED)
    (tmp_path / "MANIFEST.sha256").write_text(manifest, encoding="ascii")
    return tmp_path


def test_finds_only_app_files_the_release_does_not_name(tmp_path):
    root = folder(tmp_path)
    assert sorted(leftovers.find(root)) == sorted(STALE)


def test_removes_them_and_keeps_everything_else(tmp_path):
    root = folder(tmp_path)
    assert sorted(leftovers.remove(root)) == sorted(STALE)
    assert not any((root / rel).exists() for rel in STALE)
    assert all((root / rel).is_file() for rel in LISTED + YOURS)
    assert not (root / "runtime/python/Lib/site-packages/gone").exists()  # its emptied folder goes too
    assert leftovers.remove(root) == []  # a second run finds nothing


@pytest.mark.parametrize("manifest", [None, "", "not a manifest\n", f"{'0' * 64}  hud/dist/index.html\n"])
def test_no_usable_file_list_means_nothing_is_removed(tmp_path, manifest):
    """A source install (no list), an empty or garbled list, or one that doesn't even name the app: hands off."""
    root = folder(tmp_path, manifest if manifest is not None else "")
    if manifest is None:
        (root / "MANIFEST.sha256").unlink()
    assert leftovers.remove(root) == []
    assert all((root / rel).is_file() for rel in LISTED + STALE + YOURS)


def test_a_listed_path_never_reaches_outside_the_folder(tmp_path):
    root = folder(tmp_path / "app", "".join(f"{'0' * 64}  {rel}\n" for rel in [*LISTED, "../outside.txt"]))
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    leftovers.remove(root)
    assert (tmp_path / "outside.txt").is_file()


def test_the_command(tmp_path, monkeypatch, capsys):
    root = folder(tmp_path)
    monkeypatch.setattr(leftovers, "ROOT", root)
    monkeypatch.chdir(tmp_path)
    assert main(["leftovers"]) == 0 and "4 files" in capsys.readouterr().out  # lists, removes nothing
    assert all((root / rel).is_file() for rel in STALE)
    assert main(["leftovers", "--remove"]) == 0 and "Removed 4" in capsys.readouterr().out
    assert not any((root / rel).exists() for rel in STALE)


def test_the_installer_removes_them_on_a_one_click_upgrade():
    script = (ROOT / "installer" / "install.ps1").read_text(encoding="utf-8")
    bundled = script[script.index("Say 'All files match.'"):script.index("function Request-Install")]
    assert "'leftovers', '--remove'" in bundled and "$already" in bundled  # never while the old version still runs


@pytest.mark.skipif(os.path.normcase("A") != "a", reason="only Windows keeps the old capitals")
def test_a_shipped_file_that_kept_the_old_capitals_is_not_removed(tmp_path):
    root = folder(tmp_path)
    (root / "basil/cos/kept.py").rename(root / "basil/cos/Kept.py")
    assert sorted(leftovers.remove(root)) == sorted(STALE)
    assert (root / "basil/cos/kept.py").is_file()
