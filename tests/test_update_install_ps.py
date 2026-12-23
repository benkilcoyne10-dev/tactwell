"""installer/common.ps1's update install, run for real in Windows PowerShell against a made-up app folder: a good
update, a zip with a path that leaves its folder, a failure halfway (rolled back), and undoing an update that never
started. A stand-in for the bundled Python answers the verify step."""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXE = shutil.which("powershell.exe")
pytestmark = [pytest.mark.real_powershell,
              pytest.mark.skipif(sys.platform != "win32" or EXE is None, reason="needs Windows PowerShell")]

ITEMS = {"runtime/python/python.exe": "py", "basil/__init__.py": "app", "hud/dist/index.html": "page",
         "installer/launch.ps1": "launch", "MANIFEST.sha256": "list", "BUILD-INFO.json": "{}"}


def app_folder(tmp: Path, entries: dict[str, str] | None = None) -> Path:
    app = tmp / "app"
    for rel, text in ITEMS.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("old " + text, encoding="ascii")
    (app / "installer" / "terms-accepted.txt").write_text("agreed", encoding="ascii")
    (app / ".env").write_text("MINE=1", encoding="ascii")
    (app / "data" / "updates").mkdir(parents=True)
    (app / "data" / "basil.db").write_text("old db", encoding="ascii")
    (app / "data" / "updates" / "ready.json").write_text('{"version": "0.9.0", "zip": "0.9.0.zip"}', encoding="ascii")
    if entries is None:
        entries = {rel: "new " + text for rel, text in ITEMS.items()}
        entries.update({"data/basil.db": "from the zip", ".env": "from the zip", "voices/x.wav": "from the zip",
                        "licenses/README.md": "new licenses"})
    with zipfile.ZipFile(app / "data" / "updates" / "0.9.0.zip", "w") as z:
        for rel, text in entries.items():
            z.writestr("tactwell-beta-oneclick/" + rel, text)
    return app


