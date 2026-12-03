"""Raided bases: marks you put on the game's maps, kept in place when the map is moved or zoomed.

How the marks stay in place: each map you mark on is remembered as a picture ("view").
On every look at the screen, distinctive points of that picture (ORB features) are found
again and give the map's current position and zoom, so the marks follow it. While you zoom,
extra pictures of the same map are added automatically ("keyframes"), so even a deep zoom
into one district is still recognised. Only screen pixels are used, never game data.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

WORK_W = 1280          # screens are looked at this wide (keeps it fast at any resolution)
MIN_INLIERS = 22       # points that must agree to say "this map is on screen"
KEYFRAME_BELOW = 70    # add a keyframe when the match gets this weak (zoomed far from the pictures we have)
MAX_KEYFRAMES = 10
DELAYS_MIN = (30, 60, 120, 240)


@dataclass
class Raid:
    id: str
    view: str            # which map picture it belongs to
    x: float             # position in that picture's pixels (work resolution)
    y: float
    t: float             # when it was raided (epoch seconds)
    name: str = ""
    note: str = ""

    def minutes(self, now: float | None = None) -> int:
        return max(0, int(((now or time.time()) - self.t) // 60))


@dataclass
class _Key:
    file: str
    to_view: list         # 2x3 affine: keyframe pixels -> view pixels
    kp: object = None
    des: object = None


@dataclass
class View:
    id: str
    keys: list = field(default_factory=list)
    count: int = 0        # how many raids were ever numbered on it (for default names)


def _feat():
    return cv2.ORB_create(3000, scaleFactor=1.2, nlevels=10, fastThreshold=12)


def _compose(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a after b, both 2x3 affine."""
    A = np.vstack([a, [0, 0, 1]])
    B = np.vstack([b, [0, 0, 1]])
    return (A @ B)[:2]


def _invert(m: np.ndarray) -> np.ndarray:
    return cv2.invertAffineTransform(np.asarray(m, np.float64))


def to_work(bgr: np.ndarray) -> tuple[np.ndarray, float]:
    """Grey picture at work resolution, and the factor screen pixels -> work pixels."""
    f = WORK_W / bgr.shape[1]
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    return cv2.resize(g, (WORK_W, round(bgr.shape[0] * f)), interpolation=cv2.INTER_AREA), f


