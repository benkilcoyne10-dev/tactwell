"""build_release.py without --installer: the installer comes from the app folder itself (render.py, which the old
usage line asked for, isn't in the code). A small fake app and a stand-in Python zip; nothing runs on Windows."""
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _br():
    spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    # this small app lacks most of a real one; whether a zip is complete is tests/test_build_complete.py's job
    br.check_complete = lambda *a, **k: 0
    return br


def fake(tmp_path):
    app = tmp_path / "app"
    files = {"pyproject.toml": '[project]\nname = "fake"\ndependencies = []\n', "Install Tactwell.cmd": "@echo off\n",
             "installer/install.ps1": "# install\n", "installer/common.ps1": "$AppName = 'Tactwell'\n",
             "installer/Start Tactwell.cmd": "@echo off\n", "installer/mac/install.sh": "# mac\n",
             "basil/__init__.py": "", "basil/release.py": 'VERSION = "0.2.0"\n', "hud/dist/index.html": "<html>\n",
             "hud/package.json": json.dumps({"dependencies": {}}), "tests/test_x.py": "", ".env": "SECRET=1\n"}
    for rel, body in files.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text(body, encoding="utf-8")
    py = tmp_path / "python.zip"
    with zipfile.ZipFile(py, "w") as z:
        for n in ("python.exe", "python314.dll", "python314.zip", "python314._pth", "LICENSE.txt"):
            z.writestr(n, "x")
    (tmp_path / "wheels").mkdir()
    return app, py


def names(path):
    with zipfile.ZipFile(path) as z:
        return {n.split("/", 1)[1] for n in z.namelist()}


def test_without_installer_the_app_folders_own_installer_ships(tmp_path):
    br = _br()
    app, py = fake(tmp_path)
    br.build(str(app), str(py), br.sha256_file(str(py)), str(tmp_path / "wheels"), None, str(tmp_path / "o.zip"),
             report=lambda *a: None, voice=False)
    got = names(tmp_path / "o.zip")
    assert {"Install Tactwell.cmd", "installer/install.ps1", "installer/common.ps1",
            "installer/Start Tactwell.cmd"} <= got
    assert "installer/mac/install.sh" not in got  # the Mac's own, not in the Windows zip
    assert ".env" not in got and "tests/test_x.py" not in got


def test_the_command_line_accepts_no_installer(tmp_path):
    br = _br()
    app, py = fake(tmp_path)
    rc = br.main(["build", "--app", str(app), "--python-zip", str(py), "--python-sha256", br.sha256_file(str(py)),
                  "--wheels", str(tmp_path / "wheels"), "--out", str(tmp_path / "o.zip"), "--no-voice"])
    assert rc in (0, None) and "installer/install.ps1" in names(tmp_path / "o.zip")


def test_a_whole_app_folder_as_installer_is_refused(tmp_path):
    """Pointing --installer at the app folder would ship its tests, .git and .env with no key check."""
    br = _br()
    app, py = fake(tmp_path)
    (app / "installer" / "x").mkdir()
    with pytest.raises(br.BuildError, match="whole app folder"):
        br.build(str(app), str(py), br.sha256_file(str(py)), str(tmp_path / "wheels"), str(app),
                 str(tmp_path / "o.zip"), report=lambda *a: None, voice=False)
    assert not (tmp_path / "o.zip").exists()
