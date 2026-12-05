"""The app icons: the Tactwell mark (hud/src/components/TactwellMark.tsx) on a deep tile lit from above, inside the
thin progress ring the start-up animation fills. Writes hud/public/favicon.svg and the PNGs phones need:
apple-touch-icon.png (full bleed: iOS rounds it), icon-192.png and icon-512.png (rounded, transparent corners) and
icon-maskable-512.png (full bleed, everything inside the safe circle).

    .venv\\Scripts\\python.exe scripts\\make_icons.py

The same drawing lives in the HUD as AppMark (hud/src/components/Orb.tsx); change both together.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "hud" / "public"
TOP, INK, GLOW = (18, 34, 27), (6, 6, 7), (134, 214, 176)       # LEAF.tile, T.ink, T.glow in hud/src/tokens.ts
IVORY, SAGE = (238, 241, 242), (157, 181, 154)                        # T.text, T.sage
RING_R, RING_ARC = 0.34, 0.72      # the ring's radius (share of the icon) and how much of it the bright arc covers
CORNER = 0.225                     # rounded icons: corner radius as a share of the side (iOS-like)


def bez(p0, p1, p2, p3, n=60):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def icon(size: int, shape: str = "square", safe: float = 1.0) -> Image.Image:
    """shape: "square" (full bleed) or "rounded"; safe < 1 shrinks the drawing into a maskable safe zone."""
    s = size * 4  # supersample, then scale down
    # the tile: deep basil-gray at the top to ink at the bottom, a soft basil light from above
    col = Image.new("RGB", (1, s))
    for y in range(s):
        t = y / (s - 1)
        col.putpixel((0, y), tuple(int(TOP[i] + (INK[i] - TOP[i]) * t) for i in range(3)))
    img = col.resize((s, s)).convert("RGBA")
    light = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(light).ellipse([s * 0.1, -s * 0.38, s * 0.9, s * 0.42], fill=(*GLOW, 92))
    img = Image.alpha_composite(img, light.filter(ImageFilter.GaussianBlur(s * 0.12)))

    cx, cy = s / 2, s / 2

    def layer(draw, alpha: int, color=GLOW) -> Image.Image:
        """Draw `draw` opaque on its own layer, then blend it in at `alpha` (PIL replaces pixels instead of blending
        when it draws a translucent color straight onto the image)."""
        m = Image.new("L", (s, s), 0)
        draw(ImageDraw.Draw(m))
        top = Image.new("RGBA", (s, s), (*color, 0))
        top.putalpha(m.point(lambda v: v * alpha // 255))
        return Image.alpha_composite(img, top)

    # the ring: a faint full circle and the bright progress arc from the top, clockwise; the arc is a thick
    # pieslice ring (no polyline joints, so no notches) with round end caps
    r, w = s * RING_R * safe, s * 0.013 * safe
    img = layer(lambda dr: dr.ellipse([cx - r, cy - r, cx + r, cy + r], outline=255, width=max(2, int(w))), 46)

    def arc(dr: ImageDraw.ImageDraw) -> None:
        o, i = r + w * 0.8, r - w * 0.8
        dr.pieslice([cx - o, cy - o, cx + o, cy + o], -90, -90 + 360 * RING_ARC, fill=255)
        dr.ellipse([cx - i, cy - i, cx + i, cy + i], fill=0)
        for deg in (-90, -90 + 360 * RING_ARC):
            x, y = cx + r * math.cos(math.radians(deg)), cy + r * math.sin(math.radians(deg))
            dr.ellipse([x - w * 0.8, y - w * 0.8, x + w * 0.8, y + w * 0.8], fill=255)

    img = layer(arc, 225)

    # the mark: TactwellMark's own 32-unit drawing, shrunk to .55 about the centre
    def at(x: float, y: float):
        k = s / 32 * safe
        return (cx + (x - 16) * 0.55 * k, cy + (y - 16) * 0.55 * k)

    def shape_of(*parts):
        """Points of a path given as straight points and cubic curves (four points each), in mark units."""
        out = []
        for part in parts:
            out += bez(*[at(*p) for p in part]) if len(part) == 4 and isinstance(part[0], tuple) else [at(*part)]
        return out

    letter = shape_of(
        (5.5, 5.5), (26.5, 5.5), (26.5, 9.9), (24.9, 9.9), ((24.9, 9.9), (24.5, 8.5), (23.9, 7.9), (22.6, 7.9)), (18, 7.9),
        (18, 24.7), ((18, 24.7), (18, 25.8), (18.5, 26.2), (19.9, 26.3)), (19.9, 27.9), (12.1, 27.9), (12.1, 26.3),
        ((12.1, 26.3), (13.5, 26.2), (14, 25.8), (14, 24.7)), (14, 7.9), (9.4, 7.9),
        ((9.4, 7.9), (8.1, 7.9), (7.5, 8.5), (7.1, 9.9)), (5.5, 9.9))
    img = layer(lambda dr: dr.polygon(letter, fill=255), 255, IVORY)

    vine = shape_of(((12.6, 27), (10, 24), (19.6, 21.6), (16.4, 17.6)), ((16.4, 17.6), (13.8, 14.6), (18.2, 12.3), (20.2, 10.9)))
    leaves = [shape_of(((11.2, 22.4), (12.5, 20.3), (14.4, 20.1), (15.5, 21.2)), ((15.5, 21.2), (14.2, 23.2), (12.3, 23.4), (11.2, 22.4))),
              shape_of(((17.4, 15.3), (18, 13), (19.8, 12.3), (21.1, 13.1)), ((21.1, 13.1), (20.5, 15.4), (18.7, 16.1), (17.4, 15.3)))]

    def climb(dr: ImageDraw.ImageDraw) -> None:
        dr.line(vine, fill=255, width=max(2, int(s / 32 * safe * 0.55 * 1.1)), joint="curve")
        for leaf in leaves:
            dr.polygon(leaf, fill=255)

    img = layer(climb, 255, SAGE)

    if shape == "rounded":
        corners = Image.new("L", (s, s), 0)
        ImageDraw.Draw(corners).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * CORNER), fill=255)
        img.putalpha(corners)
    out = img.resize((size, size), Image.LANCZOS)
    return out if shape == "rounded" else out.convert("RGB")


FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><defs>\
<linearGradient id="b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#12221b"/><stop offset="1" stop-color="#060607"/></linearGradient>\
<radialGradient id="g" cx="16" cy="3" r="17" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#86d6b0" stop-opacity=".36"/><stop offset="1" stop-color="#86d6b0" stop-opacity="0"/></radialGradient>\
</defs>\
<rect width="32" height="32" rx="7.2" fill="url(#b)"/><rect width="32" height="32" rx="7.2" fill="url(#g)"/>\
<circle cx="16" cy="16" r="10.9" fill="none" stroke="#86d6b0" stroke-opacity=".16" stroke-width=".55"/>\
<path d="M16 5.1A10.9 10.9 0 1 1 5.29 18.04" fill="none" stroke="#86d6b0" stroke-opacity=".85" stroke-width=".8" stroke-linecap="round"/>\
<g transform="translate(16 16) scale(.55) translate(-16 -16)">\
<path d="M5.5 5.5h21v4.4h-1.6c-.4-1.4-1-2-2.3-2h-4.6v16.8c0 1.1.5 1.5 1.9 1.6v1.6h-7.8v-1.6c1.4-.1 1.9-.5 1.9-1.6V7.9H9.4c-1.3 0-1.9.6-2.3 2H5.5z" fill="#eef1f2"/>\
<path d="M12.6 27C10 24 19.6 21.6 16.4 17.6C13.8 14.6 18.2 12.3 20.2 10.9" fill="none" stroke="#9db59a" stroke-width="1.1" stroke-linecap="round"/>\
<path d="M11.2 22.4c1.3-2.1 3.2-2.3 4.3-1.2-1.3 2-3.2 2.2-4.3 1.2zM17.4 15.3c.6-2.3 2.4-3 3.7-2.2-.6 2.3-2.4 3-3.7 2.2z" fill="#9db59a"/></g></svg>
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    icon(180).save(OUT / "apple-touch-icon.png")
    icon(192, "rounded").save(OUT / "icon-192.png")
    icon(512, "rounded").save(OUT / "icon-512.png")
    icon(512, safe=0.8).save(OUT / "icon-maskable-512.png")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
