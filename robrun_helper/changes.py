"""Finds which parts of the inventory changed since the last look, so that only those
parts are scanned again. An inventory that doesn't change costs almost nothing."""
from __future__ import annotations

import cv2
import numpy as np

Rect = tuple[int, int, int, int]  # x, y, w, h in image pixels


class ChangeTracker:
    LEVEL = 10        # grey levels a block must change by to count (ignores noise and subtle animation)
    TOO_MUCH = 0.35   # above this share of changed blocks, a full scan is simpler

    def __init__(self):
        self.prev: np.ndarray | None = None

    def reset(self):
        self.prev = None

    def update(self, img: np.ndarray, cell_px: float) -> list[Rect] | None:
        """None: scan everything. []: nothing changed. Otherwise the areas to scan again."""
        b = max(4, int(cell_px / 4))
        H, W = img.shape[:2]
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        sig = cv2.resize(g, (max(1, W // b), max(1, H // b)), interpolation=cv2.INTER_AREA).astype(np.int16)
        prev, self.prev = self.prev, sig
        if prev is None or prev.shape != sig.shape:
            return None
        diff = np.abs(sig - prev) > self.LEVEL
        if not diff.any():
            return []
        if diff.mean() > self.TOO_MUCH:
            return None
        n, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(diff.astype(np.uint8), np.ones((3, 3), np.uint8)))
        m = int(cell_px)  # margin: a change can be the edge of a bigger item
        rects = []
        for i in range(1, n):
            x, y, w, h = (int(v) for v in stats[i][:4])
            rects.append(clip((x * b - m, y * b - m, w * b + 2 * m, h * b + 2 * m), W, H))
        return merge(rects)


def clip(r: Rect, W: int, H: int) -> Rect:
    x, y, w, h = r
    x0, y0 = max(0, x), max(0, y)
    return x0, y0, max(0, min(W, x + w) - x0), max(0, min(H, y + h) - y0)


def overlaps(a: Rect, b: Rect) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def union(a: Rect, b: Rect) -> Rect:
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    return x0, y0, max(a[0] + a[2], b[0] + b[2]) - x0, max(a[1] + a[3], b[1] + b[3]) - y0


def merge(rects: list[Rect]) -> list[Rect]:
    """Joins overlapping rectangles until none overlap."""
    rects = list(rects)
    changed = True
    while changed:
        changed = False
        out: list[Rect] = []
        for r in rects:
            for i, o in enumerate(out):
                if overlaps(r, o):
                    out[i] = union(r, o)
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects
