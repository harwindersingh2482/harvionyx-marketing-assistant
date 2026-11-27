"""Turn the Harvionyx logo image into the files the app uses.

Usage (from the repo root, any Python with Pillow):
    python frontend/scripts/prepare_brand.py path/to/harvionyx-logo.png

Input: the square logo, either version (black on white or white on black). It must be
the H mark above the HARVIONYX wordmark, as in the brand files.

Output in frontend/public/brand/:
    harvionyx-lockup-{white,black}.png    full logo, transparent, trimmed
    harvionyx-mark-{white,black}.png      the H only
    harvionyx-wordmark-{white,black}.png  the HARVIONYX text only
and frontend/public/harvionyx.ico (company icon, e.g. for the desktop EXE).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageOps

OUT = Path(__file__).resolve().parents[1] / "public" / "brand"


def to_alpha(img: Image.Image) -> Image.Image:
    """Logo shape as an alpha mask (255 = ink), whatever the original colours were."""
    gray = ImageOps.grayscale(img.convert("RGB"))
    corners = [gray.getpixel(p) for p in [(0, 0), (gray.width - 1, 0), (0, gray.height - 1),
                                           (gray.width - 1, gray.height - 1)]]
    dark_background = sum(corners) / 4 < 128
    mask = gray if dark_background else ImageOps.invert(gray)
    # Clean anti-aliasing noise from JPEG-ish backgrounds, keep soft edges.
    return mask.point(lambda v: 0 if v < 40 else (255 if v > 215 else int((v - 40) * 255 / 175)))


def split_rows(mask: Image.Image) -> tuple[int, int]:
    """Find the empty band between the H mark and the wordmark; returns (mark_bottom, word_top)."""
    w, h = mask.size
    px = mask.load()
    filled = [any(px[x, y] > 60 for x in range(0, w, 2)) for y in range(h)]
    rows = [y for y in range(h) if filled[y]]
    top, bottom = rows[0], rows[-1]
    best = (0, top, top)
    y = top
    while y <= bottom:
        if not filled[y]:
            start = y
            while y <= bottom and not filled[y]:
                y += 1
            if y - start > best[0]:
                best = (y - start, start, y)
        y += 1
    if best[0] == 0:
        raise SystemExit("Could not find the gap between the H mark and the wordmark.")
    return best[1], best[2]


def save(mask: Image.Image, name: str, pad: int = 4) -> Image.Image:
    box = mask.getbbox()
    mask = mask.crop(box)
    mask = ImageOps.expand(mask, border=pad, fill=0)
    for tone, rgb in (("white", (255, 255, 255)), ("black", (0, 0, 0))):
        im = Image.new("RGBA", mask.size, rgb + (0,))
        im.putalpha(mask)
        im.save(OUT / f"harvionyx-{name}-{tone}.png", optimize=True)
    return mask


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    src = Image.open(sys.argv[1])
    if max(src.size) > 1600:
        src.thumbnail((1600, 1600))
    OUT.mkdir(parents=True, exist_ok=True)
    mask = to_alpha(src)
    mark_bottom, word_top = split_rows(mask)
    save(mask, "lockup", pad=8)
    mark = save(mask.crop((0, 0, mask.width, mark_bottom)), "mark")
    save(mask.crop((0, word_top, mask.width, mask.height)), "wordmark", pad=2)

    # Square icon: white H on black, like the brand's dark version.
    side = max(mark.size) + 24
    icon = Image.new("RGBA", (side, side), (0, 0, 0, 255))
    white = Image.new("RGBA", mark.size, (255, 255, 255, 255))
    icon.paste(white, ((side - mark.width) // 2, (side - mark.height) // 2), mark)
    icon.save(OUT.parent / "harvionyx.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Wrote logo files to {OUT}")


if __name__ == "__main__":
    main()