class RaidBook:
    """All marks and map pictures, saved in <app dir>/raids/."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.raids: list[Raid] = []
        self.views: dict[str, View] = {}
        self.delay_min = 60
        self.show_on_map = True
        self.lock = threading.RLock()
        self._orb = _feat()
        self._bf = cv2.BFMatcher(cv2.NORM_HAMMING)
        self._last_view: str | None = None
        self.load()

    # -- storage -------------------------------------------------------------
    @property
    def path(self) -> Path:
        return self.folder / "raids.json"

    def load(self):
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except Exception:
            return
        self.delay_min = int(raw.get("delay_min", 60))
        self.show_on_map = bool(raw.get("show_on_map", True))
        self.raids = [Raid(**r) for r in raw.get("raids", [])]
        for v in raw.get("views", []):
            view = View(v["id"], [_Key(k["file"], k["to_view"]) for k in v.get("keys", [])], v.get("count", 0))
            view.keys = [k for k in view.keys if self._load_key(k)]
            if view.keys:
                self.views[view.id] = view
        self.raids = [r for r in self.raids if r.view in self.views]

    def _load_key(self, k: _Key) -> bool:
        g = cv2.imread(str(self.folder / k.file), cv2.IMREAD_GRAYSCALE)
        if g is None:
            return False
        k.kp, k.des = self._orb.detectAndCompute(g, None)
        return k.des is not None

    def save(self):
        with self.lock:
            data = {"delay_min": self.delay_min, "show_on_map": self.show_on_map,
                    "raids": [asdict(r) for r in self.raids],
                    "views": [{"id": v.id, "count": v.count,
                               "keys": [{"file": k.file, "to_view": np.asarray(k.to_view).tolist()} for k in v.keys]}
                              for v in self.views.values()]}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)

    # -- tracking ------------------------------------------------------------
    def _match(self, key: _Key, kp, des) -> tuple[np.ndarray | None, int]:
        if des is None or key.des is None or len(des) < 8:
            return None, 0
        pairs = self._bf.knnMatch(key.des, des, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
        if len(good) < MIN_INLIERS:
            return None, 0
        src = np.float32([key.kp[m.queryIdx].pt for m in good])
        dst = np.float32([kp[m.trainIdx].pt for m in good])
        M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4)
        if M is None or inl is None:
            return None, 0
        s = float(np.hypot(M[0, 0], M[1, 0]))
        if not 0.2 < s < 5 or abs(M[1, 0]) > 0.1 * s:  # the game's maps don't rotate
            return None, 0
        return M, int(inl.sum())

    def locate(self, gray: np.ndarray, learn: bool = True):
        """Finds a known map on the screen. Returns (view id, view->screen-work affine, strength) or None."""
        with self.lock:
            if not self.views:
                return None
            kp, des = self._orb.detectAndCompute(gray, None)
            order = sorted(self.views.values(), key=lambda v: v.id != self._last_view)
            for view in order:
                best = None
                for key in reversed(view.keys):  # newest keyframes first: usually the closest zoom
                    M, n = self._match(key, kp, des)
                    if M is not None and n >= MIN_INLIERS and (best is None or n > best[1]):
                        best = (_compose(M, _invert(key.to_view)), n)
                        if n >= 3 * KEYFRAME_BELOW:
                            break
                if best is None:
                    continue
                to_screen, n = best
                self._last_view = view.id
                if learn and n < KEYFRAME_BELOW and len(view.keys) < MAX_KEYFRAMES:
                    self._add_key(view, gray, _invert(to_screen), kp, des)
                return view.id, to_screen, n
            return None

    def _add_key(self, view: View, gray: np.ndarray, to_view: np.ndarray, kp=None, des=None) -> _Key:
        file = f"{view.id}-{len(view.keys)}-{uuid.uuid4().hex[:6]}.png"
        cv2.imwrite(str(self.folder / file), gray)
        key = _Key(file, np.asarray(to_view, np.float64).tolist())
        if kp is None:
            kp, des = self._orb.detectAndCompute(gray, None)
        key.kp, key.des = kp, des
        view.keys.append(key)
        self.save()
        return key

    # -- marking ---------------------------------------------------------------
    def toggle_at(self, gray: np.ndarray, x: float, y: float, near_px: float = 28) -> tuple[str, Raid]:
        """F2: removes the mark under the cursor (x, y in work pixels), or adds one.

        Returns ("removed" | "added", raid)."""
        with self.lock:
            found = self.locate(gray, learn=False)
            if found:
                vid, to_screen, _ = found
                for r in self.raids:
                    if r.view == vid:
                        sx, sy = to_screen @ (r.x, r.y, 1)
                        if np.hypot(sx - x, sy - y) <= near_px:
                            self.raids.remove(r)
                            self.save()
                            return "removed", r
                view = self.views[vid]
                vx, vy = _invert(to_screen) @ (x, y, 1)
            else:
                view = View(uuid.uuid4().hex[:8])
                self.views[view.id] = view
                self._add_key(view, gray, np.float64([[1, 0, 0], [0, 1, 0]]))
                self._last_view = view.id
                vx, vy = x, y
            view.count += 1
            r = Raid(uuid.uuid4().hex[:8], view.id, float(vx), float(vy), time.time(), f"Base {view.count}")
            self.raids.append(r)
            self.save()
            return "added", r

    def remove(self, raid_id: str):
        with self.lock:
            self.raids = [r for r in self.raids if r.id != raid_id]
            self.save()

    def restart(self, raid_id: str):
        with self.lock:
            for r in self.raids:
                if r.id == raid_id:
                    r.t = time.time()
            self.save()

    def edit(self, raid_id: str, **fields):
        with self.lock:
            for r in self.raids:
                if r.id == raid_id:
                    for k, v in fields.items():
                        setattr(r, k, v)
            self.save()

    def clear(self):
        with self.lock:
            self.raids = []
            for v in self.views.values():
                for k in v.keys:
                    try:
                        (self.folder / k.file).unlink()
                    except OSError:
                        pass
            self.views = {}
            self.save()

    def sorted_raids(self) -> list[Raid]:
        return sorted(self.raids, key=lambda r: -r.t)


# -- presentation helpers (shared by the overlay and the settings tab) ----------------
def age_color(minutes: int, delay: int) -> tuple[int, int, int]:
    """Red right after the raid, orange as time passes, green once the delay is over."""
    if minutes >= delay:
        return (120, 230, 140)
    t = minutes / max(1, delay)
    a, b = (255, 76, 64), (255, 190, 60)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def age_text(minutes: int, delay: int, short: bool = False) -> str:
    if minutes >= delay:
        return "raidable ?"
    if minutes < 60:
        return f"{minutes} min" if short else f"il y a {minutes} min"
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d}" if short else f"il y a {h} h {m:02d}"


def delay_text(minutes: int) -> str:
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h" + (f" {minutes % 60:02d}" if minutes % 60 else "")
