"""App icon, drawn in code (no image files to ship or trust): a dark tile with the
overlay's lime corner brackets around a bold "R"."""
from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw

from .render import LIME, font

BG = (20, 21, 23, 255)


@lru_cache(maxsize=8)
def app_icon(size: int = 256) -> Image.Image:
    S = 1024  # draw big, then scale down for clean edges
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((24, 24, S - 24, S - 24), radius=210, fill=BG)
    # corner brackets, like the frames drawn around items in game
    m, L, w = 190, 200, 64
    for cx, cy, sx, sy in ((m, m, 1, 1), (S - m, m, -1, 1), (m, S - m, 1, -1), (S - m, S - m, -1, -1)):
        d.rounded_rectangle(_box(cx, cy, cx + sx * L, cy + sy * w), radius=w // 2, fill=LIME)
        d.rounded_rectangle(_box(cx, cy, cx + sx * w, cy + sy * L), radius=w // 2, fill=LIME)
    f = font("Black", 500)
    d.text((S / 2, S / 2 + 10), "R", font=f, fill=(240, 240, 236, 255), anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


def _box(x0, y0, x1, y1):
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def write_ico(path) -> None:
    """Multi-size .ico for the Windows build (python -m robrun_helper.branding out.ico)."""
    app_icon(256).save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    import sys
    write_ico(sys.argv[1] if len(sys.argv) > 1 else "RobRunHelper.ico")
