"""Synthetic inventories for tests that need no game assets.

Icons are random drawings with a transparent background (like MetaForge icons, ~108 px per
cell); inventories are dark grids with rarity-tinted cells, at any cell size, with the icons
scaled the way the game does it (cell / icon = CELL_TO_ICON).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from robrun_helper.detect import CELL_TO_ICON, load_template

ICON_PX = 108
FONT = Path(__file__).parents[1] / "robrun_helper" / "fonts" / "Roboto-Bold.ttf"
TINTS = [(52, 48, 46), (40, 60, 44), (70, 44, 64), (40, 70, 92), (30, 64, 96)]  # BGR cell tints


def make_icon(seed: int, cells=(1, 1)) -> Image.Image:
    rng = np.random.default_rng(seed)
    w, h = ICON_PX * cells[0], ICON_PX * cells[1]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    base = tuple(int(v) for v in rng.integers(60, 255, 3))
    # a body that fills most of the icon, then details
    pts = [(float(rng.uniform(0.05, 0.3) * w if i in (0, 3) else rng.uniform(0.7, 0.95) * w),
            float(rng.uniform(0.05, 0.3) * h if i < 2 else rng.uniform(0.7, 0.95) * h)) for i in range(4)]
    d.polygon(pts, fill=base + (255,), outline=(20, 20, 20, 255))
    for _ in range(int(rng.integers(5, 10))):
        c = tuple(int(v) for v in rng.integers(0, 255, 3)) + (255,)
        x0, y0 = rng.uniform(0.1, 0.7) * w, rng.uniform(0.1, 0.7) * h
        x1, y1 = x0 + rng.uniform(0.1, 0.3) * w, y0 + rng.uniform(0.1, 0.3) * h
        kind = rng.integers(0, 3)
        if kind == 0:
            d.ellipse((x0, y0, x1, y1), fill=c)
        elif kind == 1:
            d.rectangle((x0, y0, x1, y1), fill=c)
        else:
            d.line((x0, y0, x1, y1), fill=c, width=int(rng.integers(3, 9)))
    # like MetaForge icons: cropped to the drawing, about ICON_PX per cell
    return img.crop(img.getchannel("A").getbbox()).resize((w, h), Image.LANCZOS)


def recolor(img: Image.Image, shift: int) -> Image.Image:
    """Same drawing, other colours (like the 14 look-alike safe keys)."""
    a = np.asarray(img).copy()
    hsv = cv2.cvtColor(a[:, :, :3], cv2.COLOR_RGB2HSV)
    hsv[:, :, 0] = (hsv[:, :, 0].astype(int) + shift) % 180
    a[:, :, :3] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    return Image.fromarray(a)


def write_icons(folder: Path, specs: dict[str, tuple[int, tuple[int, int]]]) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for slug, (seed, cells) in specs.items():
        p = folder / f"{slug}.png"
        make_icon(seed, cells).save(p)
        out[slug] = p
    return out


def templates(paths: dict[str, Path], cells: dict[str, tuple[int, int]]):
    return [load_template(s, p, cells[s]) for s, p in paths.items()]


def inventory(cell_px: float, cols: int = 8, rows: int = 6, margin: int = 60, seed: int = 0,
              background=None) -> tuple[np.ndarray, tuple[int, int]]:
    """Empty inventory grid; returns (BGR image, top-left of the grid)."""
    rng = np.random.default_rng(seed)
    W, H = int(cols * cell_px + 2 * margin), int(rows * cell_px + 2 * margin)
    if background is None:
        img = np.zeros((H, W, 3), np.uint8)
        img[:] = (24, 22, 21)
        img = cv2.add(img, rng.integers(0, 6, img.shape, dtype=np.uint8))
    else:
        img = cv2.resize(background, (W, H))
    for r in range(rows):
        for c in range(cols):
            x0, y0 = round(margin + c * cell_px), round(margin + r * cell_px)
            x1, y1 = round(margin + (c + 1) * cell_px), round(margin + (r + 1) * cell_px)
            tint = TINTS[int(rng.integers(0, len(TINTS)))]
            img[y0:y1, x0:x1] = tint
            cv2.rectangle(img, (x0, y0), (x1 - 1, y1 - 1), (88, 86, 84), max(1, round(cell_px / 50)))
    return img, (margin, margin)


def place(img: np.ndarray, origin, cell_px: float, icon: Image.Image, col: int, row: int,
          cells=(1, 1), count: int | None = None) -> tuple[float, float]:
    """Draws the icon on its cells (like the game) and returns the item's centre."""
    cw, ch = cells
    scale = cell_px / (CELL_TO_ICON * ICON_PX)
    bbox = icon.getchannel("A").point(lambda a: 255 if a > 16 else 0).getbbox()
    ic = icon.crop(bbox) if bbox else icon
    nw, nh = max(2, round(ic.width * scale)), max(2, round(ic.height * scale))
    ic = ic.resize((nw, nh), Image.LANCZOS)
    cx = origin[0] + (col + cw / 2) * cell_px
    cy = origin[1] + (row + ch / 2) * cell_px
    base = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).convert("RGBA")
    base.alpha_composite(ic, (round(cx - nw / 2), round(cy - nh / 2)))
    if count:
        d = ImageDraw.Draw(base)
        f = ImageFont.truetype(str(FONT), max(8, round(0.2 * cell_px)))
        tx = origin[0] + (col + cw) * cell_px - 0.08 * cell_px
        ty = origin[1] + (row + ch) * cell_px - 0.06 * cell_px
        d.text((tx, ty), str(count), font=f, fill=(255, 255, 255, 255), anchor="rs",
               stroke_width=1, stroke_fill=(0, 0, 0, 255))
    img[:] = cv2.cvtColor(np.asarray(base.convert("RGB")), cv2.COLOR_RGB2BGR)
    return cx, cy


def icon_scale(cell_px: float) -> float:
    return cell_px / (CELL_TO_ICON * ICON_PX)


def jpeg(img: np.ndarray, q: int = 70) -> np.ndarray:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def world(w: int = 1600, h: int = 900, seed: int = 5) -> np.ndarray:
    """A busy 'game world' picture (no inventory)."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), (70, 110, 90), np.uint8)
    for _ in range(300):
        c = tuple(int(v) for v in rng.integers(20, 240, 3))
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(5, 80)), c, -1)
    for _ in range(80):
        p = rng.integers(0, [w, h], size=(2, 2))
        cv2.line(img, tuple(map(int, p[0])), tuple(map(int, p[1])), tuple(int(v) for v in rng.integers(0, 255, 3)), 3)
    return img
