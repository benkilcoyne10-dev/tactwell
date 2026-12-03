"""A decision is never forgotten by a stray or invisible tap."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Us.tsx").read_text(encoding="utf-8")


def test_the_button_shows_and_asks_first() -> None:
    at = SRC.index("aria-label={`Forget: ${d.what}`}")
    button = SRC[at - 120:at + 330]
    assert "opacity-0" not in button
    assert button.index("window.confirm(`Forget this decision?") < button.index('method: "DELETE"')
