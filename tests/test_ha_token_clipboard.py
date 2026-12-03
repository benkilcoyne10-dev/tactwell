"""The Home Assistant token leaves the clipboard once it is saved (security review, SR23)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "set_ha_token", Path(__file__).resolve().parent.parent / "scripts" / "set_ha_token.py")
tool = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
spec.loader.exec_module(tool)  # type: ignore[union-attr]


def run(monkeypatch, tmp_path: Path, pasted: str) -> list[str]:  # type: ignore[no-untyped-def]
    steps: list[str] = []
    monkeypatch.setattr(tool, "ENV", tmp_path / ".env")
    monkeypatch.setattr(tool.sys, "argv", ["set_ha_token.py"])
    monkeypatch.setattr(tool.getpass, "getpass", lambda prompt="": "")
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    monkeypatch.setattr(tool, "clipboard", lambda: pasted)
    monkeypatch.setattr(tool, "clear_clipboard", lambda: steps.append("cleared"))
    tool.main()
    return steps


def test_a_saved_token_is_cleared_and_anything_else_is_left(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    made_up = "a" * 60 + "." + "b" * 60 + "." + "c" * 20
    assert run(monkeypatch, tmp_path, made_up) == ["cleared"]
    assert run(monkeypatch, tmp_path, "just some text") == []
