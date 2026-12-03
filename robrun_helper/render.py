"""Draws the overlay as a transparent RGBA image (Pillow), styled after the game's UI.

Kept free of any window code so it can be previewed and tested anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).with_name("fonts")

# palette (matches the game's dark panels + lime accent)
INK = (14, 15, 16)
PANEL = (22, 23, 25, 228)
PANEL_LINE = (255, 255, 255, 18)
TEXT = (238, 236, 232, 255)
DIM = (150, 148, 144, 255)
FAINT = (96, 95, 92, 255)
LIME = (198, 244, 50, 255)
GOLD = (255, 205, 90, 255)
GOOD = (120, 230, 140, 255)
TIERS = [(500_000, (255, 168, 40)), (150_000, (190, 120, 255)), (0, (90, 225, 130))]
KEY = (70, 190, 255)


def tier_rgb(value: int) -> tuple[int, int, int]:
    return next(c for t, c in TIERS if value >= t)


TIER_KEYS = ("or", "violet", "vert")  # same order as TIERS


def tier_key(value: int) -> str:
    """Crate value -> tier name used in the settings ('or', 'violet', 'vert')."""
    return next(name for name, (t, _) in zip(TIER_KEYS, TIERS) if value >= t)


@lru_cache(maxsize=64)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(FONTS / f"Roboto-{name}.ttf"), max(6, size))
    except OSError:
        return ImageFont.load_default()


def k(v: int) -> str:
    """Compact money: 950, 4.3K, 14K, 1.2M."""
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M".replace(".0M", "M")
    if v >= 10_000:
        return f"{round(v / 1000)}K"
    if v >= 1000:
        return f"{v / 1000:.1f}K".replace(".0K", "K")
    return str(v)


@dataclass
class Box:
    """One recognised item. x, y, w, h is the item's cell area on screen."""
    x: int
    y: int
    w: int
    h: int
    kind: str                     # "set" (collection item), "key", or "price" (price tag only)
    color: tuple[int, int, int] | None = None
    badge: str = ""               # e.g. "150K" for a collection item, "CLÉ" for a key
    price: int = 0                # total value (unit price x stack)
    count: int = 1
    note: str = ""                # line under the item (what a key opens)


@dataclass
class SetRow:
    name: str
    have: int
    need: int
    unit_price: int


@dataclass
class SetView:
    crate_value: int
    gain: int
    rows: list[SetRow] = field(default_factory=list)

    @property
    def done(self) -> int:
        return sum(1 for r in self.rows if r.have >= r.need)


# --------------------------------------------------------------------------- helpers
def _paste(img: Image.Image, layer: Image.Image, x: int, y: int):
    """alpha_composite that tolerates layers hanging off the screen edges."""
    sx, sy = max(0, -x), max(0, -y)
    x, y = max(0, x), max(0, y)
    w = min(layer.width - sx, img.width - x)
    h = min(layer.height - sy, img.height - y)
    if w > 0 and h > 0:
        img.alpha_composite(layer, (x, y), (sx, sy, sx + w, sy + h))


def _text_w(d: ImageDraw.ImageDraw, text: str, f) -> int:
    return int(d.textlength(text, font=f))


def _pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str, f, fg, bg, pad_x: int, pad_y: int,
          radius: int, anchor_right: bool = False) -> tuple[int, int, int, int]:
    tw = _text_w(d, text, f)
    asc, desc = f.getmetrics()
    h = asc + pad_y * 2
    w = tw + pad_x * 2
    if anchor_right:
        x -= w
    d.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=bg)
    d.text((x + pad_x, y + pad_y - 1), text, font=f, fill=fg)
    return x, y, x + w, y + h


def _check(d, x, y, s, color, width):
    d.line([(x, y + s * 0.55), (x + s * 0.38, y + s * 0.9), (x + s, y + s * 0.15)], fill=color, width=width, joint="curve")


def _cross(d, x, y, s, color, width):
    d.line([(x + s * 0.15, y + s * 0.15), (x + s * 0.85, y + s * 0.85)], fill=color, width=width)
    d.line([(x + s * 0.85, y + s * 0.15), (x + s * 0.15, y + s * 0.85)], fill=color, width=width)


