"""Look at Appllama screens the cheap way: fetch their media links (they expire in about an hour) into a research
folder as small JPEGs, and lay them out three to a contact sheet, so one Read shows a whole flow.

    .venv\\Scripts\\python.exe scripts\\appllama_sheet.py hud\\research\\<area>\\img NAME=URL NAME=URL ...

NAME becomes the file name: <app>-<screen_id>-<what>, e.g. habitkit-oth_48ehi-dashboard. Only https links on
appllama.io are fetched (Appllama's media URLs are mcp.appllama.io/media/...). Each screen is kept 1,200 px tall
(about 100 KB; the screen id re-fetches the original), and the sheets land in <folder>\\sheets\\. The fetch itself
costs no credits: the credit was spent on the call that returned the link.
"""
from __future__ import annotations

import io
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw

KEEP_HEIGHT = 1200  # what's stored per screen
SHEET_HEIGHT = 900  # per screen on a sheet: three fit in one readable image
PER_SHEET = 3


def allowed(url: str) -> bool:
    """Only Appllama's own https links."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and (host == "appllama.io" or host.endswith(".appllama.io"))


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "basil-research/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (allowed() checked the scheme and host)
        return r.read()


def save_screen(data: bytes, path: Path) -> Path:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if im.height > KEEP_HEIGHT:
        im = im.resize((round(im.width * KEEP_HEIGHT / im.height), KEEP_HEIGHT), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, quality=85)
    return path


def sheet(paths: list[Path], out: Path, height: int = SHEET_HEIGHT) -> Path:
    """Screens side by side at one height, each with its file name under it."""
    tiles = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        tiles.append((p.stem, im.resize((round(im.width * height / im.height), height), Image.LANCZOS)))
    gap, label = 12, 26
    canvas = Image.new("RGB", (sum(t.width for _, t in tiles) + gap * (len(tiles) + 1), height + label + gap * 2),
                       "#202020")
    draw = ImageDraw.Draw(canvas)
    x = gap
    for name, t in tiles:
        canvas.paste(t, (x, gap))
        draw.text((x + 4, height + gap + 6), name[:60], fill="#f0f0f0")
        x += t.width + gap
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=82)
    return out


def run(folder: Path, pairs: list[str], fetch: Callable[[str], bytes] = _download) -> list[Path]:
    """Fetch each NAME=URL into folder/NAME.jpg, then write folder/sheets/sheet-<first>.jpg per three screens."""
    saved: list[Path] = []
    for pair in pairs:
        name, _, url = pair.partition("=")
        name = "".join(c if c.isalnum() or c in "-_." else "-" for c in name.strip())
        if not name or not allowed(url.strip()):
            print(f"skipped (not an appllama.io https link): {pair[:80]}")
            continue
        try:
            saved.append(save_screen(fetch(url.strip()), folder / f"{name}.jpg"))
        except Exception as e:  # an expired or mistyped link: say so and keep the rest
            print(f"failed: {name}: {e} (links expire in about an hour; re-list the page for a fresh one)")
    sheets = [sheet(saved[i:i + PER_SHEET], folder / "sheets" / f"sheet-{saved[i].stem}.jpg")
              for i in range(0, len(saved), PER_SHEET)]
    for s in sheets:
        print(s)
    return sheets


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    run(Path(sys.argv[1]), sys.argv[2:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
