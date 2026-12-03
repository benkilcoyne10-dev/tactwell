"""One bad skill file is listed as invalid; it never stops the others loading, or Basil starting. Temp files only."""
from __future__ import annotations

from basil.skills.manager import SkillManager
from basil.skills.registry import ToolRegistry


def _code(name: str, extra: str = "") -> str:
    return (f'SKILL = {{"name": {name}, "description": "d", '
            f'"input_schema": {{"type": "object", "properties": {{}}}}{extra}}}\n'
            "def run(args, tools):\n    return 1\n")


def test_bad_files_are_marked_invalid_and_the_good_one_loads(tmp_path, bus) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "good.py").write_text(_code('"good"'), encoding="utf-8")
    (tmp_path / "ansi.py").write_bytes(b"# caf\xe9\n" + _code('"ansi"').encode())
    (tmp_path / "wide.py").write_text(_code('"wide"'), encoding="utf-16")
    (tmp_path / "nothing.py").write_text(_code('"nothing"', ', "uses_tools": None'), encoding="utf-8")
    (tmp_path / "listname.py").write_text(_code('["x"]'), encoding="utf-8")
    (tmp_path / "textschema.py").write_text(
        'SKILL = {"name": "textschema", "description": "d", "input_schema": "text"}\n'
        "def run(args, tools):\n    return 1\n", encoding="utf-8")
    manager = SkillManager(tmp_path, ToolRegistry(), bus)
    found = manager.scan()
    assert found["good"].status == "pending"
    assert {n: i.status for n, i in found.items() if n != "good"} == {
        n: "invalid" for n in ("ansi", "wide", "nothing", "listname", "textschema")}
    assert not manager.check_for_changes()  # the watcher settles instead of failing every second


def test_an_approvals_file_of_the_wrong_shape_approves_nothing(tmp_path, bus) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "good.py").write_text(_code('"good"'), encoding="utf-8")
    manager = SkillManager(tmp_path, ToolRegistry(), bus)
    manager.approvals_path.write_text("[1, 2]", encoding="utf-8")
    assert manager.scan()["good"].status == "pending"