def _half(d, x, y, s, color, width):
    d.ellipse((x + 1, y + 1, x + s - 1, y + s - 1), outline=color, width=width)
    d.pieslice((x + 1, y + 1, x + s - 1, y + s - 1), 90, 270, fill=color)


@lru_cache(maxsize=512)
def _pill_sprite(text: str, face: str, size: int, fg: tuple, bg: tuple, pad_x: int, pad_y: int, radius: int) -> Image.Image:
    """A pill drawn once and reused (prices and badges repeat a lot from one frame to the next)."""
    f = font(face, size)
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = _text_w(tmp, text, f)
    asc, _ = f.getmetrics()
    w, h = tw + pad_x * 2, asc + pad_y * 2
    img = Image.new("RGBA", (w + 1, h + 1), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w, h), radius=radius, fill=bg)
    d.text((pad_x, pad_y - 1), text, font=f, fill=fg)
    return img


def _pill_at(img: Image.Image, x: int, y: int, text: str, face: str, size: int, fg, bg, pad_x: int, pad_y: int,
             radius: int, anchor_right: bool = False):
    sp = _pill_sprite(text, face, size, tuple(fg), tuple(bg), pad_x, pad_y, radius)
    if anchor_right:
        x -= sp.width - 1
    _paste(img, sp, x, y)


# --------------------------------------------------------------------------- items
@lru_cache(maxsize=128)
def _glow(w: int, h: int, c: tuple, u: float) -> Image.Image:
    """Blurred frame around a highlighted item. Blurring is the slow part of drawing,
    and boxes come back with the same size and colour, so each one is made once."""
    r = max(3, round(6 * u))
    pad = round(14 * u)
    glow = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle((pad, pad, pad + w, pad + h), radius=r + 2, outline=c + (200,),
                                           width=max(3, round(5 * u)))
    return glow.filter(ImageFilter.GaussianBlur(6 * u))


@lru_cache(maxsize=16)
def _shadow(W: int, H: int, u: float) -> Image.Image:
    shadow = Image.new("RGBA", (W + 40, H + 40), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((20, 24, W + 20, H + 24), radius=round(10 * u), fill=(0, 0, 0, 140))
    return shadow.filter(ImageFilter.GaussianBlur(10))


def _draw_item(img: Image.Image, b: Box, u: float):
    d = ImageDraw.Draw(img)
    r = max(3, round(6 * u))
    x0, y0, x1, y1 = b.x + 2, b.y + 2, b.x + b.w - 2, b.y + b.h - 2

    if b.kind in ("set", "key") and b.color:
        c = b.color
        # soft glow around the cells
        pad = round(14 * u)
        _paste(img, _glow(b.w, b.h, tuple(c), u), b.x - pad, b.y - pad)
        # tint + crisp frame
        d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=c + (34,), outline=c + (255,), width=max(2, round(2.5 * u)))
        # corner ticks give it a "scanner" look
        t = round(12 * u)
        lw = max(2, round(3.5 * u))
        for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            d.line([(cx, cy + dy * t), (cx, cy), (cx + dx * t, cy)], fill=(255, 255, 255, 235), width=lw)
        # badge on the top edge
        if b.badge:
            _pill_at(img, x0 + round(6 * u), y0 - round(9 * u), b.badge, "BlackItalic", round(12 * u), INK + (255,),
                     c + (255,), round(6 * u), round(2 * u), round(4 * u))

    if b.price:
        txt = k(b.price)
        fg = GOLD if b.price >= 10_000 else TEXT
        _pill_at(img, x1 - round(4 * u), y0 + round(4 * u), "$" + txt, "Bold", round(11 * u), fg, (10, 10, 11, 200),
                 round(5 * u), round(2 * u), round(4 * u), anchor_right=True)

    if b.note:
        _pill_at(img, x0, y1 + round(5 * u), b.note, "Medium", round(11 * u), TEXT, (10, 10, 11, 225),
                 round(7 * u), round(3 * u), round(4 * u))


