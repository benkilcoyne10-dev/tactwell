"""With "reduce motion" on, rings, sheets and the house map hold still."""
from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "hud" / "src"


def test_one_rule_stills_every_css_animation_and_transition() -> None:
    css = (SRC / "index.css").read_text(encoding="utf-8")
    rule = re.search(r"@media \(prefers-reduced-motion: reduce\) \{\s*\*, \*::before, \*::after \{([^}]*)\}", css)
    assert rule and "animation-duration" in rule[1] and "transition-duration" in rule[1]


def test_every_svg_animation_is_guarded_since_css_cannot_reach_it() -> None:
    unguarded = [f"{path.name}: {line.strip()[:80]}" for path in SRC.rglob("*.tsx")
                 for line in path.read_text(encoding="utf-8").splitlines()
                 if re.search(r"<animate(Transform|Motion)?[\s>]", line) and "still()" not in line
                 and not line.lstrip().startswith("//")]
    assert unguarded == []
