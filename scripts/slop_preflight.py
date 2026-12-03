"""Appllama's mechanical slop pre-flight over the HUD source (hud/DESIGN.md, "Pre-flight").

    .venv\\Scripts\\python.exe scripts\\slop_preflight.py

Read-only. Counts what Appllama's anti-slop laws ban outside the token file: raw hex colors, corner-radius classes
off a single scale, emoji in the source, gradients, and backdrop blur. Run it before and after a HUD slice and put
both counts in the changelog; a failed count is a fix, not a judgment call.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "hud" / "src"
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
TYPOGRAPHIC = set("★☆✓✔✕✗")  # The user's roadmap stars and check marks are type, not emoji icons
RADIUS = re.compile(r"\brounded(?:-(?:t|b|l|r|tl|tr|bl|br|s|e|ss|se|es|ee))?(?:-\[[^\]]+\]|-(?:xs|sm|md|lg|xl|2xl|3xl|4xl|full|none))?(?![\w\[-])")
COMMENT = re.compile(r"^\s*(?://|/\*|\*)")
SCALE = {"xs", "md", "lg", "xl", "2xl", "3xl", "full", "none"}  # index.css @theme --radius-*; DESIGN.md "Radius"
TOKEN_FILES = {"tokens.ts"}  # the one TS file allowed to spell colors (it mirrors index.css)


def off_scale(cls: str) -> bool:
    """A radius class off the stated scale: an arbitrary value, a bare `rounded`, or a size not in SCALE."""
    size = cls.rsplit("-", 1)[-1] if cls != "rounded" else ""
    return "[" in cls or size not in SCALE or cls.count("-") == 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    files = [p for p in sorted(ROOT.rglob("*.ts*")) if "test" not in p.name and p.suffix in (".ts", ".tsx")]
    hexes: Counter[str] = Counter()
    radii: Counter[str] = Counter()
    emoji: Counter[str] = Counter()
    gradients: Counter[str] = Counter()
    blurs: Counter[str] = Counter()
    for p in files:
        text = p.read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not COMMENT.match(line))
        if p.name not in TOKEN_FILES:
            for h in re.findall(r"#[0-9a-fA-F]{6}\b", code):
                hexes[h.lower()] += 1
        for r in RADIUS.findall(code):
            radii[r] += 1
        if n := len([c for c in EMOJI.findall(text) if c not in TYPOGRAPHIC]):
            emoji[p.name] += n
        if n := len(re.findall(r"gradient\(|bg-gradient|from-\[|via-\[", text)):
            gradients[p.name] += n
        if n := len(re.findall(r"backdrop-blur|backdrop-filter", text)):
            blurs[p.name] += n
    print(f"raw hex colors in components: {len(hexes)} distinct (target: tokens only)")
    print("   ", ", ".join(f"{h}×{n}" for h, n in hexes.most_common(12)))
    off = Counter({r: n for r, n in radii.items() if off_scale(r)})
    print(f"corner-radius classes: {len(radii)} distinct, {len(off)} off the scale (target: 0 off the scale)")
    print("   ", ", ".join(f"{r}×{n}" for r, n in (off or radii).most_common(14)))
    print(f"emoji in source: {sum(emoji.values())} in {len(emoji)} files (target: 0 in chrome)")
    print("   ", ", ".join(f"{f}×{n}" for f, n in emoji.most_common(10)))
    print(f"gradients: {sum(gradients.values())} in {len(gradients)} files (target: only with a stated reason)")
    print("   ", ", ".join(f"{f}×{n}" for f, n in gradients.most_common(8)))
    print(f"backdrop blur: {sum(blurs.values())} in {len(blurs)} files (target: overlays only)")
    print("   ", ", ".join(f"{f}×{n}" for f, n in blurs.most_common(8)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
