"""scripts/appllama_sheet.py: Appllama screens are fetched only from appllama.io, kept small, and laid out three to
a contact sheet (no network: the fetch is a fake)."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from scripts import appllama_sheet as sh


def _png(w: int, h: int, color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def test_only_appllama_https_links_are_allowed() -> None:
    assert sh.allowed("https://mcp.appllama.io/media/abc.webp")
    assert sh.allowed("https://appllama.io/x.png")
    assert not sh.allowed("http://mcp.appllama.io/media/abc.webp")  # not https
    assert not sh.allowed("https://appllama.io.evil.com/x.webp")
    assert not sh.allowed("https://example.com/appllama.io.webp")
    assert not sh.allowed("file:///C:/Windows/win.ini")


def test_screens_are_kept_small_and_laid_out_three_to_a_sheet(tmp_path: Path) -> None:
    fetched: list[str] = []

    def fake(url: str) -> bytes:
        fetched.append(url)
        return _png(1290, 2796, "#336699")

    pairs = [f"app-oth_{i}-screen=https://mcp.appllama.io/media/{i}.webp" for i in range(4)]
    pairs.append("bad=https://example.com/x.webp")
    sheets = sh.run(tmp_path, pairs, fetch=fake)
    assert len(fetched) == 4  # the example.com link was never fetched
    kept = sorted(tmp_path.glob("*.jpg"))
    assert [p.stem for p in kept] == [f"app-oth_{i}-screen" for i in range(4)]
    assert all(Image.open(p).height == sh.KEEP_HEIGHT for p in kept)
    assert [s.name for s in sheets] == ["sheet-app-oth_0-screen.jpg", "sheet-app-oth_3-screen.jpg"]
    first = Image.open(sheets[0])
    assert first.height > sh.SHEET_HEIGHT and first.width > 3 * 400  # three screens side by side


def test_a_dead_link_is_reported_and_the_rest_still_saved(tmp_path: Path, capsys) -> None:
    def fake(url: str) -> bytes:
        if url.endswith("dead.webp"):
            raise OSError("HTTP Error 404: Not Found")
        return _png(100, 200, "green")

    sheets = sh.run(tmp_path, ["a-oth_1-x=https://mcp.appllama.io/media/ok.webp",
                               "b-oth_2-y=https://mcp.appllama.io/media/dead.webp",
                               "c-oth_3-z=https://mcp.appllama.io/media/ok2.webp"], fetch=fake)
    assert sorted(p.stem for p in tmp_path.glob("*.jpg")) == ["a-oth_1-x", "c-oth_3-z"]
    assert len(sheets) == 1 and "failed: b-oth_2-y: HTTP Error 404" in capsys.readouterr().out


def test_names_are_made_safe_for_file_names(tmp_path: Path) -> None:
    sh.run(tmp_path, ["../../evil name=https://mcp.appllama.io/media/a.webp"], fetch=lambda u: _png(10, 20, "red"))
    assert [p.name for p in tmp_path.glob("*.jpg")] == ["..-..-evil-name.jpg"]
    assert not list(tmp_path.parent.parent.glob("evil*"))
