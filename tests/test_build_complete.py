"""The one-click zip's completeness check (scripts/build_release.py check_complete). Each test builds a small fake
app with a stand-in Python zip and no packages, so nothing is downloaded and nothing runs on Windows."""
import importlib.util
import inspect
import json
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _br():
    spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    return br


APP_FILES = {
    "pyproject.toml": '[project]\nname = "fake"\ndependencies = []\n',
    "start.ps1": "# start\n",
    ".env.example": "BASIL_HARDWARE=simulator\n",
    "SECURITY.md": "# Security\n",
    "README.md": "# Fake\n",
    "Install Tactwell.cmd": "@echo off\n",
    "installer/common.ps1": "$AppName = 'Tactwell'\n",
    "installer/install.ps1": "# install\n",
    "installer/launch.ps1": "# launch\n",
    "installer/run-bundled.ps1": "# run bundled\n",
    "installer/run-server.ps1": "# run server\n",
    "installer/uninstall.ps1": "# uninstall\n",
    "installer/END-USER-TERMS.txt": "Terms\n",
    "installer/Start Tactwell.cmd": "@echo off\n",
    "installer/Uninstall Tactwell.cmd": "@echo off\n",
    "installer/mac/install.sh": "# mac only\n",
    "config/ollama/tactwell-fast.Modelfile": "FROM qwen3\n",
    "basil/__init__.py": "",
    "basil/__main__.py": "",
    "basil/release.py": 'VERSION = "0.2.0"\n',
    "hud/dist/index.html": "<!doctype html>\n",
    "hud/package.json": json.dumps({"dependencies": {}}),
    "tests/test_x.py": "",
}
PY_ZIP = ["python.exe", "python314.dll", "python314.zip", "python314._pth", "LICENSE.txt"]


def fake(tmp_path, drop=(), extra=None):
    app = tmp_path / "app"
    for rel, body in {**APP_FILES, **(extra or {})}.items():
        if rel in drop:
            continue
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text(body, encoding="utf-8")
    py = tmp_path / "python.zip"
    with zipfile.ZipFile(py, "w") as z:
        for n in PY_ZIP:
            z.writestr(n, "x")
    (tmp_path / "wheels").mkdir(exist_ok=True)
    inst = tmp_path / "inst"  # what --installer names: Install Tactwell.cmd and installer\ as the app has them
    for rel in APP_FILES:
        if (rel == "Install Tactwell.cmd" or rel.startswith("installer/")) and rel not in drop:
            (inst / rel).parent.mkdir(parents=True, exist_ok=True)
            (inst / rel).write_text(APP_FILES[rel], encoding="utf-8")
    return app, py


def build(br, tmp_path, app, py, installer="inst", out="out.zip", **kw):
    kw.setdefault("voice", False)  # these fake apps ship no packages; the voice's own tests are at the end
    return br.build(str(app), str(py), br.sha256_file(str(py)), str(tmp_path / "wheels"),
                    str(tmp_path / installer) if installer else None, str(tmp_path / out), report=lambda *a: None, **kw)


def test_a_full_fake_app_builds_and_the_zip_has_every_needed_item(tmp_path):
    br = _br()
    app, py = fake(tmp_path)
    build(br, tmp_path, app, py)
    with zipfile.ZipFile(tmp_path / "out.zip") as z:
        names = {n.split("/", 1)[1] for n in z.namelist()}
    for rel, _why in br.REQUIRED_IN_ZIP:
        rel = rel.replace("{app}", "Tactwell")
        if rel == "runtime/python/Lib/site-packages":
            continue  # an empty folder: this fake app needs no packages, and a zip keeps only files
        assert rel in names or any(n.startswith(rel + "/") for n in names), rel


@pytest.mark.parametrize("gone", ["start.ps1", "installer/install.ps1", "installer/END-USER-TERMS.txt",
                                  "config/ollama/tactwell-fast.Modelfile", "basil/__main__.py", ".env.example"])
