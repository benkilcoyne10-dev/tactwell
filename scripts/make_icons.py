"""Basil's app icons, HUD 2.0 (hud/DESIGN.md "The mark"): the leaf on a deep tile lit from above in basil, inside the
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
LEAF_DEEP, LEAF_LIGHT, STEM = (22, 92, 48), (138, 217, 135), (79, 140, 79)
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

    # the leaf (the same outline as LeafMark), rotated -28 degrees, centred in the ring
    L = s * 0.255 * safe
    lx, ly = cx, cy + L * 0.2
    ang = math.radians(-28)

    def tf(p):
        x, y = p[0] * L, p[1] * L
        return (lx + x * math.cos(ang) - y * math.sin(ang), ly + x * math.sin(ang) + y * math.cos(ang))

    outline = bez((0, 0.62), (0.62, 0.55), (0.66, -0.38), (0.04, -1)) + bez((0.04, -1), (-0.6, -0.4), (-0.6, 0.52), (0, 0.62))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).polygon([tf(p) for p in outline], fill=255)
    grad = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    gx, gy = tf((0.3, -0.75))
    for i in range(48):  # light from the upper right, deep at the lower left
        t = i / 47
        c = tuple(int(LEAF_DEEP[k] + (LEAF_LIGHT[k] - LEAF_DEEP[k]) * t) for k in range(3))
        rr = L * (2.2 - t * 2.0)
        gd.ellipse([gx - rr, gy - rr, gx + rr, gy + rr], fill=(*c, 255))
    grad.putalpha(mask)
    img = Image.alpha_composite(img, grad)
    vein = (225, 255, 228)
    rib = [tf((math.sin(t * math.pi) * 0.035, 0.62 - t * 1.6)) for t in [i / 30 * 0.97 for i in range(31)]]
    img = layer(lambda dr: dr.line(rib, fill=255, width=max(2, int(L * 0.028)), joint="curve"), 150, vein)

    def veins(dr: ImageDraw.ImageDraw) -> None:
        for k, sp in enumerate((0.16, 0.34, 0.52, 0.7)):
            x0, y0 = math.sin(sp * math.pi) * 0.035, 0.62 - sp * 1.6
            reach = 0.44 - k * 0.07
            for side in (1, -1):
                dr.line([tf((x0, y0)), tf((x0 + side * reach * 0.55, y0 - 0.06)), tf((x0 + side * reach, y0 - (0.28 - k * 0.02)))],
                        fill=255, width=max(1, int(L * 0.016)), joint="curve")

    img = layer(veins, 70, vein)
    img = layer(lambda dr: dr.line([tf((0, 0.6)), tf((-0.03, 0.78)), tf((-0.1, 0.92))], fill=255,
                                   width=max(2, int(L * 0.06)), joint="curve"), 255, STEM)

    if shape == "rounded":
        corners = Image.new("L", (s, s), 0)
        ImageDraw.Draw(corners).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * CORNER), fill=255)
        img.putalpha(corners)
    out = img.resize((size, size), Image.LANCZOS)
    return out if shape == "rounded" else out.convert("RGB")


FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><defs>\
<linearGradient id="b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#12221b"/><stop offset="1" stop-color="#060607"/></linearGradient>\
<radialGradient id="g" cx="16" cy="3" r="17" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#86d6b0" stop-opacity=".36"/><stop offset="1" stop-color="#86d6b0" stop-opacity="0"/></radialGradient>\
<linearGradient id="l" x1="6" y1="26" x2="24" y2="4" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#165c30"/><stop offset=".5" stop-color="#34a052"/><stop offset="1" stop-color="#8ad987"/></linearGradient></defs>\
<rect width="32" height="32" rx="7.2" fill="url(#b)"/><rect width="32" height="32" rx="7.2" fill="url(#g)"/>\
<circle cx="16" cy="16" r="10.9" fill="none" stroke="#86d6b0" stroke-opacity=".16" stroke-width=".55"/>\
<path d="M16 5.1A10.9 10.9 0 1 1 5.29 18.04" fill="none" stroke="#86d6b0" stroke-opacity=".85" stroke-width=".8" stroke-linecap="round"/>\
<g transform="translate(16 16.4) scale(.6) translate(-16 -16) rotate(-28 16 16)">\
<path d="M16 25.5C15.6 27.2 14.8 28.6 13.6 29.6" stroke="#4f8c4f" stroke-width="1.6" stroke-linecap="round" fill="none"/>\
<path d="M16 25.5C25 24.5 25.6 11 16.6 2.5 8 10.8 8 24.5 16 25.5Z" fill="url(#l)"/>\
<path d="M16 25C16.6 18 16.6 10 16.5 4" stroke="#e1ffe4" stroke-opacity=".65" stroke-width=".9" fill="none" stroke-linecap="round"/></g></svg>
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
