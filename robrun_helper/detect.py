"""Finds item icons in a screenshot with OpenCV template matching.

Works purely on pixels: it never reads game memory or files.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

MIN_TEMPLATE_PX = 36   # work resolution aims for 1x1 icons about this big
MAX_PER_TEMPLATE = 24  # max hits of the same item in one scan
# inventory cell size / icon size per cell (MetaForge icons), measured on real screenshots
CELL_TO_ICON = 1.408
# each icon is also tried slightly smaller and bigger, so a scale that's a bit off still matches
SCALE_STEPS = (0.97, 1.0, 1.03)
COARSE_MARGIN = 0.25
DARK_MARGIN = 0.10  # same for the dark-cell version (it scores real items higher, so it can be stricter)
DARK_CELL = 40  # grey level of an empty inventory cell, roughly (the game's cells are dark)  # how much lower than the threshold a half-resolution hit may score to be looked at


GRID_DESC_PX = 10    # quick look: each icon cell boiled down to 10x10 grey pixels
GRID_MARGIN = 0.2    # a quick-look score this much under the threshold still gets a close look
GRID_TOP = 3         # items given a close look per inventory spot


def grid_lines(bgr: np.ndarray, cell_px: float) -> tuple[list[float], list[float]] | None:
    """x positions of the inventory's vertical grid lines and y positions of its horizontal ones.

    Items always sit between grid lines, so only those spots need checking. Works with several
    grids on screen (bag + storage side by side): every line of every grid is listed.
    None when no regular grid is visible."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    q = 0.5 if cell_px >= 60 else 1.0  # big cells: half size is precise enough and 4x cheaper
    if q < 1:
        g = cv2.resize(g, None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
    lines = _grid_lines(g.astype(np.float32), cell_px * q)
    if lines is None:
        return None
    return [(v + 0.5) / q - 0.5 for v in lines[0]], [(v + 0.5) / q - 0.5 for v in lines[1]]


def _grid_lines(g: np.ndarray, cell_px: float):
    out = []
    for axis in (0, 1):  # 0: vertical lines (x), 1: horizontal lines (y)
        grad = np.abs(cv2.Sobel(g, cv2.CV_32F, 1 - axis, axis, ksize=3))
        edges = (grad > np.percentile(grad, 90)).astype(np.uint8)
        L = max(9, int(0.6 * cell_px))
        kernel = np.ones((L, 1), np.uint8) if axis == 0 else np.ones((1, L), np.uint8)
        prof = cv2.morphologyEx(edges, cv2.MORPH_OPEN, kernel).sum(axis).astype(np.float32)
        prof = np.convolve(prof, np.ones(3, np.float32) / 3, "same")
        if prof.max() <= 0:
            return None
        k = max(3, int(cell_px * 0.3)) | 1
        peak = (prof >= cv2.dilate(prof.reshape(1, -1), np.ones((1, k), np.uint8)).ravel()) & (prof >= 0.25 * prof.max())
        pos = []
        for p in np.nonzero(peak)[0]:  # a line has two edges: one position per line
            if pos and p - pos[-1][-1] <= 0.15 * cell_px:
                pos[-1].append(p)
            else:
                pos.append([p])
        pos = np.array([sum(p) / len(p) for p in pos], np.float32)
        # keep lines that have a neighbour one cell away: the grid, not a lone panel edge
        keep = [p for p in pos if np.any(np.abs(np.abs(pos - p) - cell_px) <= 0.06 * cell_px)]
        if len(keep) < 2:
            return None
        out.append(sorted(float(v) for v in keep))
    return out[0], out[1]


def _centres(lines: list[float], n: int, cell_px: float) -> list[float]:
    """Centres of spans of n cells between two grid lines."""
    out = []
    for i, a in enumerate(lines):
        for b in lines[i + 1:]:
            if abs((b - a) - n * cell_px) <= 0.06 * n * cell_px:
                c = (a + b) / 2
                if all(abs(c - o) > 0.15 * cell_px for o in out):
                    out.append(c)
    return out


@dataclass
class Detection:
    slug: str
    x: int
    y: int
    w: int
    h: int
    score: float
    count: int = 1   # stack size, filled in by the stack reader
    scale: float = 0.0  # icon scale it was found at (internal)
    learned: bool = False  # found with a picture learned with F6


@dataclass
class Template:
    slug: str
    bgr: np.ndarray      # original resolution, BGR
    alpha: np.ndarray    # 0..255
    cells: tuple[int, int]
    learned: bool = False  # picture taken from your own screen with F6 (learn.py)

    @property
    def px_per_cell(self) -> float:
        return self.bgr.shape[1] / max(1, self.cells[0])


def load_template(slug: str, path: Path, cells: tuple[int, int]) -> Template | None:
    try:
        img = Image.open(path).convert("RGBA")
    except Exception:
        return None
    # crop fully transparent borders so the box hugs the item
    bbox = img.getchannel("A").point(lambda a: 255 if a > 16 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    arr = np.asarray(img)
    bgr = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
    return Template(slug, bgr, arr[:, :, 3].copy(), cells)


def _resize(t: Template, s: float):
    h, w = t.alpha.shape
    nw, nh = max(4, round(w * s)), max(4, round(h * s))
    interp = cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR
    bgr = cv2.resize(t.bgr, (nw, nh), interpolation=interp)
    a = cv2.resize(t.alpha, (nw, nh), interpolation=interp)
    mask = (a > 128).astype(np.uint8)
    return bgr, mask


def _masked_color_corr(patch: np.ndarray, tmpl: np.ndarray, mask: np.ndarray) -> float:
    m = mask.astype(bool)
    if m.sum() < 10:
        return 0.0
    a = patch[m].astype(np.float32)
    b = tmpl[m].astype(np.float32)
    # overall colour difference (catches recoloured variants with the same shape)
    diff = float(np.abs(a.mean(0) - b.mean(0)).mean()) / 255.0
    a = a - a.mean(0)
    b = b - b.mean(0)
    den = np.sqrt((a * a).sum() * (b * b).sum())
    corr = float((a * b).sum() / den) if den > 0 else 0.0
    return corr - diff


class Scanner:
    def __init__(self, templates: list[Template], scale: float | None = None,
                 threshold: float = 0.80, color_threshold: float = 0.55, workers: int | None = None,
                 strict: set[str] | None = None, strict_threshold: float = 0.85):
        self.templates = [t for t in templates if t is not None]
        self.strict = strict or set()
        self.strict_threshold = strict_threshold
        self.skip: set[str] = set()  # items not looked for right now (settings)
        self.veto = None  # optional fn(detection, image) -> True to drop it (learn.Corrections)
        self.templates_slugs = [t.slug for t in self.templates]
        self._family: dict[str, list[str]] | None = None
        self.scale = scale
        self.threshold = threshold
        self.color_threshold = color_threshold
        self.workers = workers or min(8, (os.cpu_count() or 4))
        self._cache: dict[tuple[float, float], list] = {}
        cpp = [t.px_per_cell for t in self.templates]
        self.icon_cell_px = float(np.median(cpp)) if cpp else 64.0

    def set_learned(self, templates: list[Template]):
        """Replaces the pictures learned with F6 (kept next to the MetaForge icons)."""
        for t in templates:
            t.learned = True
        self.templates = [t for t in self.templates if not t.learned] + list(templates)
        self.templates_slugs = [t.slug for t in self.templates]
        self._cache = {}
        self._family = None

    # -- internals -----------------------------------------------------
    def _work_factor(self, scale: float) -> float:
        cell_on_screen = self.icon_cell_px * scale
        return float(min(1.0, max(0.25, MIN_TEMPLATE_PX / cell_on_screen)))

    def _prepared(self, scale: float, f: float):
        key = (round(scale, 4), round(f, 4))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        prepared = []
        for t in self.templates:
            variants = []  # same icon at slightly different sizes: absorbs small scale errors
            for rel in SCALE_STEPS:
                full_bgr, full_mask = _resize(t, scale * rel)
                small_bgr, small_mask = _resize(t, scale * rel * f)
                variants.append((cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY), small_mask, full_bgr, full_mask))
            gray, small_mask = variants[len(SCALE_STEPS) // 2][:2]
            if small_mask.sum() < 12:
                continue
            cg = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            cm = (cv2.resize(small_mask * 255, (cg.shape[1], cg.shape[0]), interpolation=cv2.INTER_AREA) > 128).astype(np.uint8)
            if min(cg.shape) >= 8 and cm.sum() >= 12:
                # unmasked matching is several times faster; transparent pixels get the icon's
                # average grey so they don't pull the score either way
                fill = cg.copy()
                fill[cm == 0] = int(cg[cm > 0].mean())
                # second version over a dark cell: light items stand out from the dark
                # inventory, which the grey fill above hides (they were missed)
                dark = cg.copy()
                dark[cm == 0] = DARK_CELL
                coarse = (fill, cm, dark if abs(int(cg[cm > 0].mean()) - DARK_CELL) > 40 else None)
            else:
                coarse = None
            prepared.append((t, variants, coarse))
        self._cache = {key: prepared}  # keep only the current scale
        return prepared

    @staticmethod
    def _peaks(res, th, tw, threshold, limit):
        res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
        out = []
        for _ in range(limit):
            _, mx, _, loc = cv2.minMaxLoc(res)
            if mx < threshold:
                break
            x0, y0 = loc
            res[max(0, y0 - th // 2):y0 + th // 2 + 1, max(0, x0 - tw // 2):x0 + tw // 2 + 1] = 0
            out.append((x0, y0, float(mx)))
        return out

    def _match_one(self, item, small_gray, coarse_gray, full_bgr, f, threshold, verify=True):
        t, variants, coarse = item
        if t.slug in self.strict:
            threshold = max(threshold, self.strict_threshold)
        tg = variants[len(variants) // 2][0]
        th, tw = tg.shape
        if small_gray.shape[0] < th or small_gray.shape[1] < tw:
            return []
        if coarse is not None:
            # fast pass at half resolution...
            cg, cm, dark = coarse
            seeds = []
            for c, margin in ((cg, COARSE_MARGIN), (dark, DARK_MARGIN)):
                if c is None:
                    continue
                res = cv2.matchTemplate(coarse_gray, c, cv2.TM_CCOEFF_NORMED)
                for cx, cy, _ in self._peaks(res, c.shape[0], c.shape[1], threshold - margin, MAX_PER_TEMPLATE * 2):
                    if all(abs(cx * 2 - x) > 4 or abs(cy * 2 - y) > 4 for x, y in seeds):
                        seeds.append((cx * 2, cy * 2))
        else:
            res = cv2.matchTemplate(small_gray, tg, cv2.TM_CCOEFF_NORMED, mask=variants[len(variants) // 2][1])
            seeds = [(x, y) for x, y, _ in self._peaks(res, th, tw, threshold - 0.1, MAX_PER_TEMPLATE * 2)]
        return self._refine(item, seeds, small_gray, full_bgr, f, threshold, verify)

    def _refine(self, item, seeds, small_gray, full_bgr, f, threshold, verify=True, m=6):
        """Checks each candidate position (top-left of the icon in work pixels) closely."""
        t, variants, coarse = item
        if t.slug in self.strict:
            threshold = max(threshold, self.strict_threshold)
        tg = variants[len(variants) // 2][0]
        th, tw = tg.shape
        out = []
        mid = len(variants) // 2
        for sx, sy in seeds:
            # ...then refine each candidate locally. Promising ones are also tried at
            # nearby sizes, and the best fit wins.
            best, best_gray = None, 0.0
            for i in [mid] + [j for j in range(len(variants)) if j != mid]:
                if i != mid and best_gray < threshold - 0.15:
                    break  # not even close at the expected size: not this item
                vg, vm, fb, fm = variants[i]
                vh, vw = vg.shape
                x1, y1 = max(0, sx + (tw - vw) // 2 - m), max(0, sy + (th - vh) // 2 - m)
                roi = small_gray[y1:y1 + vh + 2 * m, x1:x1 + vw + 2 * m]
                if roi.shape[0] < vh or roi.shape[1] < vw:
                    continue
                r = np.nan_to_num(cv2.matchTemplate(roi, vg, cv2.TM_CCOEFF_NORMED, mask=vm), nan=0.0, posinf=0.0, neginf=0.0)
                _, mx, _, loc = cv2.minMaxLoc(r)
                best_gray = max(best_gray, mx)
                if mx < threshold - 0.1:
                    continue
                X, Y = round((x1 + loc[0]) / f), round((y1 + loc[1]) / f)
                H, W = fb.shape[:2]
                score = float(mx)
                if verify:
                    patch = full_bgr[Y:Y + H, X:X + W]
                    if patch.shape[:2] != (H, W):
                        continue
                    c = _masked_color_corr(patch, fb, fm)
                    if c < self.color_threshold:
                        continue
                    score = (score + c) / 2
                if best is None or score > best.score:
                    best = Detection(t.slug, X, Y, W, H, score, scale=self.scale_of(f, i), learned=t.learned)
            if best is not None and best.score >= threshold:
                out.append(best)
        return nms(out)[:MAX_PER_TEMPLATE]

    def scale_of(self, f: float, i: int) -> float:
        return self._current_scale * SCALE_STEPS[i]

    def _scan_at(self, bgr: np.ndarray, scale: float, threshold: float, verify=True, skip=None) -> list[Detection]:
        skip = self.skip if skip is None else skip
        self._current_scale = scale
        f = self._work_factor(scale)
        small = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else bgr
        small_gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        coarse_gray = cv2.resize(small_gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        prepared = [it for it in self._prepared(scale, f) if it[0].slug not in skip]
        results = self._executor().map(lambda it: self._match_one(it, small_gray, coarse_gray, bgr, f, threshold, verify),
                                       prepared)
        dets = [d for r in results for d in r]
        if verify:
            self._settle_conflicts(dets, bgr, skip)
        if self.veto is not None:  # corrections: "this look is not that item" (before overlaps are settled)
            dets = [d for d in dets if not self.veto(d, bgr)]
        return nms(dets)

    def _grid_prepared(self, scale: float, cell_px: float, templates):
        """Per item size: every icon as a tiny weighted picture, stacked for one matrix product."""
        key = (round(scale, 4), round(cell_px, 1), id(templates))
        cached = getattr(self, "_grid", None)
        if cached is None or cached[0] != key:
            P = GRID_DESC_PX
            r = P * CELL_TO_ICON / cell_px
            classes: dict[tuple[int, int], list] = {}
            for idx, t in enumerate(templates):
                w, h = t.cells
                bw, bh = w * P, h * P
                bgr, _ = _resize(t, scale * r)
                gr = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
                a = cv2.resize(t.alpha, (bgr.shape[1], bgr.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
                canvas, wts = np.zeros((bh, bw), np.float32), np.zeros((bh, bw), np.float32)
                y0, x0 = (bh - gr.shape[0]) // 2, (bw - gr.shape[1]) // 2
                sy, sx = max(0, -y0), max(0, -x0)
                y0, x0 = max(0, y0), max(0, x0)
                hh, ww = min(bh - y0, gr.shape[0] - sy), min(bw - x0, gr.shape[1] - sx)
                canvas[y0:y0 + hh, x0:x0 + ww] = gr[sy:sy + hh, sx:sx + ww]
                wts[y0:y0 + hh, x0:x0 + ww] = a[sy:sy + hh, sx:sx + ww]
                if wts.sum() < 4:
                    continue
                classes.setdefault((w, h), []).append((idx, canvas.ravel(), wts.ravel()))
            prepared = {}
            for (w, h), lst in classes.items():
                T = np.stack([c for _, c, _ in lst])
                M = np.stack([m for *_, m in lst])
                msum = M.sum(1)
                tm = (T * M).sum(1) / msum
                Tt = (T - tm[:, None]) * M
                tn = np.sqrt(((T - tm[:, None]) ** 2 * M).sum(1)) + 1e-6
                prepared[(w, h)] = (np.array([i for i, *_ in lst]), Tt.T.copy(), M.T.copy(), msum, tn)
            cached = self._grid = (key, prepared, r)
        return cached[1], cached[2]

    def _executor(self) -> ThreadPoolExecutor:
        """One pool for the whole run (making threads for every scan cost a few ms each time)."""
        if getattr(self, "_pool", None) is None:
            self._pool = ThreadPoolExecutor(self.workers, thread_name_prefix="scan")
        return self._pool

    def _scan_grid(self, bgr: np.ndarray, scale: float, threshold: float, cell_px: float, lines,
                   skip=None) -> list[Detection]:
        """Fast scan: a quick look at every grid spot for all items at once (one matrix product),
        then the usual close look only for the few items that could be there."""
        self._current_scale = scale
        f = self._work_factor(scale)
        small = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else bgr
        small_gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        skip = self.skip if skip is None else skip
        templates = self.templates  # the F6 corrections may swap the list: keep this scan's one
        prepared = self._prepared(scale, f)
        by_idx = {id(it[0]): it for it in prepared}
        classes, r = self._grid_prepared(scale, cell_px, templates)
        g = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), None, fx=r, fy=r,
                       interpolation=cv2.INTER_AREA).astype(np.float32)
        P = GRID_DESC_PX
        xl, yl = lines
        seeds: dict[int, list] = {}
        for (w, h), (idx, Tt, M, msum, tn) in classes.items():
            bw, bh = w * P, h * P
            spots, wins = [], []
            for cy in _centres(yl, h, cell_px):
                for cx in _centres(xl, w, cell_px):
                    X, Y = round(cx * r - bw / 2), round(cy * r - bh / 2)
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if 0 <= X + dx and X + dx + bw <= g.shape[1] and 0 <= Y + dy and Y + dy + bh <= g.shape[0]:
                                wins.append(g[Y + dy:Y + dy + bh, X + dx:X + dx + bw].ravel())
                                spots.append((cx, cy))
            if not wins:
                continue
            W = np.stack(wins)
            A, C, B = W @ Tt, W @ M, (W * W) @ M
            ncc = A / (np.sqrt(np.maximum(B - C * C / msum, 1e-3)) * tn)
            off = np.array([templates[i].slug in skip for i in idx])
            ncc[:, off] = -1
            # best shift per spot
            best: dict[tuple, np.ndarray] = {}
            for row, spot in zip(ncc, spots):
                prev = best.get(spot)
                best[spot] = row if prev is None else np.maximum(prev, row)
            for (cx, cy), row in best.items():
                for j in np.argsort(row)[-GRID_TOP:]:
                    if row[j] >= threshold - GRID_MARGIN:
                        seeds.setdefault(int(idx[j]), []).append((cx, cy))
        jobs = []
        for i, centres in seeds.items():
            item = by_idx.get(id(templates[i]))
            if item is None:
                continue
            tg = item[1][len(item[1]) // 2][0]
            th, tw = tg.shape
            jobs.append((item, [(round(cx * f - tw / 2), round(cy * f - th / 2)) for cx, cy in centres]))
        m = max(6, round(0.1 * cell_px * f))
        results = self._executor().map(lambda j: self._refine(j[0], j[1], small_gray, bgr, f, threshold, True, m), jobs)
        dets = [d for r in results for d in r]
        self._settle_conflicts(dets, bgr, skip)
        if self.veto is not None:
            dets = [d for d in dets if not self.veto(d, bgr)]
        return nms(dets)

    def _families(self) -> dict[str, list[str]]:
        """Items that look alike in grey (same drawing, other colour), computed once."""
        fam = self._family
        if fam is None:
            vecs, slugs = [], []
            base = [t for t in self.templates if not t.learned]
            for t in base:
                g = cv2.cvtColor(cv2.resize(t.bgr, (16, 16), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
                a = cv2.resize(t.alpha, (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
                v = np.concatenate([(g * a).ravel(), a.ravel() * 128])
                v -= v.mean()
                vecs.append(v / (np.linalg.norm(v) + 1e-6))
                slugs.append(t.slug)
            sim = np.array(vecs) @ np.array(vecs).T if vecs else np.zeros((0, 0))
            cells = [t.cells for t in base]
            fam = self._family = {s: [slugs[j] for j in np.nonzero(sim[i] > 0.9)[0] if j != i and cells[j] == cells[i]]
                                         for i, s in enumerate(slugs)}
        return fam

    def _settle_conflicts(self, dets: list[Detection], bgr: np.ndarray, skip=None):
        """Look-alike items (the 14 safe keys...) are told apart again at full resolution,
        where small differences show. Only done on those few spots, so it stays fast."""
        fam = self._families()
        by_slug = {t.slug: t for t in self.templates if not t.learned}
        gray = None
        for i, d in enumerate(dets):
            if d.learned:
                continue  # taught on this very screen: trusted as is
            rivals = {e.slug for e in dets if e is not d and iou(d, e) > 0.3}
            cands = (({d.slug} | rivals | set(fam.get(d.slug, ()))) - (self.skip if skip is None else skip)) & by_slug.keys()
            if len(cands) < 2:
                continue
            if gray is None:
                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            found = []
            for slug, sc in ((c, self._current_scale * r) for c in cands for r in SCALE_STEPS):
                fb, fm = _resize(by_slug[slug], sc)
                m = 4
                x0 = max(0, d.x + (d.w - fb.shape[1]) // 2 - m)
                y0 = max(0, d.y + (d.h - fb.shape[0]) // 2 - m)
                roi = gray[y0:y0 + fb.shape[0] + 2 * m, x0:x0 + fb.shape[1] + 2 * m]
                if roi.shape[0] < fb.shape[0] or roi.shape[1] < fb.shape[1]:
                    continue
                tg = cv2.cvtColor(fb, cv2.COLOR_BGR2GRAY)
                r = np.nan_to_num(cv2.matchTemplate(roi, tg, cv2.TM_CCOEFF_NORMED, mask=fm), nan=0.0, posinf=0.0, neginf=0.0)
                _, mx, _, loc = cv2.minMaxLoc(r)
                X, Y = x0 + loc[0], y0 + loc[1]
                patch = bgr[Y:Y + fb.shape[0], X:X + fb.shape[1]]
                c = _masked_color_corr(patch, fb, fm) if patch.shape[:2] == fb.shape[:2] else 0.0
                found.append((float(mx), c, slug, X, Y, fb.shape[1], fb.shape[0], sc))
            if not found:
                continue
            # the drawing must fit about as well as the best one; among those, colour decides
            top_gray = max(f[0] for f in found)
            g, c, slug, X, Y, w, h, sc = max((f for f in found if f[0] >= top_gray - 0.08), key=lambda f: f[1])
            d.score, d.slug, d.x, d.y, d.w, d.h, d.scale = (g + c) / 2, slug, X, Y, w, h, sc

    # -- public --------------------------------------------------------
    def scan(self, bgr: np.ndarray, offset: tuple[int, int] = (0, 0), cell_px: float | None = None,
             lines=None, skip=None) -> list[Detection]:
        """Finds the items. With the cell size, only grid spots are checked (much faster);
        without a grid on screen (or cell size), everything is searched."""
        if not self.scale:
            raise RuntimeError("Scanner is not calibrated yet")
        skip = self.skip | set(skip or ())
        if cell_px and lines is None:
            lines = grid_lines(bgr, cell_px)
        if cell_px and lines:
            dets = self._scan_grid(bgr, self.scale, self.threshold, cell_px, lines, skip)
        else:
            dets = self._scan_at(bgr, self.scale, self.threshold, skip=skip)
        for d in dets:
            d.x += offset[0]
            d.y += offset[1]
        return dets

    def auto_calibrate(self, bgr: np.ndarray, cell_px: float) -> tuple[float, float]:
        """Scale from the measured cell size, refined on any item that is visible.

        Works even with an empty inventory (then the cell size alone is used).
        Returns (scale, best_score); best_score is 0 when nothing could refine it.
        """
        s0 = cell_px / (CELL_TO_ICON * self.icon_cell_px)

        def fit(s: float) -> float:  # every confident hit counts, so several items have to agree
            return sum(d.score for d in self._scan_at(bgr, s, threshold=0.75, verify=True))

        # the grid alone is usually within 1-2 %; only move away from it when the items
        # on screen clearly agree (one lone item is too noisy to overrule the grid)
        best_s, best = s0, fit(s0)
        for s in (s0 * 0.97, s0 * 1.03):
            v = fit(s)
            if v > best + 0.04:
                best_s, best = s, v
        top = max((d.score for d in self._scan_at(bgr, best_s, threshold=0.75)), default=0.0)
        return best_s, top

    def calibrate(self, bgr: np.ndarray, lo: float = 0.15, hi: float = 2.0, log=print) -> tuple[float, float]:
        """Find the icon scale that best explains what's on screen.

        Returns (scale, best_score). Needs at least one watched item visible.
        """
        def best_at(s: float) -> float:
            # best single hit, plus a bonus for every other confident hit: the
            # right scale is the one where several items agree
            dets = self._scan_at(bgr, s, threshold=0.6, verify=True)
            scores = sorted((d.score for d in dets), reverse=True)
            if not scores:
                return 0.0
            return scores[0] + 0.02 * sum(1 for x in scores[1:6] if x >= self.threshold)

        # ignore scales where icons would be implausibly small or huge on screen
        lo = max(lo, 28 / self.icon_cell_px)
        hi = min(hi, 170 / self.icon_cell_px)
        coarse = np.geomspace(lo, hi, 16)
        scores = []
        for i, s in enumerate(coarse):
            scores.append(best_at(float(s)))
            log(f"[calibrate] {i + 1}/{len(coarse)} scale {s:.3f} -> {scores[-1]:.3f}")
        i = int(np.argmax(scores))
        a = coarse[max(0, i - 1)]
        b = coarse[min(len(coarse) - 1, i + 1)]
        best_s, best = float(coarse[i]), scores[i]
        for s in np.linspace(a, b, 15):
            sc = best_at(float(s))
            if sc > best:
                best_s, best = float(s), sc
        best = max((d.score for d in self._scan_at(bgr, best_s, threshold=0.6)), default=0.0)
        log(f"[calibrate] best scale {best_s:.3f} (top match {best:.3f})")
        self.scale = best_s
        return best_s, best


def iou(a: Detection, b: Detection) -> float:
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union else 0.0


def nms(dets: list[Detection], thr: float = 0.3) -> list[Detection]:
    kept: list[Detection] = []
    for d in sorted(dets, key=lambda d: d.score, reverse=True):
        if all(iou(d, k) < thr for k in kept):
            kept.append(d)
    return kept