def test_a_zip_missing_a_needed_file_fails_the_build(tmp_path, gone):
    br = _br()
    app, py = fake(tmp_path, drop=[gone])
    with pytest.raises(br.BuildError, match="missing what a new PC needs") as err:
        build(br, tmp_path, app, py)
    assert gone in str(err.value)
    assert not (tmp_path / "out.zip").exists()  # nothing written


def test_a_file_the_code_names_must_ship_when_the_source_has_it(tmp_path):
    br = _br()
    # basil/maps.py reads maps/zones.json from the app folder, but maps/ isn't one of the folders the build copies
    app, py = fake(tmp_path, extra={"basil/maps.py": 'from pathlib import Path\nROOT = Path(".")\n'
                                                     'ZONES = ROOT / "maps" / "zones.json"\n',
                                    "maps/zones.json": "{}\n"})
    with pytest.raises(br.BuildError) as err:
        build(br, tmp_path, app, py)
    assert "maps/zones.json (named in basil/maps.py" in str(err.value)


def test_files_left_out_on_purpose_and_test_files_do_not_fail_the_build(tmp_path):
    br = _br()
    # "mobile" is a phone number's label in the code and the phone apps' folder in the source: 0.2.3 would not build
    app, py = fake(tmp_path, extra={"basil/watch.py": 'LOCK = "hud/package-lock.json"\nT = "tests/test_x.py"\nL = "mobile"\n',
                                    "hud/package-lock.json": "{}\n", "mobile/README.md": "phone apps\n"})
    build(br, tmp_path, app, py)
    assert "hud/package-lock.json" in br.NOT_SHIPPED_ON_PURPOSE


def test_the_ca_list_is_needed_only_with_the_package_it_comes_from(tmp_path):
    br = _br()
    root = tmp_path / "r"
    app, _py = fake(tmp_path)
    with pytest.raises(br.BuildError) as err:
        br.check_complete(str(root), str(app), ["certifi"])
    assert "certifi/cacert.pem" in str(err.value)
    with pytest.raises(br.BuildError) as err:
        br.check_complete(str(root), str(app), [])
    assert "cacert.pem" not in str(err.value)


VOICE_PYPROJECT = ('[project]\nname = "fake"\ndependencies = []\n'
                   '[project.optional-dependencies]\nvoice-natural = ["onnxruntime>=1.20"]\n')


def test_a_zip_with_the_natural_voice_needs_onnxruntime_and_the_cpp_runtime(tmp_path):
    """The EC2 clean install of 0.2.0 rc3: the zip had no onnxruntime, so the natural voice step couldn't run."""
    br = _br()
    with pytest.raises(br.BuildError) as err:
        br.check_complete(str(tmp_path / "r"), str(fake(tmp_path)[0]), [], voice=True)
    for rel in ("site-packages/onnxruntime/__init__.py", "runtime/python/msvcp140.dll", "runtime/python/msvcp140_1.dll"):
        assert rel in str(err.value), rel
    with pytest.raises(br.BuildError) as err:
        br.check_complete(str(tmp_path / "r"), str(fake(tmp_path)[0]), [])
    assert "onnxruntime" not in str(err.value)


def test_the_voice_is_on_by_default_and_needs_its_wheels_and_the_cpp_runtime(tmp_path):
    br = _br()
    app, py = fake(tmp_path, extra={"pyproject.toml": VOICE_PYPROJECT})
    with pytest.raises(br.BuildError, match="--vc-runtime"):
        build(br, tmp_path, app, py, voice=True)
    vc = tmp_path / "vc"
    vc.mkdir()
    for n in br.VC_RUNTIME:
        (vc / n).write_bytes(b"MZ")
    with pytest.raises(br.BuildError, match="no wheel for.*onnxruntime"):
        build(br, tmp_path, app, py, voice=True, vc_runtime=str(vc))
    assert not (tmp_path / "out.zip").exists()
    assert inspect.signature(br.build).parameters["voice"].default is True
