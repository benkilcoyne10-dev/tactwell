"""Basil's mood colors come from the server (basil/cos/bond.py) and are drawn by the HUD; both must sit on the HUD's
palette (hud/src/tokens.ts), so the Us page, Rewind and the orb never show an off-palette orange or pink."""
from __future__ import annotations

import re
from pathlib import Path

from basil.cos import bond

TOKENS = Path(__file__).resolve().parent.parent / "hud" / "src" / "tokens.ts"


def _tokens() -> tuple[dict[str, str], dict[str, str]]:
    src = TOKENS.read_text(encoding="utf-8")
    t_block = re.search(r"export const T = \{(.*?)\} as const;", src, re.S).group(1)
    t = dict(re.findall(r"(\w+): \"(#[0-9a-f]{6})\"", t_block))
    m_block = re.search(r"export const MOOD[^=]*= \{(.*?)\};", src, re.S).group(1)
    mood = {k.strip('"'): t[v] for k, v in re.findall(r"(\"[^\"]+\"|\w+): T\.(\w+)", m_block)}
    return t, mood


def test_server_moods_match_the_hud_palette():
    t, mood = _tokens()
    assert bond.COLORS == mood
    assert set(bond.COLORS.values()) <= set(t.values())


def test_every_server_feeling_has_a_color():
    _, mood = _tokens()
    assert "glad you're back" in mood and "concerned" in mood
