"""Bundle budget: fail when the HUD's built JavaScript grows past a set size, so the phone stays fast as
features land every night.

The entry bundle (the script index.html loads) is what every visit pays for, so it gets the tight budget;
each lazy page chunk gets its own. Sizes are measured raw and gzipped (level 9, close to what the browser
downloads). Run after `npm run build`:

    .venv\\Scripts\\python.exe scripts\\bundle_budget.py

Raising a budget is a deliberate choice: change it here with a note in CHANGELOG_AUTO.md saying why.
"""
from __future__ import annotations

import gzip
import re
import sys
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "hud" / "dist"
# Baseline: entry 439 KB raw / 134 KB gzip, largest lazy chunk 8.7 KB gzip, all JS 621 KB raw.
# Total_raw 800 -> 820 KB for a lazy-loaded chunk (805 KB with it). The entry budgets the
# phone pays on first paint are unchanged; no dead code was left to trim (react-dom alone is 202 KB).
# HUD 2.0: total_raw 820 -> 840 KB for Today's week strip, glance tiles, vital tiles and timeline (825 KB
# with them). The entry the phone pays on first paint went DOWN, 149.5 -> 144.9 KB gzip, because Needs you, the habits
# dock and the inbox sheet moved to their own lazy chunk (TodayMore).
# Later: total_raw 840 -> 1000 KB. The total is every page's code, and a
# page's chunk only downloads when that page is opened, so it isn't what the phone waits for; the entry budgets above
# are, and they stay. The server now also sends each file brotli-compressed (about a third of these raw sizes) and
# lets the phone keep it for good (hud/scripts/precompress.mjs, basil/server.py ASSET_CACHE).
# build_raw is the WHOLE current build, everything index.html reaches: every JS chunk, every
# stylesheet (index CSS + lazy pages' CSS) and index.html itself. It measured 1,019 KB in 50 files (JS 903 + CSS 115
# + HTML 1.2) after Tailwind was scoped to src/. The ceiling sits just above that so the current build passes and
# nothing can grow it further; TARGET_BUILD is the goal the roadmap item works down to (1000 KB). Lower the ceiling as
# the build shrinks; never raise it silently.
# Then: build_raw and TARGET_BUILD 1,000 -> 1,020 KB, for the highlights reel and
# mission cards. Entry budgets unchanged.
# Then (Dec 7 2026, the owner's yes): build_raw and TARGET_BUILD 1,020 -> 1,024 KB, for the live sample house on Home
# (1,021.9 KB with it). It loads with the Home page only; entry budgets unchanged.
# Then (Dec 7 2026 evening, the owner's yes): build_raw and TARGET_BUILD 1,024 -> 1,536 KB (1.5 MB), room for the 0.1.5
# HUD work and the avatar guide. Entry budgets (150 KB gzip) unchanged.
# Then (same evening, the owner's yes): total_raw, all JS, 1,000 -> 2,000 KB, and on the owner's "make them the same" build_raw
# and TARGET_BUILD 1,536 -> 2,000 KB too. Entry budgets unchanged.
BUDGET = {"entry_gzip": 150_000, "entry_raw": 500_000, "chunk_gzip": 40_000, "total_raw": 2_000_000,
          "build_raw": 2_000_000}
# 999.4 KB in 51 files, so build_raw dropped to the 1,000 KB target. The cuts: the build slims
# Tailwind's CSS for current Chrome (hud/scripts/cssslim.mjs: color-mix and @property fallbacks, stale -webkit- copies,
# spaces after commas; 115 -> 95 KB), Today's mood line no longer pulls the whole Us page into the entry (482 -> 463 KB
# raw, 148.8 -> 144.1 KB gzip) and module preloading is off (-2.7 KB). A feature that needs room
# trims something first.
TARGET_BUILD = 2_000_000


def reachable(dist: Path, entry: Path) -> list[Path]:
    """The current build's scripts: the entry and every chunk it loads, transitively. The previous build's files
    stay in dist on purpose (a phone still running it loads its lazy pieces from them) but aren't this build."""
    assets = {p.name: p for p in (dist / "assets").glob("*.js")}
    seen, todo = {entry.name}, [entry]
    while todo:
        text = todo.pop().read_text(encoding="utf-8", errors="ignore")
        for name in re.findall(r"[\w.-]+\.js", text):
            if name in assets and name not in seen:
                seen.add(name)
                todo.append(assets[name])
    return sorted(assets[n] for n in seen if n in assets)


