"""Optional packages (python-kasa for Kasa/Tapo, onnxruntime for the Supertonic voice) on each kind of install.

0.1.2 told everyone "pip install python-kasa" / "pip install onnxruntime". The one-click Windows zip, the install
most people use, runs on its own Python (runtime\\python), which has no pip and reads only the packages in the zip,
so that could never work there. The voice download even fetched 267 MB first and only then said to pip install.
In Docker the app's user can't add packages to the image. Each install now gets a sentence that works for it.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pytest

from basil import addons
from basil.__main__ import cmd_voice_download
from basil.config import Settings
from basil.events import EventBus
from basil.hal import tplink
from basil.voice import supertonic

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def zip_python(tmp_path, monkeypatch):
    """Pretend this is the one-click zip's own Python: <folder>/runtime/python/python.exe next to MANIFEST.sha256."""
    exe = tmp_path / "runtime" / "python" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (tmp_path / "MANIFEST.sha256").write_text("", encoding="ascii")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(addons, "in_docker", lambda: False)
    return exe


def test_which_install_is_running(zip_python, tmp_path):
    assert addons.one_zip()
    (tmp_path / "MANIFEST.sha256").unlink()  # a folder that merely has a runtime\python is not the zip
    assert not addons.one_zip()
    assert not addons.one_zip(str(tmp_path / ".venv" / "Scripts" / "python.exe"))


async def test_kasa_on_the_one_click_zip_says_it_cant_be_added(zip_python, monkeypatch):
    monkeypatch.setitem(sys.modules, "kasa", None)  # import fails, as it always does in the zip
    state = str(await tplink.KasaHome(EventBus(), ["192.168.1.30"]).get_state())
    assert "one-click zip" in state and "PowerShell zip" in state
    with pytest.raises(tplink.KasaError) as caught:
        await tplink.add("192.168.1.30", zip_python.parent)
    assert "one-click zip" in str(caught.value) and "Run: pip install" not in str(caught.value)


async def test_kasa_elsewhere_names_this_python(monkeypatch, tmp_path):
    """"pip install" alone lands in whichever Python is first on PATH, not start.ps1's .venv."""
    venv = tmp_path / ".venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(sys, "executable", str(venv))
    monkeypatch.setattr(addons, "in_docker", lambda: False)
    monkeypatch.setitem(sys.modules, "kasa", None)
    with pytest.raises(tplink.KasaError) as caught:
        await tplink.connect("192.168.1.30")
    assert f'"{venv}" -m pip install python-kasa' in str(caught.value)


async def test_kasa_in_docker_points_at_the_image_build(monkeypatch):
    monkeypatch.setattr(addons, "in_docker", lambda: True)
    monkeypatch.setitem(sys.modules, "kasa", None)
    with pytest.raises(tplink.KasaError) as caught:
        await tplink.connect("192.168.1.30")
    assert "EXTRA_PIP=python-kasa" in str(caught.value) and "--build" in str(caught.value)


def test_the_image_takes_the_extra_packages_from_env():
    """What the Docker sentence promises: EXTRA_PIP in .env reaches pip when the image is built, every build."""
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "ARG EXTRA_PIP" in docker and "$EXTRA_PIP" in docker
    assert "EXTRA_PIP: ${EXTRA_PIP:-}" in compose


def test_the_voice_download_on_the_one_click_zip_downloads_nothing(zip_python, tmp_path, monkeypatch, capsys):
    """267 MB, then "one more step: pip install onnxruntime", which the zip can't do: say so before asking."""
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    monkeypatch.setattr(supertonic, "download", lambda *a, **k: pytest.fail("downloaded a voice this install can't run"))
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a: None if name == "onnxruntime" else object())
    assert cmd_voice_download(Settings(supertonic_dir=str(tmp_path / "voice")), argparse.Namespace()) == 1
    assert "one-click zip" in capsys.readouterr().out


def test_hue_pairing_in_the_readme_works_on_the_one_click_zip():
    """There is no "python" with Tactwell in it on a one-click PC: the README gives the zip's own Python."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert r"runtime\python\python.exe -m basil hue-pair" in readme
