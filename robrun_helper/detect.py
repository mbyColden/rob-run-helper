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
        if key not in self._cache:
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
        return self._cache[key]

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
        out = []
        m = 6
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

    def _scan_at(self, bgr: np.ndarray, scale: float, threshold: float, verify=True) -> list[Detection]:
        self._current_scale = scale
        f = self._work_factor(scale)
        small = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else bgr
        small_gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        coarse_gray = cv2.resize(small_gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        prepared = [it for it in self._prepared(scale, f) if it[0].slug not in self.skip]
        with ThreadPoolExecutor(self.workers) as ex:
            results = ex.map(lambda it: self._match_one(it, small_gray, coarse_gray, bgr, f, threshold, verify), prepared)
        dets = [d for r in results for d in r]
        if verify:
            self._settle_conflicts(dets, bgr)
        if self.veto is not None:  # corrections: "this look is not that item" (before overlaps are settled)
            dets = [d for d in dets if not self.veto(d, bgr)]
        return nms(dets)

    def _families(self) -> dict[str, list[str]]:
        """Items that look alike in grey (same drawing, other colour), computed once."""
        if self._family is None:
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
            self._family = {s: [slugs[j] for j in np.nonzero(sim[i] > 0.9)[0] if j != i and cells[j] == cells[i]]
                            for i, s in enumerate(slugs)}
        return self._family

    def _settle_conflicts(self, dets: list[Detection], bgr: np.ndarray):
        """Look-alike items (the 14 safe keys...) are told apart again at full resolution,
        where small differences show. Only done on those few spots, so it stays fast."""
        fam = self._families()
        by_slug = {t.slug: t for t in self.templates if not t.learned}
        gray = None
        for i, d in enumerate(dets):
            if d.learned:
                continue  # taught on this very screen: trusted as is
            rivals = {e.slug for e in dets if e is not d and iou(d, e) > 0.3}
            cands = (({d.slug} | rivals | set(fam.get(d.slug, ()))) - self.skip) & by_slug.keys()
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
    def scan(self, bgr: np.ndarray, offset: tuple[int, int] = (0, 0)) -> list[Detection]:
        if not self.scale:
            raise RuntimeError("Scanner is not calibrated yet")
        dets = self._scan_at(bgr, self.scale, self.threshold)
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