def measure(dist: Path = DIST) -> dict[str, object]:
    html = (dist / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<script[^>]+type="module"[^>]+src="/?([^"]+\.js)"', html) or re.search(r'src="/?(assets/[^"]+\.js)"', html)
    if not m:
        raise ValueError("index.html has no entry script")
    entry = dist / m.group(1)
    chunks = reachable(dist, entry)
    def gz(p: Path) -> int:
        return len(gzip.compress(p.read_bytes(), 9))
    lazy = [{"name": p.name, "raw": p.stat().st_size, "gzip": gz(p)} for p in chunks if p != entry]
    css = stylesheets(dist, html, chunks)
    total_raw = sum(p.stat().st_size for p in chunks)
    css_raw = sum(p.stat().st_size for p in css)
    html_raw = len(html.encode("utf-8"))
    return {"entry": entry.name, "entry_raw": entry.stat().st_size, "entry_gzip": gz(entry),
            "chunks": lazy, "total_raw": total_raw,
            "css": [{"name": p.name, "raw": p.stat().st_size} for p in css], "css_raw": css_raw, "html_raw": html_raw,
            "build_raw": total_raw + css_raw + html_raw, "files": len(chunks) + len(css) + 1}


def stylesheets(dist: Path, html: str, chunks: list[Path]) -> list[Path]:
    """The current build's CSS: what index.html links plus what any reachable chunk loads (a lazy page's own CSS).
    Older builds' stylesheets stay in dist for open phones but aren't counted."""
    assets = {p.name: p for p in (dist / "assets").glob("*.css")}
    names = set(re.findall(r"[\w.-]+\.css", html))
    for p in chunks:
        names.update(re.findall(r"[\w.-]+\.css", p.read_text(encoding="utf-8", errors="ignore")))
    return sorted(assets[n] for n in names if n in assets)


def over_budget(m: dict[str, object], budget: dict[str, int] = BUDGET) -> list[str]:
    """Plain-language reasons the build is over budget (empty when it fits)."""
    out = []
    if m["entry_gzip"] > budget["entry_gzip"]:  # type: ignore[operator]
        out.append(f"entry {m['entry']} is {m['entry_gzip'] / 1000:.1f} KB gzipped (budget {budget['entry_gzip'] / 1000:.0f} KB)")
    if m["entry_raw"] > budget["entry_raw"]:  # type: ignore[operator]
        out.append(f"entry {m['entry']} is {m['entry_raw'] / 1000:.0f} KB raw (budget {budget['entry_raw'] / 1000:.0f} KB)")
    for c in m["chunks"]:  # type: ignore[attr-defined]
        if c["gzip"] > budget["chunk_gzip"]:
            out.append(f"chunk {c['name']} is {c['gzip'] / 1000:.1f} KB gzipped (budget {budget['chunk_gzip'] / 1000:.0f} KB)")
    if m["total_raw"] > budget["total_raw"]:  # type: ignore[operator]
        out.append(f"all JS is {m['total_raw'] / 1000:.0f} KB raw (budget {budget['total_raw'] / 1000:.0f} KB)")
    if "build_raw" in budget and m.get("build_raw", 0) > budget["build_raw"]:  # type: ignore[operator]
        out.append(f"the whole build (JS + CSS + HTML) is {m['build_raw'] / 1000:.0f} KB raw "  # type: ignore[operator]
                   f"(budget {budget['build_raw'] / 1000:.0f} KB)")
    return out


def main() -> int:
    m = measure()
    problems = over_budget(m)
    lazy_gzip = sum(c["gzip"] for c in m["chunks"])  # type: ignore[attr-defined]
    print(f"entry {m['entry']}: {m['entry_raw'] / 1000:.0f} KB raw, {m['entry_gzip'] / 1000:.1f} KB gzip · "
          f"{len(m['chunks'])} lazy chunks · all JS {m['total_raw'] / 1000:.0f} KB "  # type: ignore[arg-type]
          f"({(m['entry_gzip'] + lazy_gzip) / 1000:.0f} KB gzip)")  # type: ignore[operator]
    print(f"whole build: {m['build_raw'] / 1000:.0f} KB in {m['files']} files (JS {m['total_raw'] / 1000:.0f} KB, "  # type: ignore[operator]
          f"CSS {m['css_raw'] / 1000:.0f} KB, HTML {m['html_raw'] / 1000:.1f} KB) · budget "  # type: ignore[operator]
          f"{BUDGET['build_raw'] / 1000:.0f} KB · target {TARGET_BUILD / 1000:.0f} KB")
    for p in problems:
        print("OVER BUDGET:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
