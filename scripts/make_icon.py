"""Draw the app icon (frontend/public/harvionyx.ico) from the app mark in frontend/app/icon.svg.

The mark is an indigo tile with three rising bars and an upward arrow. Pillow cannot read SVG, so the
same shapes are drawn here on a 64x64 grid (the SVG's viewBox) at high resolution, then scaled down to
every Windows icon size (16-256 px). The EXE, its shortcuts and the tray icon all use this file.

    backend\\.venv\\Scripts\\python scripts\\make_icon.py [output.ico]

If the owner's company logo is added later, frontend/scripts/prepare_brand.py replaces this icon.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "frontend" / "public" / "harvionyx.ico"
INDIGO = (79, 70, 229, 255)  # #4f46e5
WHITE = (255, 255, 255, 255)
MASTER = 1024
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)

# Bars from the SVG paths (slanted top, rounded bottom), as (x, y) on the 64-grid.
_BAR = [(0, 50), (0, 38), (0.6, 36.2), (2, 35), (7, 32), (7, 50), (6.4, 51.4), (5, 52), (2, 52), (0.6, 51.4)]
BARS = [[(x + dx, y - dy) for x, y in _BAR] for dx, dy in ((14, 0), (27, 6), (40, 12))]
# The trend line: two cubic Bezier segments, then the arrow head.
CURVES = [((12, 31), (22, 31), (26, 18), (36, 16)), ((36, 16), (42, 15), (46, 14), (50, 11))]
ARROW = [(43, 9.5), (51.5, 10), (48.5, 18)]
STROKE = 3.2


def _bezier(p0, p1, p2, p3, steps: int = 48) -> list[tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3
        pts.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return pts


def _stroke(draw: ImageDraw.ImageDraw, pts, scale: float, width: float) -> None:
    """Polyline with round caps and joins."""
    w = width * scale
    xy = [(x * scale, y * scale) for x, y in pts]
    draw.line(xy, fill=WHITE, width=round(w))
    r = w / 2
    for x, y in xy:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)


def draw_mark(size: int = MASTER) -> Image.Image:
    s = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=round(14 * s), fill=INDIGO)
    for bar in BARS:
        d.polygon([(x * s, y * s) for x, y in bar], fill=WHITE)
    line = _bezier(*CURVES[0]) + _bezier(*CURVES[1])[1:]
    _stroke(d, line, s, STROKE)
    _stroke(d, ARROW, s, STROKE)
    return img


def make_icon(out: Path = OUT) -> Path:
    master = draw_mark()
    images = [master.resize((n, n), Image.Resampling.LANCZOS) for n in SIZES]
    out.parent.mkdir(parents=True, exist_ok=True)
    images[-1].save(out, format="ICO", sizes=[(n, n) for n in SIZES], append_images=images[:-1])
    return out


if __name__ == "__main__":
    path = make_icon(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
    print(f"Wrote {path}")