# --------------------------------------------------------------------------- panel
def _draw_panel(img: Image.Image, sets: list[SetView], x: int, y: int, u: float):
    if not sets:
        return
    W = round(360 * u)
    pad = round(16 * u)
    f_title = font("BlackItalic", round(20 * u))
    f_sub = font("Medium", round(11 * u))
    f_crate = font("BlackItalic", round(15 * u))
    f_row = font("Medium", round(12 * u))
    f_small = font("Bold", round(11 * u))
    row_h = round(21 * u)
    head_h = round(50 * u)
    block_head = round(46 * u)
    gap = round(12 * u)

    H = pad + head_h + sum(block_head + len(s.rows) * row_h + gap for s in sets) + round(4 * u)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=round(10 * u), fill=PANEL, outline=PANEL_LINE, width=1)

    # header
    d.rectangle((0, pad, round(4 * u), pad + round(26 * u)), fill=LIME)
    d.text((pad, pad - round(4 * u)), "COLLECTIONS", font=f_title, fill=TEXT)
    total_gain = sum(s.gain for s in sets if s.done == len(s.rows))
    sub = f"{len(sets)} set{'s' if len(sets) > 1 else ''} à l'écran"
    if total_gain:
        sub += f"  ·  +${k(total_gain)} prêts à emballer"
    d.text((pad, pad + round(22 * u)), sub, font=f_sub, fill=DIM)

    cy = pad + head_h
    for s in sets:
        c = tier_rgb(s.crate_value)
        n = len(s.rows)
        done = s.done
        bh = block_head + n * row_h
        d.rounded_rectangle((pad - round(6 * u), cy - round(6 * u), W - pad + round(6 * u), cy + bh - round(2 * u)),
                            radius=round(6 * u), fill=(255, 255, 255, 9))
        d.rectangle((pad - round(6 * u), cy - round(6 * u), pad - round(3 * u), cy + bh - round(2 * u)), fill=c + (255,))
        # crate line
        d.text((pad + round(4 * u), cy - round(3 * u)), f"CAISSE ${k(s.crate_value)}", font=f_crate, fill=c + (255,))
        gain = f"+${k(s.gain)}"
        d.text((W - pad - _text_w(d, gain, f_small), cy), gain, font=f_small, fill=GOOD)
        # segmented progress bar
        by = cy + round(22 * u)
        bx0, bx1 = pad + round(4 * u), W - pad
        seg_gap = round(4 * u)
        seg_w = (bx1 - bx0 - seg_gap * (n - 1)) / n
        for i, row in enumerate(s.rows):
            sx = bx0 + i * (seg_w + seg_gap)
            frac = min(1.0, row.have / row.need)
            d.rounded_rectangle((sx, by, sx + seg_w, by + round(6 * u)), radius=round(3 * u), fill=(255, 255, 255, 30))
            if frac > 0:
                d.rounded_rectangle((sx, by, sx + max(seg_w * frac, round(6 * u)), by + round(6 * u)),
                                    radius=round(3 * u), fill=c + (255,) if frac >= 1 else c + (150,))
        # item rows
        ry = cy + block_head - round(10 * u)
        icon = round(11 * u)
        lw = max(2, round(2 * u))
        for row in s.rows:
            ok = row.have >= row.need
            ix, iy = pad + round(6 * u), ry + round(4 * u)
            if ok:
                _check(d, ix, iy, icon, c + (255,), lw)
            elif row.have:
                _half(d, ix, iy, icon, c + (255,), max(1, lw - 1))
            else:
                _cross(d, ix, iy, icon, FAINT, lw)
            name = row.name if row.need == 1 else f"{row.name}  {min(row.have, row.need)}/{row.need}"
            d.text((ix + icon + round(9 * u), ry), name, font=f_row, fill=TEXT if row.have else DIM)
            price = f"${k(row.unit_price)}" + ("/u" if row.need > 1 else "")
            d.text((W - pad - _text_w(d, price, f_small), ry + 1), price, font=f_small, fill=DIM if row.have else FAINT)
            ry += row_h
        cy += bh + gap

    # drop shadow
    _paste(img, _shadow(W, H, u), x - 20, y - 20)
    _paste(img, layer, x, y)