def run_ps(app: Path, body: str, verify_code: int = 0, env: dict[str, str] | None = None) -> list[str]:
    py = app.parent / "fake-python.cmd"
    py.write_bytes(b"@echo update checked\r\n@exit /b %d\r\n" % verify_code)
    script = ("$ErrorActionPreference = 'Stop'\n$DryRun = $false\n. $env:COMMON_PS\n$r = $env:APP_ROOT\n" + body)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    done = subprocess.run([str(EXE), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand",
                           encoded],
                          env={**os.environ, "COMMON_PS": str(ROOT / "installer" / "common.ps1"), "APP_ROOT": str(app),
                               "FAKE_PY": str(py), **(env or {})},
                          capture_output=True, text=True, timeout=180,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode == 0, done.stderr + done.stdout
    return [line for line in done.stdout.splitlines() if line.strip()]


INSTALL = "try { 'installed ' + (Install-StagedUpdate $r $env:FAKE_PY) } catch { 'failed: ' + $_ }\n"


def read(app: Path, rel: str) -> str:
    return (app / rel).read_text(encoding="ascii")


def assert_old(app: Path) -> None:
    for rel, text in ITEMS.items():
        assert read(app, rel) == "old " + text, rel
    assert read(app, ".env") == "MINE=1" and read(app, "data/basil.db") == "old db"


def test_installs_keeps_user_files_and_cleans_up(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL + "Remove-UpdateFiles $r '0.9.0'\n")
    assert out == ["installed 0.9.0"]
    for rel, text in ITEMS.items():
        assert read(app, rel) == "new " + text, rel
    assert read(app, "licenses/README.md") == "new licenses"
    assert read(app, ".env") == "MINE=1" and read(app, "data/basil.db") == "old db"
    assert not (app / "voices").exists()
    assert read(app, "installer/terms-accepted.txt") == "agreed"  # written on this PC, not shipped
    assert sorted(p.name for p in (app / "data" / "updates").iterdir()) == []


def test_a_path_that_leaves_the_folder_stops_it(tmp_path: Path) -> None:
    app = app_folder(tmp_path, {**{rel: "new" for rel in ITEMS}, "../../evil.txt": "x"})
    out = run_ps(app, INSTALL)
    assert len(out) == 1 and out[0].startswith("failed: The update has an unsafe path")
    assert_old(app)
    assert not list(tmp_path.rglob("evil.txt"))


def test_a_failed_check_changes_nothing(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL, verify_code=1)
    assert out[0].startswith("failed: The downloaded update didn't pass its check")
    assert_old(app)


def test_a_failure_halfway_puts_the_old_files_back(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    # an open file in installer\ stops that folder moving, after runtime\ and the app's code already moved
    out = run_ps(app, "$h = [IO.File]::Open((Join-Path $r 'installer\\launch.ps1'), 'Open', 'Read', 'None')\n"
                      "try { " + INSTALL + " } finally { $h.Dispose() }\n")
    assert out[0].startswith("failed:")
    assert_old(app)
    assert not (app / "data" / "updates" / "previous").exists()


def test_a_rollback_blocked_by_an_open_file_is_finished_next_start(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    # installed, then the undo finds a file of the new version still open: it keeps previous\ for the next start
    out = run_ps(app, INSTALL + "Remove-Item (Join-Path $r 'data\\updates\\ready.json')\n"
                              "$h = [IO.File]::Open((Join-Path $r 'basil\\__init__.py'), 'Open', 'Read', 'None')\n"
                              "try { 'whole ' + (Restore-AppFiles $r) } finally { $h.Dispose() }\n"
                              "'needed ' + (Test-RestoreNeeded $r)\n"
                              "'whole ' + (Restore-AppFiles $r)\n'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "whole False", "needed True", "whole True", "needed False"]
    assert_old(app)


def test_undo_after_a_start_that_never_came(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    (app / "data" / "updates" / "skipped.json").write_text('["0.8.0"]', encoding="utf-8")
    out = run_ps(app, INSTALL + "[IO.File]::WriteAllText((Join-Path $r 'data\\basil.db'), 'changed by the new one')\n"
                              "[IO.File]::WriteAllText((Join-Path $r 'data\\basil.db-wal'), 'wal')\n"
                              "$w = Undo-StagedUpdate $r '0.9.0'\n'whole ' + ($w -is [bool]) + ' ' + $w\n")
    assert out == ["installed 0.9.0", "whole True True"]   # one bool and nothing else: launch.ps1 branches on it
    assert_old(app)
    assert not (app / "data" / "basil.db-wal").exists()
    folder = app / "data" / "updates"
    assert json.loads((folder / "skipped.json").read_text(encoding="utf-8-sig")) == ["0.8.0", "0.9.0"]
    assert sorted(p.name for p in folder.iterdir()) == ["skipped.json"]


def test_auto_install_off_waits_for_approval(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    folder = app / "data" / "updates"
    body = "Test-UpdateWanted $r\n"
    assert run_ps(app, body) == ["True"]
    (folder / "auto-off").write_text("off", encoding="ascii")
    assert run_ps(app, body) == ["False"]
    (folder / "approved").write_text("yes", encoding="ascii")
    assert run_ps(app, body) == ["True"]


def deep(app: Path, top: str) -> str:
    """A file under one app item whose full path is 250 characters: fine where the app runs, too long for a plain
    Windows PowerShell 5.1 path once the item sits under data\\updates\\previous, failed or staging."""
    room = 250 - len(str(app)) - len(f"/{top}//m.pyc")
    assert 0 < room < 200, "the test folder's own path is too long for this test"
    return f"{top}/{'d' * room}/m.pyc"


def left(app: Path) -> list[str]:
    return sorted(p.name for p in (app / "data" / "updates").iterdir())


def long_app(tmp: Path) -> tuple[Path, str, str]:
    """An app folder with a .pyc the old version wrote and an update whose own files are as deep."""
    old_pyc, new_file = deep(tmp / "app", "runtime"), deep(tmp / "app", "basil")
    app = app_folder(tmp, {**{rel: "new " + text for rel, text in ITEMS.items()}, new_file: "new deep"})
    (app / old_pyc).parent.mkdir(parents=True)
    (app / old_pyc).write_text("old pyc", encoding="ascii")
    return app, old_pyc, new_file


def test_long_paths_install_and_nothing_is_left(tmp_path: Path) -> None:
    app, old_pyc, new_file = long_app(tmp_path)
    out = run_ps(app, INSTALL + "Remove-UpdateFiles $r '0.9.0'\n'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "needed False"]
    assert read(app, new_file) == "new deep" and read(app, "runtime/python/python.exe") == "new py"
    assert not (app / old_pyc).exists()
    assert left(app) == []


def test_long_paths_undo_and_nothing_is_left(tmp_path: Path) -> None:
    app, old_pyc, new_file = long_app(tmp_path)
    new_pyc = deep(app, "runtime").replace("m.pyc", "n.pyc")   # what the new version wrote before it gave up
    out = run_ps(app, INSTALL + "[void](New-Item -ItemType Directory -Force (Split-Path -Parent $env:NEW_PYC))\n"
                              "[IO.File]::WriteAllText($env:NEW_PYC, 'new pyc')\n"
                              "[void](Undo-StagedUpdate $r '0.9.0')\n'needed ' + (Test-RestoreNeeded $r)\n",
                 env={"NEW_PYC": str(app / new_pyc)})
    assert out == ["installed 0.9.0", "needed False"]
    assert_old(app)
    assert read(app, old_pyc) == "old pyc" and not (app / new_file).exists() and not (app / new_pyc).exists()
    assert left(app) == ["skipped.json"]


def test_a_previous_folder_without_its_marker_is_never_put_back(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    folder = app / "data" / "updates"
    # what a delete that stopped halfway leaves: part of a version, and no can-undo
    for name in ("previous", "failed", "trash-1a2b3c4d"):
        (folder / name / "runtime" / "python").mkdir(parents=True)
        (folder / name / "runtime" / "python" / "left.pyc").write_text("left", encoding="ascii")
    (folder / "ready.json").rename(folder / "ready.kept")
    out = run_ps(app, "'needed ' + (Test-RestoreNeeded $r)\n'whole ' + (Restore-AppFiles $r)\n")
    assert out == ["needed False", "whole True"]
    assert_old(app)
    assert {"previous", "failed"} <= set(left(app))   # looking changes nothing
    assert run_ps(app, "Clear-UpdateTrash $r\n") == []   # every start
    assert left(app) == ["0.9.0.zip", "ready.kept"]
    assert_old(app)
    # and with an update waiting, the leftovers are cleared, not put back, before it installs
    for name in ("previous", "failed"):
        (folder / name / "runtime").mkdir(parents=True)
        (folder / name / "runtime" / "left.pyc").write_text("left", encoding="ascii")
    (folder / "ready.kept").rename(folder / "ready.json")
    assert run_ps(app, INSTALL + "Remove-UpdateFiles $r '0.9.0'\n") == ["installed 0.9.0"]
    assert read(app, "runtime/python/python.exe") == "new py" and not (app / "runtime" / "left.pyc").exists()
    assert left(app) == []


def test_what_cannot_be_deleted_stays_as_trash_and_goes_at_a_later_start(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    # the new version started, and a file of the old one is held open while the old one is cleared away
    out = run_ps(app, INSTALL + "$h = [IO.File]::Open((Join-Path $r 'data\\updates\\previous\\runtime\\python\\python.exe'),"
                              " 'Open', 'Read', 'None')\n"
                              "try { Remove-UpdateFiles $r '0.9.0' } finally { $h.Dispose() }\n"
                              "'needed ' + (Test-RestoreNeeded $r)\n'whole ' + (Restore-AppFiles $r)\n")
    assert out == ["installed 0.9.0", "needed False", "whole True"]
    names = left(app)
    assert names and all(n == "previous" or n.startswith("trash-") for n in names), names
    assert read(app, "runtime/python/python.exe") == "new py"
    assert run_ps(app, "Clear-UpdateTrash $r\n") == []
    assert left(app) == [] and read(app, "runtime/python/python.exe") == "new py"


def test_can_undo_is_kept_until_everything_is_back(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL + "Clear-UpdateTrash $r\n'marker ' + (Test-Path (Join-Path $r 'data\\updates\\can-undo'))\n"
                              "'previous ' + (Test-Path (Join-Path $r 'data\\updates\\previous\\runtime\\python\\python.exe'))\n")
    assert out == ["installed 0.9.0", "marker True", "previous True"]   # a start before the new version answered


def test_an_update_that_cannot_be_installed_is_skipped_and_its_files_go(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    folder = app / "data" / "updates"
    for name in ("auto-off", "approved", "update.json", "update.json.sig"):
        (folder / name).write_text("x", encoding="ascii")
    out = run_ps(app, INSTALL + "Skip-StagedUpdate $r\n'wanted ' + (Test-UpdateWanted $r)\n", verify_code=1)
    assert out[0].startswith("failed:") and out[1:] == ["wanted False"]
    assert_old(app)
    assert json.loads((folder / "skipped.json").read_text(encoding="utf-8-sig")) == ["0.9.0"]
    assert left(app) == ["auto-off", "skipped.json"]   # no zip to fetch again, and no yes left for a later version


def test_an_install_cut_short_mid_swap_is_put_back_with_the_update_still_waiting(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    folder = app / "data" / "updates"
    # the power went after the old files moved out and before the new runtime\ moved in: ready.json is still there
    out = run_ps(app, INSTALL + "Remove-Item -LiteralPath (Join-Path $r 'runtime') -Recurse -Force\n"
                              "[IO.File]::WriteAllText((Join-Path $r 'data\\updates\\ready.json'), '{\"version\": \"0.9.0\"}')\n"
                              "'python ' + [bool](Get-BundledPython $r)\n'needed ' + (Test-RestoreNeeded $r)\n"
                              "'whole ' + (Restore-AppFiles $r)\n'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "python False", "needed True", "whole True", "needed False"]
    assert_old(app)
    assert not (folder / "can-undo").exists() and not (folder / "previous").exists()


SHIPPED = {"scripts/run_lock.py": "lock", "scripts/admin/helper.ps1": "helper", "config/ollama/basil.Modelfile": "model",
           ".env.example": "example", "SECURITY.md": "doors"}


def test_an_update_replaces_the_scripts_and_shipped_settings_and_leaves_my_config(tmp_path: Path) -> None:
    entries = {rel: "new " + text for rel, text in {**ITEMS, **SHIPPED}.items()}
    del entries["scripts/admin/helper.ps1"]   # the new version dropped it
    entries.update({"scripts/new_tool.py": "new tool", "config/mcp.json": "from the zip",
                    "config/mcp.example.json": "from the zip"})
    app = app_folder(tmp_path, entries)
    for rel, text in SHIPPED.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("old " + text, encoding="ascii")
    (app / "config" / "mcp.json").write_text("mine", encoding="ascii")
    assert run_ps(app, INSTALL) == ["installed 0.9.0"]
    for rel in ("scripts/run_lock.py", "config/ollama/basil.Modelfile", ".env.example", "SECURITY.md"):
        assert read(app, rel) == "new " + SHIPPED[rel], rel
    assert read(app, "scripts/new_tool.py") == "new tool" and not (app / "scripts" / "admin").exists()
    assert read(app, "config/mcp.json") == "mine" and not (app / "config" / "mcp.example.json").exists()
    # and when that version never starts, every one of them is the old file again
    assert run_ps(app, "'whole ' + (Undo-StagedUpdate $r '0.9.0')\n") == ["whole True"]
    assert_old(app)
    for rel, text in SHIPPED.items():
        assert read(app, rel) == "old " + text, rel
    assert read(app, "config/mcp.json") == "mine" and not (app / "scripts" / "new_tool.py").exists()
    assert left(app) == ["skipped.json"]


def test_an_undo_that_cannot_put_every_file_back_says_so_and_the_app_is_not_started(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL + "$h = [IO.File]::Open((Join-Path $r 'basil\\__init__.py'), 'Open', 'Read', 'None')\n"
                              "try { $w = Undo-StagedUpdate $r '0.9.0' } finally { $h.Dispose() }\n"
                              "'whole ' + ($w -is [bool]) + ' ' + $w\n"
                              "'needed ' + (Test-RestoreNeeded $r)\n'wanted ' + (Test-UpdateWanted $r)\n"
                              "'whole ' + (Restore-AppFiles $r)\n")
    # part old, part new until the next start, which finishes it without installing that update again
    assert out == ["installed 0.9.0", "whole True False", "needed True", "wanted False", "whole True"]
    assert_old(app)
    launch = (ROOT / "installer" / "launch.ps1").read_text(encoding="utf-8")
    stop, start = launch.index("if (-not (Undo-StagedUpdate $Root $applied)) {"), launch.rindex("Start-AppWindow")
    assert "Stop-Launch" in launch[stop:start] and "some files are still in use. Restart the PC" in launch[stop:start]


def test_a_data_folder_set_in_env_stops_the_install_before_anything_moves(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    where = "'dir [' + (Get-CustomDataDir $r) + ']'\n"
    for line in ("BASIL_DATA_DIR=data # the default", "BASIL_DATA_DIR=./data/", 'export BASIL_DATA_DIR="data"',
                 "BASIL_DATA_DIR=" + str(app / "data"), "# BASIL_DATA_DIR=D:\\mine"):
        (app / ".env").write_text("MINE=1\n" + line + "\n", encoding="ascii")
        assert run_ps(app, where, env={"BASIL_DATA_DIR": ""}) == ["dir []"], line
    assert run_ps(app, where, env={"BASIL_DATA_DIR": "elsewhere"}) == [f"dir [{app / 'elsewhere'}]"]
    (app / ".env").write_text("BASIL_DATA_DIR=\n", encoding="ascii")   # the app reads an empty value as its own folder
    assert run_ps(app, where, env={"BASIL_DATA_DIR": ""}) == [f"dir [{app}]"]
    (app / ".env").write_text("MINE=1\nBASIL_DATA_DIR = D:\\mine # my other disk\n", encoding="ascii")
    out = run_ps(app, where + INSTALL, env={"BASIL_DATA_DIR": ""})
    assert out == ["dir [D:\\mine]", "failed: Your data folder is set in .env, so this update has to be installed by hand."]
    for rel, text in ITEMS.items():
        assert read(app, rel) == "old " + text, rel
    assert left(app) == ["0.9.0.zip", "ready.json"]


def test_power_lost_after_the_new_version_changed_the_databases(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL + "[IO.File]::WriteAllText((Join-Path $r 'data\\basil.db'), 'changed by 0.9.0')\n"
                                "[IO.File]::WriteAllText((Join-Path $r 'data\\basil.db-wal'), 'changed by 0.9.0')\n"
                                "'whole ' + (Restore-AppFiles $r)\n'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "whole True", "needed False"]
    assert_old(app)
    assert not (app / "data" / "basil.db-wal").exists()
    assert not (app / "data" / "updates" / "db-backup").exists()  # never put back over what the user does next


def test_an_undo_with_the_database_held_open_skips_the_version_and_finishes_next_start(tmp_path: Path) -> None:
    app = app_folder(tmp_path)
    out = run_ps(app, INSTALL + "[IO.File]::WriteAllText((Join-Path $r 'data\\basil.db'), 'changed by 0.9.0')\n"
                                "$h = [IO.File]::Open((Join-Path $r 'data\\basil.db'), 'Open', 'ReadWrite', 'None')\n"
                                "try { 'whole ' + (Undo-StagedUpdate $r '0.9.0') } finally { $h.Dispose() }\n"
                                "'needed ' + (Test-RestoreNeeded $r)\n")
    assert out == ["installed 0.9.0", "whole False", "needed True"]
    updates = app / "data" / "updates"
    assert json.loads((updates / "skipped.json").read_text(encoding="utf-8")) == ["0.9.0"]
    assert not (updates / "ready.json").exists()  # not installed again at every start
    assert run_ps(app, "Clear-UpdateTrash $r\n'whole ' + (Restore-AppFiles $r)\n") == ["whole True"]
    assert_old(app)


def test_a_missing_agreement_never_stops_a_restore(tmp_path: Path) -> None:
    app = app_folder(tmp_path)  # power lost after the swap, before terms-accepted.txt was copied over
    out = run_ps(app, INSTALL + "Remove-Item -LiteralPath (Join-Path $r 'installer\\terms-accepted.txt')\n"
                                "'terms ' + (Test-TermsMissing $r) + ' restore ' + (Test-RestoreNeeded $r)\n"
                                "[void](Restore-AppFiles $r)\n'terms ' + (Test-TermsMissing $r)\n")
    assert out == ["installed 0.9.0", "terms True restore True", "terms False"]
    launch = (ROOT / "installer" / "launch.ps1").read_text(encoding="utf-8-sig")
    assert "(Test-TermsMissing $Root) -and -not (Test-RestoreNeeded $Root)" in launch
