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


@dataclass
class Detection:
    slug: str
    x: int
    y: int
    w: int
    h: int
    score: float
    count: int = 1   # stack size, filled in by the stack reader


@dataclass
class Template:
    slug: str
    bgr: np.ndarray      # original resolution, BGR
    alpha: np.ndarray    # 0..255
    cells: tuple[int, int]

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
        self.scale = scale
        self.threshold = threshold
        self.color_threshold = color_threshold
        self.workers = workers or min(8, (os.cpu_count() or 4))
        self._cache: dict[tuple[float, float], list] = {}
        cpp = [t.px_per_cell for t in self.templates]
        self.icon_cell_px = float(np.median(cpp)) if cpp else 64.0

    # -- internals -----------------------------------------------------
    def _work_factor(self, scale: float) -> float:
        cell_on_screen = self.icon_cell_px * scale
        return float(min(1.0, max(0.25, MIN_TEMPLATE_PX / cell_on_screen)))

    def _prepared(self, scale: float, f: float):
        key = (round(scale, 4), round(f, 4))
        if key not in self._cache:
            prepared = []
            for t in self.templates:
                full_bgr, full_mask = _resize(t, scale)
                small_bgr, small_mask = _resize(t, scale * f)
                gray = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY)
                if small_mask.sum() < 12:
                    continue
                cg = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
                cm = (cv2.resize(small_mask * 255, (cg.shape[1], cg.shape[0]), interpolation=cv2.INTER_AREA) > 128).astype(np.uint8)
                coarse = (cg, cm) if min(cg.shape) >= 8 and cm.sum() >= 12 else None
                prepared.append((t, gray, small_mask, full_bgr, full_mask, coarse))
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
        t, tg, tm, fb, fm, coarse = item
        if t.slug in self.strict:
            threshold = max(threshold, self.strict_threshold)
        th, tw = tg.shape
        if small_gray.shape[0] < th or small_gray.shape[1] < tw:
            return []
        if coarse is not None:
            # fast pass at half resolution, then refine each candidate locally
            cg, cm = coarse
            res = cv2.matchTemplate(coarse_gray, cg, cv2.TM_CCOEFF_NORMED, mask=cm)
            cands = []
            for cx, cy, _ in self._peaks(res, cg.shape[0], cg.shape[1], threshold - 0.2, MAX_PER_TEMPLATE * 2):
                x1, y1 = max(0, cx * 2 - 4), max(0, cy * 2 - 4)
                roi = small_gray[y1:y1 + th + 8, x1:x1 + tw + 8]
                if roi.shape[0] < th or roi.shape[1] < tw:
                    continue
                r = np.nan_to_num(cv2.matchTemplate(roi, tg, cv2.TM_CCOEFF_NORMED, mask=tm), nan=0.0, posinf=0.0, neginf=0.0)
                _, mx, _, loc = cv2.minMaxLoc(r)
                if mx >= threshold:
                    cands.append((x1 + loc[0], y1 + loc[1], float(mx)))
        else:
            res = cv2.matchTemplate(small_gray, tg, cv2.TM_CCOEFF_NORMED, mask=tm)
            cands = self._peaks(res, th, tw, threshold, MAX_PER_TEMPLATE)
        out = []
        H, W = fb.shape[:2]
        for x0, y0, mx in cands[:MAX_PER_TEMPLATE * 2]:
            X, Y = round(x0 / f), round(y0 / f)
            score = mx
            if verify:
                patch = full_bgr[Y:Y + H, X:X + W]
                if patch.shape[:2] != (H, W):
                    continue
                c = _masked_color_corr(patch, fb, fm)
                if c < self.color_threshold:
                    continue
                score = (score + c) / 2
                if score < threshold:
                    continue
            out.append(Detection(t.slug, X, Y, W, H, score))
        return nms(out)[:MAX_PER_TEMPLATE]

    def _scan_at(self, bgr: np.ndarray, scale: float, threshold: float, verify=True) -> list[Detection]:
        f = self._work_factor(scale)
        small = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else bgr
        small_gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        coarse_gray = cv2.resize(small_gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        prepared = self._prepared(scale, f)
        with ThreadPoolExecutor(self.workers) as ex:
            results = ex.map(lambda it: self._match_one(it, small_gray, coarse_gray, bgr, f, threshold, verify), prepared)
        dets = [d for r in results for d in r]
        return nms(dets)

    # -- public --------------------------------------------------------
    def scan(self, bgr: np.ndarray, offset: tuple[int, int] = (0, 0)) -> list[Detection]:
        if not self.scale:
            raise RuntimeError("Scanner is not calibrated yet")
        dets = self._scan_at(bgr, self.scale, self.threshold)
        for d in dets:
            d.x += offset[0]
            d.y += offset[1]
        return dets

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