# --------------------------------------------------------------------------- raided bases (map)
@dataclass
class MapMark:
    """A raided base on the map. x, y: screen position of the base."""
    x: int
    y: int
    color: tuple[int, int, int]
    progress: float          # 0 right after the raid -> 1 when the delay is over
    title: str               # "Base 3"
    sub: str                 # "il y a 12 min" / "raidable ?"
    count: int = 1           # >1: an area with several raided bases (zoomed-out map)


@dataclass
class MapPanel:
    title: str
    sub: str
    rows: list = field(default_factory=list)   # (name, short time, colour, done)


@lru_cache(maxsize=64)
def _mark_sprite(color: tuple, progress_step: int, done: bool, u100: int, count: int = 1) -> Image.Image:
    """The round marker (glow, ring, progress arc, icon). Cached: only ~40 distinct looks."""
    u = u100 / 100
    R = round(18 * u)                 # disc radius
    pad = round(14 * u)
    S = 2 * (R + pad)
    big = 3                           # supersampling for smooth circles
    im = Image.new("RGBA", (S * big, S * big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S * big // 2
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((c - (R + 6 * u) * big, c - (R + 6 * u) * big, c + (R + 6 * u) * big, c + (R + 6 * u) * big),
                                 fill=color + (120,))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(7 * u * big)))
    r = R * big
    d.ellipse((c - r, c - r, c + r, c + r), fill=(16, 17, 18, 240), outline=color + (255,), width=round(2.5 * u * big))
    if not done:
        ra = r + round(5 * u * big)
        d.arc((c - ra, c - ra, c + ra, c + ra), 0, 360, fill=(255, 255, 255, 40), width=round(3 * u * big))
        if progress_step:
            d.arc((c - ra, c - ra, c + ra, c + ra), -90, -90 + 360 * progress_step / 24, fill=color + (255,),
                  width=round(3 * u * big))
    if count > 1:
        d.text((c, c + big), str(count), font=font("Black", round(17 * u * big)), fill=color + (255,), anchor="mm")
    elif not done:
        _cross(d, c - r * 0.45, c - r * 0.45, r * 0.9, color + (255,), round(3 * u * big))
    else:
        _check(d, c - r * 0.48, c - r * 0.45, r * 0.96, color + (255,), round(3.2 * u * big))
    return im.resize((S, S), Image.LANCZOS)


def _draw_mark(img: Image.Image, m: MapMark, u: float):
    done = m.progress >= 1
    sprite = _mark_sprite(tuple(m.color), min(24, round(m.progress * 24)), done, round(u * 100), m.count)
    _paste(img, sprite, m.x - sprite.width // 2, m.y - sprite.height // 2)
    d = ImageDraw.Draw(img)
    f1, f2 = font("Bold", round(15 * u)), font("Medium", round(13 * u))
    tw = max(_text_w(d, m.title, f1), _text_w(d, m.sub, f2))
    x0 = m.x + round(30 * u)
    h = round(44 * u)
    y0 = m.y - h // 2
    w = tw + round(24 * u)
    if x0 + w > img.width - 4:                      # no room on the right: put the label on the left
        x0 = m.x - round(30 * u) - w
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=round(8 * u), fill=(16, 17, 18, 228),
                        outline=m.color + (110,), width=1)
    d.rectangle((x0, y0 + round(7 * u), x0 + max(2, round(3 * u)), y0 + h - round(7 * u)), fill=m.color + (255,))
    d.text((x0 + round(12 * u), y0 + round(5 * u)), m.title, font=f1, fill=TEXT)
    d.text((x0 + round(12 * u), y0 + round(24 * u)), m.sub, font=f2, fill=(m.color + (255,)) if done else DIM)


