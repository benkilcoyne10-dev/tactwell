"""The HUD build id the server reports, so an idle wall tablet reloads into a new build."""
from __future__ import annotations

import os

from basil.hudbuild import build_id


def page(tmp_path, html):
    p = tmp_path / "index.html"
    p.write_text(html, encoding="utf-8")
    return p


def test_entry_script_name_and_rebuilds(tmp_path):
    assert build_id(tmp_path) == ""  # not built
    p = page(tmp_path, '<script type="module" crossorigin src="/assets/index-Byaeu8tJ.js"></script>')
    assert build_id(tmp_path) == "index-Byaeu8tJ.js"
    p.write_text('<script type="module" crossorigin src="/assets/index-NEW12345.js"></script>', encoding="utf-8")
    os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 5))  # a rebuild moves the mtime
    assert build_id(tmp_path) == "index-NEW12345.js"


def test_falls_back_to_a_hash(tmp_path):
    page(tmp_path, "<html><script src='/main.js'></script></html>")
    out = build_id(tmp_path)
    assert out.startswith("sha-") and len(out) == 16


def test_real_build_matches_what_the_hud_reads():
    from basil.server import HUD_DIST

    if (HUD_DIST / "index.html").is_file():
        assert build_id(HUD_DIST).startswith("index-") and build_id(HUD_DIST).endswith(".js")
