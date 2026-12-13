"""D15-15: the update install after a cut-short launch or with too little disk space, run for real in Windows
PowerShell (like test_update_install_ps.py). Skipped where Windows PowerShell isn't there."""
from __future__ import annotations

from pathlib import Path

from tests.test_update_install_ps import INSTALL, app_folder, assert_old, pytestmark, read, run_ps  # noqa: F401
from tests.test_update_install_ps import ITEMS

NEW = {**{rel: "new " + text for rel, text in ITEMS.items()}, "basil/release.py": 'VERSION = "0.9.0"\n'}


def test_an_update_that_started_is_kept_when_the_launch_was_closed_before_tidying(tmp_path: Path) -> None:
    app = app_folder(tmp_path, NEW)
    # installed, the new version wrote ok-0.9.0, then the launch window was closed (no Remove-UpdateFiles)
    out = run_ps(app, INSTALL + "'ok' | Set-Content (Join-Path $r 'data\\updates\\ok-0.9.0')\n"
                              "Clear-UpdateTrash $r\n'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "needed False"]   # before: needed True, and the old files went back
    assert read(app, "basil/__init__.py") == "new app"
    names = {p.name for p in (app / "data" / "updates").iterdir()}
    assert "previous" not in names and "can-undo" not in names and "ready.json" not in names
    assert "skipped.json" not in names


def test_a_ready_update_that_is_already_installed_is_dropped_not_skipped(tmp_path: Path) -> None:
    app = app_folder(tmp_path, NEW)
    # the tidy-up after a good start lost power after deleting can-undo, with ready.json still there
    out = run_ps(app, INSTALL + "Remove-PreviousVersion $r\nClear-UpdateTrash $r\n'wanted ' + (Test-UpdateWanted $r)\n")
    assert out == ["installed 0.9.0", "wanted False"]   # before: wanted True, then "will be skipped"
    assert not (app / "data" / "updates" / "skipped.json").exists()


def test_too_little_disk_space_waits_instead_of_skipping(tmp_path: Path) -> None:
    app = app_folder(tmp_path, NEW)
    out = run_ps(app, "function Get-FreeBytes([string]$Path) { return 1000 }\n" + INSTALL +
                 "'waits ' + $UpdateWaits\n'wanted ' + (Test-UpdateWanted $r)\n")
    assert out[0].startswith("failed: There is not enough free disk space")
    assert out[1:] == ["waits True", "wanted True"]
    assert_old(app)


def test_installing_a_version_that_is_already_there_does_nothing(tmp_path: Path) -> None:
    app = app_folder(tmp_path, NEW)
    out = run_ps(app, INSTALL + "Remove-PreviousVersion $r\n"
                 "'{\"version\": \"0.9.0\", \"zip\": \"0.9.0.zip\"}' | Set-Content (Join-Path $r 'data\\updates\\ready.json')\n"
                 "try { 'again [' + (Install-StagedUpdate $r $env:FAKE_PY) + ']' } catch { 'failed: ' + $_ }\n")
    assert out == ["installed 0.9.0", "again []"]
    assert read(app, "basil/__init__.py") == "new app"
