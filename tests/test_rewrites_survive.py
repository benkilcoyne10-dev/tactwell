"""A rewrite that dies half way (crash, full disk) leaves the old file, not half of the new one."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path

import pytest

from basil.__main__ import cmd_set_pin
from basil.cos.privacy import _blank_heard
from basil.voice.local_mic import keep_clip

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def script(name: str):
    spec = importlib.util.spec_from_file_location(f"rewrite_{name}", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def dies(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)


@pytest.mark.parametrize("write", [
    lambda env: cmd_set_pin(None, argparse.Namespace(pin="2468", write=str(env))),
    lambda env: script("set_ha_token").put(env, "tok"),
    lambda env: script("set_ha_token").set_url(env),
])
def test_env_survives(tmp_path: Path, dies: None, write) -> None:
    env = tmp_path / ".env"
    env.write_text("KEEP=1\nHA_URL=x\n", encoding="utf-8")
    with pytest.raises(OSError):
        write(env)
    assert env.read_text(encoding="utf-8") == "KEEP=1\nHA_URL=x\n"
    assert list(tmp_path.iterdir()) == [env]


def test_cloud_voice_env_survives(tmp_path: Path, dies: None) -> None:
    mod = script("cloud_voice")
    mod.ENV = tmp_path / ".env"
    mod.ENV.write_text("KEEP=1\n", encoding="utf-8")
    with pytest.raises(OSError):
        mod.env_set(BASIL_TTS="kokoro")
    assert mod.ENV.read_text(encoding="utf-8") == "KEEP=1\n"


def test_privacy_index_survives(tmp_path: Path, dies: None) -> None:
    index = tmp_path / "index.jsonl"
    old = json.dumps({"heard": "hello"}) + "\n"
    index.write_text(old, encoding="utf-8")
    with pytest.raises(OSError):
        _blank_heard(index, None)
    assert index.read_text(encoding="utf-8") == old


def test_clip_index_survives_its_trim(tmp_path: Path, dies: None) -> None:
    index = tmp_path / "index.jsonl"
    index.write_text("x\n" * 250_000, encoding="utf-8")
    size = index.stat().st_size
    keep_clip(tmp_path, b"wav", {"at": "2026-12-14T11:00:00"}, keep=2)  # swallows the OSError
    assert index.stat().st_size > size  # the new line was appended, nothing was cut off
    assert not list(tmp_path.glob("*.part")) and not list(tmp_path.glob(".*"))
