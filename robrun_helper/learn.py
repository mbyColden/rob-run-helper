"""Corrections you make in game (F6), remembered on this PC and reused by every scan.

Two kinds, both plain pictures of your own screen kept in <app dir>/learned/:
- "pas ça": a box drawn on the wrong item. That exact look is never matched to that item again.
- "c'est ...": an item that was missed (or mistaken). Its picture becomes an extra
  reference for that item, next to the MetaForge icon, so it is found from then on.
No game data and nothing is sent anywhere.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

from .detect import CELL_TO_ICON, Detection, Template

SCHEMA = 1
REJECT_MATCH = 0.78     # how alike (in colour) a box must be to a "pas ça" picture to be dropped:
# the same item on another cell colour scores ~0.8+, look-alikes in other colours (keys) ~0.6
MAX_EACH = 400          # keeps the folder small however much is corrected
_FILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.png$")


def _gray(bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """How alike two colour pictures are (b is resized to a): colour correlation minus the
    overall colour difference, so same-shape items in other colours stay apart. -2..1."""
    if a.size == 0 or b.size == 0 or a.ndim != b.ndim:
        return 0.0
    b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    a = a.astype(np.float32).reshape(-1, a.shape[2] if a.ndim == 3 else 1)
    b = b.astype(np.float32).reshape(-1, b.shape[2] if b.ndim == 3 else 1)
    diff = float(np.abs(a.mean(0) - b.mean(0)).mean()) / 255
    a = a - a.mean(0)
    b = b - b.mean(0)
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return (float((a * b).sum() / den) if den else 0.0) - diff


def item_crop(img: np.ndarray, cx: float, cy: float, cells: tuple[int, int], cell_px: float):
    """The icon area of an item centred at (cx, cy): picture, and a mask that leaves out
    the stack number corner (it changes with the count). None if off the picture."""
    w, h = cells
    iw, ih = w * cell_px / CELL_TO_ICON, h * cell_px / CELL_TO_ICON
    x0, y0 = round(cx - iw / 2), round(cy - ih / 2)
    x1, y1 = x0 + round(iw), y0 + round(ih)
    if x0 < 0 or y0 < 0 or x1 > img.shape[1] or y1 > img.shape[0] or x1 - x0 < 8 or y1 - y0 < 8:
        return None
    crop = img[y0:y1, x0:x1].copy()
    mask = np.full(crop.shape[:2], 255, np.uint8)
    # stack digits sit in the last 0.62 x 0.40 cell of the item's bottom-right corner
    dx = round(cx + w * cell_px / 2 - 0.62 * cell_px) - x0
    dy = round(cy + h * cell_px / 2 - 0.40 * cell_px) - y0
    mask[max(0, dy):, max(0, dx):] = 0
    return crop, mask


def snap_to_grid(img: np.ndarray, x: float, y: float, cell_px: float, cells: tuple[int, int]) -> tuple[float, float]:
    """Centre of the item of `cells` size that the point (x, y) is on, using the grid lines."""
    phase = grid_phase(img, cell_px)
    out = []
    for v, n, ph in ((x, cells[0], phase[0]), (y, cells[1], phase[1])):
        if ph is None:
            out.append(v)
            continue
        k = (v - ph) / cell_px
        # odd size: centre of a cell; even size: on a grid line
        c = (np.floor(k) + 0.5) if n % 2 else np.round(k)
        out.append(ph + float(c) * cell_px)
    return out[0], out[1]


def grid_phase(img: np.ndarray, cell_px: float) -> tuple[float | None, float | None]:
    """Where the grid lines fall (x and y offsets, modulo the cell size)."""
    g = _gray(img).astype(np.float32)
    res = []
    for axis in (0, 1):
        grad = np.abs(cv2.Sobel(g, cv2.CV_32F, 1 - axis, axis, ksize=3))
        edges = (grad > np.percentile(grad, 90)).astype(np.uint8)
        L = max(9, int(0.4 * cell_px))
        kernel = np.ones((L, 1), np.uint8) if axis == 0 else np.ones((1, L), np.uint8)
        prof = cv2.morphologyEx(edges, cv2.MORPH_OPEN, kernel).sum(axis).astype(np.float64)
        if prof.sum() <= 0:
            res.append(None)
            continue
        ang = 2 * np.pi * np.arange(len(prof)) / cell_px
        z = (prof * np.exp(1j * ang)).sum()  # circular mean of line positions
        if abs(z) < 0.2 * prof.sum():
            res.append(None)  # no regular grid here
            continue
        res.append(float((np.angle(z) % (2 * np.pi)) * cell_px / (2 * np.pi)))
    return res[0], res[1]


class Corrections:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.rejects: list[dict] = []   # {"slug", "file", "img"}
        self.teaches: list[dict] = []   # {"slug", "file", "cells", "img", "mask"}
        self.load()

    @property
    def path(self) -> Path:
        return self.folder / "corrections.json"

    def __len__(self):
        return len(self.rejects) + len(self.teaches)

    # -- storage -----------------------------------------------------------------
    def load(self):
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
            if not isinstance(raw, dict):
                raise ValueError
        except Exception:
            try:
                self.path.replace(self.path.with_name(f"corrections.bad-{int(time.time())}.json"))
            except OSError:
                pass
            return
        for r in raw.get("rejects", [])[:MAX_EACH] if isinstance(raw.get("rejects"), list) else []:
            img = self._read(r, color=True)
            if img is not None:
                self.rejects.append({"slug": str(r["slug"]), "file": r["file"], "img": img})
        for t in raw.get("teaches", [])[:MAX_EACH] if isinstance(raw.get("teaches"), list) else []:
            img = self._read(t, color=True)
            try:
                cells = (int(t["cells"][0]), int(t["cells"][1]))
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            mask = self._read({"file": t.get("mask")}) if t.get("mask") else None
            if img is not None and 1 <= cells[0] <= 8 and 1 <= cells[1] <= 8:
                if mask is None or mask.shape != img.shape[:2]:
                    mask = np.full(img.shape[:2], 255, np.uint8)
                self.teaches.append({"slug": str(t["slug"]), "file": t["file"], "mask_file": t.get("mask"),
                                     "cells": cells, "img": img, "mask": mask})

    def _read(self, entry, color=False):
        f = entry.get("file") if isinstance(entry, dict) else None
        if not (isinstance(f, str) and _FILE_RE.match(f)):
            return None
        if isinstance(entry, dict) and "slug" in entry and not isinstance(entry["slug"], str):
            return None
        img = cv2.imread(str(self.folder / f), cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE)
        return img if img is not None and img.size else None

    def save(self):
        with self.lock:
            data = {"schema": SCHEMA,
                    "rejects": [{"slug": r["slug"], "file": r["file"]} for r in self.rejects],
                    "teaches": [{"slug": t["slug"], "file": t["file"], "mask": t.get("mask_file"),
                                 "cells": list(t["cells"])} for t in self.teaches]}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), "utf-8")
            tmp.replace(self.path)

    def _write(self, prefix: str, img: np.ndarray) -> str:
        name = f"{prefix}-{uuid.uuid4().hex[:10]}.png"
        cv2.imwrite(str(self.folder / name), img)
        return name

    def clear(self):
        with self.lock:
            for e in self.rejects + self.teaches:
                for f in (e.get("file"), e.get("mask_file")):
                    if f and _FILE_RE.match(f):
                        (self.folder / f).unlink(missing_ok=True)
            self.rejects, self.teaches = [], []
            self.save()

    # -- corrections ------------------------------------------------------------
    def reject(self, slug: str, patch_bgr: np.ndarray):
        """'Pas ça': this look is not `slug`."""
        g = np.ascontiguousarray(patch_bgr)
        with self.lock:
            self.rejects.append({"slug": slug, "file": self._write("no", g), "img": g})
            self.rejects = self.rejects[-MAX_EACH:]
            self.save()

    def teach(self, slug: str, crop_bgr: np.ndarray, mask: np.ndarray, cells: tuple[int, int], scale: float):
        """'C'est <slug>': stores the picture at icon scale (as if it came from MetaForge),
        so it is matched like any icon at whatever scale the game is at later."""
        f = 1.0 / max(scale, 1e-3)
        size = (max(8, round(crop_bgr.shape[1] * f)), max(8, round(crop_bgr.shape[0] * f)))
        img = cv2.resize(crop_bgr, size, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
        m = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
        with self.lock:
            # drop "pas ça" pictures that contradict this one
            self.rejects = [r for r in self.rejects if not (r["slug"] == slug and similarity(img, r["img"]) >= REJECT_MATCH)]
            self.teaches.append({"slug": slug, "file": self._write("is", img), "mask_file": self._write("mask", m),
                                 "cells": tuple(cells), "img": img, "mask": m})
            self.teaches = self.teaches[-MAX_EACH:]
            self.save()

    # -- use ----------------------------------------------------------------------
    def templates(self, known: set[str] | None = None) -> list[Template]:
        """Learned pictures as extra references for the scanner."""
        out = []
        for t in self.teaches:
            if known is None or t["slug"] in known:
                out.append(Template(t["slug"], t["img"], t["mask"], t["cells"]))
        return out

    def is_rejected(self, d: Detection, img: np.ndarray, offset: tuple[int, int] = (0, 0)) -> bool:
        if not self.rejects or d.learned:
            return False
        x, y = d.x - offset[0], d.y - offset[1]
        patch = img[max(0, y):y + d.h, max(0, x):x + d.w]
        if patch.shape[0] < d.h * 0.8 or patch.shape[1] < d.w * 0.8:
            return False
        return any(r["slug"] == d.slug and similarity(patch, r["img"]) >= REJECT_MATCH for r in self.rejects)

    def filter(self, dets: list[Detection], img: np.ndarray, offset: tuple[int, int] = (0, 0)) -> list[Detection]:
        with self.lock:
            return [d for d in dets if not self.is_rejected(d, img, offset)]