def _draw_map_panel(img: Image.Image, p: MapPanel, x: int, y: int, u: float):
    rows = p.rows[:8]
    f_t, f_s, f_r = font("Black", round(18 * u)), font("Medium", round(11.5 * u)), font("Bold", round(12.5 * u))
    pad = round(14 * u)
    row_h = round(24 * u)
    w = round(250 * u)
    h = pad + round(46 * u) + row_h * len(rows) + (round(20 * u) if len(p.rows) > len(rows) else 0) + pad // 2
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=round(10 * u), fill=PANEL, outline=PANEL_LINE, width=1)
    d.rectangle((0, pad, round(4 * u), pad + round(22 * u)), fill=LIME)
    d.text((pad + round(2 * u), pad - round(2 * u)), p.title, font=f_t, fill=TEXT)
    d.text((pad + round(2 * u), pad + round(22 * u)), p.sub, font=f_s, fill=DIM)
    yy = pad + round(46 * u)
    for name, when, color, done in rows:
        dot = round(8 * u)
        d.ellipse((pad, yy + round(5 * u), pad + dot, yy + round(5 * u) + dot), fill=color + (255,))
        d.text((pad + round(16 * u), yy), name, font=f_r, fill=TEXT)
        d.text((w - pad, yy), when, font=f_s if not done else f_r, fill=(color + (255,)) if done else DIM, anchor="ra")
        yy += row_h
    if len(p.rows) > len(rows):
        d.text((pad, yy), f"+ {len(p.rows) - len(rows)} autres (F1 › Raids)", font=f_s, fill=FAINT)
    shadow = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((20, 24, w + 20, h + 24), radius=round(10 * u), fill=(0, 0, 0, 120))
    _paste(img, shadow.filter(ImageFilter.GaussianBlur(10)), x - 20, y - 20)
    _paste(img, layer, x, y)


def _draw_hint(img: Image.Image, text: str, u: float):
    d = ImageDraw.Draw(img)
    f = font("Medium", round(12 * u))
    tw = _text_w(d, text, f)
    h = round(28 * u)
    x0 = (img.width - tw) // 2 - round(16 * u)
    y0 = round(62 * u)  # under the toast line, away from the map's own buttons
    d.rounded_rectangle((x0, y0, x0 + tw + round(32 * u), y0 + h), radius=h // 2, fill=(16, 17, 18, 215))
    d.text((img.width // 2, y0 + h // 2), text, font=f, fill=DIM, anchor="mm")


# --------------------------------------------------------------------------- toast
def _draw_status(img: Image.Image, text: str, color, u: float):
    d = ImageDraw.Draw(img)
    f = font("Bold", round(13 * u))
    tw = _text_w(d, text, f)
    padx, pady = round(16 * u), round(8 * u)
    asc, _ = f.getmetrics()
    w, h = tw + padx * 2 + round(16 * u), asc + pady * 2
    x = (img.width - w) // 2
    y = round(18 * u)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=(16, 17, 18, 235), outline=PANEL_LINE)
    dot = round(8 * u)
    d.ellipse((x + padx - 2, y + (h - dot) // 2, x + padx - 2 + dot, y + (h + dot) // 2), fill=color)
    d.text((x + padx + round(14 * u), y + pady - 1), text, font=f, fill=TEXT)


def render(size: tuple[int, int], boxes: list[Box], sets: list[SetView], panel_xy: tuple[int, int],
           status: tuple[str, tuple] | None = None, ui_scale: float = 1.0,
           marks: list[MapMark] | None = None, map_panel: MapPanel | None = None,
           hint: str | None = None) -> Image.Image:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    u = ui_scale
    for m in marks or ():
        if -60 < m.x < size[0] + 60 and -60 < m.y < size[1] + 60:
            _draw_mark(img, m, u)
    if map_panel is not None:
        # top right: the game keeps its title top left and its location cards at the bottom
        _draw_map_panel(img, map_panel, size[0] - round(274 * u), round(24 * u), u)
    if hint:
        _draw_hint(img, hint, u)
    # price-only tags first, highlighted items on top
    for b in sorted(boxes, key=lambda b: b.kind != "price"):
        _draw_item(img, b, u)
    _draw_panel(img, sets, panel_xy[0], panel_xy[1], u)
    if status:
        _draw_status(img, status[0], status[1], u)
    return img
