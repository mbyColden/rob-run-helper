"""Reads the small stack count printed in the bottom-right corner of an item's cells.

Tiny template OCR: the white digits are cut out and compared with digit shapes
rendered from Roboto Bold (Apache-2.0), which matches the game's font closely.
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

_T = json.loads(Path(__file__).with_name("digits.json").read_text())
_TEMPLATES = {d: np.array(v["px"], np.float32).reshape(24, 16) for d, v in _T.items()}
_ASPECT = {d: v["aspect"] for d, v in _T.items()}
for d, t in _TEMPLATES.items():
    _TEMPLATES[d] = (t - t.mean()) / (t.std() + 1e-6)


def _classify(glyph: np.ndarray) -> tuple[str, float]:
    h, w = glyph.shape
    g = cv2.resize(glyph.astype(np.float32), (16, 24), interpolation=cv2.INTER_AREA)
    g = (g - g.mean()) / (g.std() + 1e-6)
    aspect = w / h
    best, best_s = "?", -9.0
    for d, t in _TEMPLATES.items():
        s = float((g * t).mean()) - 1.5 * abs(aspect - _ASPECT[d])
        if s > best_s:
            best, best_s = d, s
    return best, best_s


def read_count(bgr: np.ndarray, corner: tuple[int, int], cell_px: float) -> int | None:
    """Stack count of the item whose cells end at `corner` (bottom-right, in image pixels).

    Returns None when no number is printed (a single item).
    """
    cx, cy = corner
    x0, y0 = int(cx - 0.62 * cell_px), int(cy - 0.40 * cell_px)
    x1, y1 = int(cx - 0.01 * cell_px), int(cy - 0.01 * cell_px)
    x0, y0 = max(0, x0), max(0, y0)
    crop = bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    c = crop.astype(np.int16)
    bright = c.min(axis=2) > 185                       # white-ish
    grey = (c.max(axis=2) - c.min(axis=2)) < 45        # not coloured (bullet tips, icons)
    mask = (bright & grey).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_h, max_h = 0.12 * cell_px, 0.34 * cell_px
    comps = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if min_h <= h <= max_h and w <= 0.9 * h and w >= 1 and area >= 0.15 * w * h:
            comps.append((x, y, w, h))
    if not comps:
        return None
    # digits share a baseline; keep the right-most run sitting closest to the bottom
    comps.sort(key=lambda b: b[0])
    right = max(comps, key=lambda b: b[0] + b[2])
    base, hgt = right[1] + right[3], right[3]
    run = [b for b in comps if abs((b[1] + b[3]) - base) <= 0.2 * hgt and abs(b[3] - hgt) <= 0.25 * hgt]
    run.sort(key=lambda b: b[0])
    # digits must be adjacent (no big gaps)
    seq = [run[-1]]
    for b in reversed(run[:-1]):
        if seq[0][0] - (b[0] + b[2]) <= 0.6 * hgt:
            seq.insert(0, b)
        else:
            break
    if len(seq) > 4:
        return None
    digits = []
    for x, y, w, h in seq:
        d, s = _classify(mask[y:y + h, x:x + w])
        if s < 0.35:
            return None
        digits.append(d)
    value = int("".join(digits))
    return value if value > 0 else None


def estimate_cell_px(bgr: np.ndarray) -> float | None:
    """Inventory cell size in pixels, from the regular spacing of the grid lines.

    Keeps only long straight edges (grid lines, panel borders), so item icons and
    the game world behind the semi-transparent panels don't disturb the measure.
    Returns None when no inventory grid is visible.
    """
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    H = g.shape[0]
    found = []
    for axis in (0, 1):  # 0: vertical lines, 1: horizontal lines
        grad = np.abs(cv2.Sobel(g, cv2.CV_32F, 1 - axis, axis, ksize=3))
        edges = (grad > np.percentile(grad, 90)).astype(np.uint8)
        L = max(15, int(0.025 * H))
        kernel = np.ones((L, 1), np.uint8) if axis == 0 else np.ones((1, L), np.uint8)
        lines = cv2.morphologyEx(edges, cv2.MORPH_OPEN, kernel)
        prof = lines.sum(axis).astype(np.float32)
        prof -= np.convolve(prof, np.ones(15) / 15, "same")
        ac = np.correlate(prof, prof, "full")[len(prof) - 1:]
        if ac[0] <= 0:
            return None
        ac /= ac[0]
        lo, hi = max(20, int(0.03 * H)), min(len(ac) - 1, int(0.16 * H))
        if hi <= lo:
            return None
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] < 0.3:
            return None
        # sub-pixel peak position
        if 0 < k < len(ac) - 1:
            a, b, c = ac[k - 1], ac[k], ac[k + 1]
            den = a - 2 * b + c
            k = k + (0.5 * (a - c) / den if den else 0.0)
        found.append(float(k))
    if abs(found[0] - found[1]) > 2.5:
        return None
    return sum(found) / 2
