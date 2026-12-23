"""A setting is called BASIL_SOMETHING in the code and in .env. No message a person can read says it that way."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTING = re.compile(r"BASIL_[A-Z]")


def _shown(path: Path) -> list[str]:
    """Text with a space in it that is not a docstring: messages, errors, spoken lines."""
    tree = ast.parse(path.read_bytes())
    doc = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    return [f"{path.relative_to(ROOT).as_posix()}:{n.lineno} {n.value[:80]}" for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc
            and (" " in n.value.strip() or "=" in n.value) and SETTING.search(n.value)
            and "BASIL_PIN_HASH=" not in n.value]  # that one is the line to paste into .env


def test_no_message_shows_a_setting_name() -> None:
    assert [line for p in sorted((ROOT / "basil").rglob("*.py")) for line in _shown(p)] == []


def test_the_installer_does_not_say_one() -> None:
    said = [line.strip() for p in sorted((ROOT / "installer").glob("*.ps1")) for line in p.read_text("utf-8").splitlines()
            if re.match(r"\s*(?:Say|Write-Host|Invoke-Change) ", line) and SETTING.search(line)]
    assert said == []


def test_no_screen_shows_one() -> None:
    found = []
    for p in sorted((ROOT / "hud" / "src").rglob("*.tsx")):
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", p.read_text("utf-8"), flags=re.S)
        found += [f"{p.name}: {line.strip()[:80]}" for line in code.splitlines() if SETTING.search(line)]
    assert found == []
