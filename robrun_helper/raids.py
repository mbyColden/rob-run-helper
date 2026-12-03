"""Raided bases: marks you put on the game's maps, kept in place when the map is moved or zoomed.

How the marks stay in place: each map you mark on is remembered as a picture ("view").
On every look at the screen, distinctive points of that picture (ORB features) are found
again and give the map's current position and zoom, so the marks follow it. While you zoom,
extra pictures of the same map are added automatically ("keyframes"), so even a deep zoom
into one district is still recognised. Only screen pixels are used, never game data.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

WORK_W = 1280          # screens are looked at this wide (keeps it fast at any resolution)
MIN_INLIERS = 22       # points that must agree to say "this map is on screen" (when marking)
WEAK_INLIERS = 12      # fewer are accepted while tracking, if the pictures also line up (AGREE)
AGREE = 0.2
KEYFRAME_BELOW = 70    # add a keyframe when the match gets this weak (zoomed far from the pictures we have)
MAX_KEYFRAMES = 16
ZOOM_STEP = 1.45     # also add one when zoomed this much in or out from the closest picture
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
    zoom: float = 1.0    # map zoom when it was marked (view -> screen scale): far below it, only the area is shown
    houses: list = field(default_factory=list)  # in-match map: every house on screen when marked (view px).
    # Each match places its houses differently, so this layout tells which match the mark belongs to.

    def minutes(self, now: float | None = None) -> int:
        return max(0, int(((now or time.time()) - self.t) // 60))


@dataclass
class _Key:
    file: str
    to_view: list         # 2x3 affine: keyframe pixels -> view pixels
    kp: object = None
    des: object = None
    img: object = None


@dataclass
class View:
    id: str
    keys: list = field(default_factory=list)
    count: int = 0        # how many raids were ever numbered on it (for default names)
    last_key: int = -1    # keyframe that matched last time (tried first: usually still the right zoom)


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


_FILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.png$")


def _safe_file(name) -> bool:
    """Map pictures are only ever read from the raids folder itself (no paths in raids.json)."""
    return isinstance(name, str) and bool(_FILE_RE.match(name))


def _clamp_int(v, default: int, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return int(min(hi, max(lo, v)))


def _affine(m) -> list:
    a = np.asarray(m, np.float64)
    if a.shape != (2, 3) or not np.isfinite(a).all():
        raise ValueError("bad transform")
    return a.tolist()


def _raid_from(r) -> "Raid | None":
    """One saved mark, or None if it is damaged (the others are still loaded)."""
    if not isinstance(r, dict):
        return None
    try:
        x, y, t = float(r["x"]), float(r["y"]), float(r["t"])
        zoom = float(r.get("zoom", 1.0))
        if not all(np.isfinite(v) for v in (x, y, t, zoom)) or zoom <= 0:
            return None
        houses = [[float(h[0]), float(h[1])] for h in r.get("houses") or []][:500]
        return Raid(str(r["id"])[:32], str(r["view"])[:32], x, y, t, str(r.get("name", ""))[:80],
                    str(r.get("note", ""))[:500], zoom, houses)
    except (KeyError, TypeError, ValueError, IndexError):
        return None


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
            if not isinstance(raw, dict):
                raise ValueError("not a JSON object")
        except Exception:
            # damaged file: keep it aside so the next save can't erase the user's marks for good
            try:
                self.path.replace(self.path.with_name(f"raids.bad-{int(time.time())}.json"))
            except OSError:
                pass
            return
        self.delay_min = _clamp_int(raw.get("delay_min"), 60, 5, 7 * 24 * 60)
        self.show_on_map = raw.get("show_on_map", True) is not False
        for v in raw.get("views", []) if isinstance(raw.get("views"), list) else []:
            try:
                keys = [_Key(k["file"], _affine(k["to_view"])) for k in v.get("keys", [])
                        if isinstance(k, dict) and _safe_file(k.get("file"))]
                view = View(str(v["id"]), keys, _clamp_int(v.get("count"), 0, 0, 10**6))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            view.keys = [k for k in view.keys if self._load_key(k)][:MAX_KEYFRAMES]
            if view.keys:
                self.views[view.id] = view
        for r in raw.get("raids", []) if isinstance(raw.get("raids"), list) else []:
            raid = _raid_from(r)
            if raid is not None and raid.view in self.views:
                self.raids.append(raid)

    def _load_key(self, k: _Key) -> bool:
        g = cv2.imread(str(self.folder / k.file), cv2.IMREAD_GRAYSCALE)
        if g is None:
            return False
        k.kp, k.des = self._orb.detectAndCompute(g, None)
        k.img = g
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
    @staticmethod
    def agreement(key_img: np.ndarray, gray: np.ndarray, M: np.ndarray) -> float:
        """How well the key picture, moved by M, lines up with the screen (edge correlation, -1..1).
        Catches wrong matches on repeated patterns (hexagons, labels) that the points alone can't."""
        q = 0.25
        h, w = gray.shape
        small = cv2.resize(gray, (round(w * q), round(h * q)), interpolation=cv2.INTER_AREA).astype(np.float32)
        S = np.float64([[q, 0, 0], [0, q, 0]])
        Mq = _compose(S, _compose(np.asarray(M, np.float64), np.float64([[1 / q, 0, 0], [0, 1 / q, 0]])))
        kq = cv2.resize(key_img, (round(key_img.shape[1] * q), round(key_img.shape[0] * q)),
                        interpolation=cv2.INTER_AREA).astype(np.float32)
        warped = cv2.warpAffine(kq, Mq, (small.shape[1], small.shape[0]), flags=cv2.INTER_LINEAR, borderValue=-1)
        mask = cv2.warpAffine(np.ones_like(kq), Mq, (small.shape[1], small.shape[0]), borderValue=0) > 0.5
        if mask.mean() < 0.1:
            return 0.0

        def edges(a):
            a = cv2.GaussianBlur(a, (0, 0), 1.0)
            return np.hypot(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1))
        a, b = edges(small)[mask], edges(warped)[mask]
        a, b = a - a.mean(), b - b.mean()
        den = float(np.sqrt((a * a).sum() * (b * b).sum()))
        return float((a * b).sum() / den) if den else 0.0

    def _match(self, key: _Key, kp, des, min_inliers: int = MIN_INLIERS) -> tuple[np.ndarray | None, int]:
        if des is None or key.des is None or len(des) < 8:
            return None, 0
        pairs = self._bf.knnMatch(key.des, des, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.8 * p[1].distance]
        if len(good) < min_inliers:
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
                idx = list(range(len(view.keys) - 1, -1, -1))  # newest keyframes first: usually the closest zoom
                if 0 <= view.last_key < len(view.keys):
                    idx.remove(view.last_key)
                    idx.insert(0, view.last_key)   # but the one that matched last frame before all
                for i in idx:
                    key = view.keys[i]
                    M, n = self._match(key, kp, des, min_inliers=WEAK_INLIERS)
                    if M is None or (best is not None and n <= best[1]):
                        continue
                    # few points are enough if the whole picture lines up; many points must line up too
                    if self.agreement(key.img, gray, M) < AGREE:
                        continue
                    best = (_compose(M, _invert(key.to_view)), n, float(np.hypot(M[0, 0], M[1, 0])))
                    view.last_key = i
                    if n >= 2 * KEYFRAME_BELOW:  # solid match: no need to try the other pictures
                        break
                if best is None:
                    continue
                to_screen, n, zoom = best
                self._last_view = view.id
                # keep pictures of the map at the zoom levels you use, so that the next step of
                # zoom (or the switch to the numbered district view) is still recognised
                far = zoom > ZOOM_STEP or zoom < 1 / ZOOM_STEP
                if learn and (n < KEYFRAME_BELOW or far) and len(view.keys) < MAX_KEYFRAMES:
                    self._add_key(view, gray, _invert(to_screen), kp, des)
                return view.id, to_screen, n
            return None

    def _add_key(self, view: View, gray: np.ndarray, to_view: np.ndarray, kp=None, des=None) -> _Key:
        file = f"{view.id}-{len(view.keys)}-{uuid.uuid4().hex[:6]}.png"
        cv2.imwrite(str(self.folder / file), gray)
        key = _Key(file, np.asarray(to_view, np.float64).tolist())
        key.img = gray
        if kp is None:
            kp, des = self._orb.detectAndCompute(gray, None)
        key.kp, key.des = kp, des
        view.keys.append(key)
        self.save()
        return key

    # -- marking ---------------------------------------------------------------
    def toggle_at(self, gray: np.ndarray, x: float, y: float, near_px: float = 28,
                  houses: list | None = None, tol: float = 30) -> tuple[str, Raid]:
        """F2: removes the mark under the cursor (x, y in work pixels), or adds one.

        houses: house icons on screen (work px) when this is the in-match map; the new mark
        remembers their layout, and marks of another match (other layout) are left alone.
        Returns ("removed" | "added", raid)."""
        with self.lock:
            found = self.locate(gray, learn=False)
            if found:
                vid, to_screen, _ = found
                for r in self.raids:
                    if r.view == vid and same_match(r, to_screen, houses or [], tol, gray.shape[1::-1]):
                        sx, sy = to_screen @ (r.x, r.y, 1)
                        if np.hypot(sx - x, sy - y) <= near_px:
                            self.raids.remove(r)
                            self.save()
                            return "removed", r
                view = self.views[vid]
                vx, vy = _invert(to_screen) @ (x, y, 1)
                zoom = float(np.hypot(to_screen[0, 0], to_screen[1, 0]))
            else:
                view = View(uuid.uuid4().hex[:8])
                self.views[view.id] = view
                self._add_key(view, gray, np.float64([[1, 0, 0], [0, 1, 0]]))
                self._last_view = view.id
                vx, vy = x, y
                zoom = 1.0
            view.count += 1
            inv = _invert(to_screen) if found else np.float64([[1, 0, 0], [0, 1, 0]])
            sig = [[round(float(v), 1) for v in inv @ (hx, hy, 1)] for hx, hy in (houses or [])]
            r = Raid(uuid.uuid4().hex[:8], view.id, float(vx), float(vy), time.time(), f"Base {view.count}",
                     zoom=zoom, houses=sig)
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


# -- house icons (in-match map) ---------------------------------------------------------
HOUSE_R = 0.032  # how far (in screen heights) a mark looks for its house icon


@dataclass
class House:
    x: float
    y: float
    own: bool  # lime green = your own base


def find_houses(bgr: np.ndarray, x: float, y: float, radius: float) -> list[House]:
    """House icons near (x, y) in a full-resolution screenshot, nearest first.

    The in-match map draws bases as solid white houses (yours in lime green). They can
    shift a little between zoom levels and between maps, so marks snap to the icon that
    is actually on screen instead of trusting a stored position. Only pixels are used."""
    h_img, w_img = bgr.shape[:2]
    pad = radius + 0.05 * h_img
    x0, y0 = max(0, int(x - pad)), max(0, int(y - pad))
    x1, y1 = min(w_img, int(x + pad) + 1), min(h_img, int(y + pad) + 1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return []
    crop = np.ascontiguousarray(bgr[y0:y1, x0:x1])
    k = max(3, round(h_img / 300)) + 2
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    lo, hi = 0.012 * h_img, 0.08 * h_img
    out = []
    for own, mask in ((False, cv2.inRange(crop, (229, 229, 229), (255, 255, 255))),   # white house
                      (True, cv2.inRange(crop, (0, 200, 140), (110, 255, 255)))):     # lime green: yours
        m = cv2.morphologyEx(mask, cv2.MORPH_OPEN, ker)
        n, _, st, cen = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            _, _, w, h, a = st[i]
            if not (lo <= w <= hi and lo <= h <= hi and 0.7 <= w / h <= 1.4 and a / (w * h) >= 0.5):
                continue
            cx, cy = cen[i][0] + x0, cen[i][1] + y0
            if np.hypot(cx - x, cy - y) <= radius:
                out.append(House(float(cx), float(cy), own))
    return sorted(out, key=lambda hs: np.hypot(hs.x - x, hs.y - y))


# -- presentation helpers (shared by the overlay and the settings tab) ----------------
def map_scale(m: np.ndarray) -> float:
    return float(np.hypot(m[0, 0], m[1, 0]))


def same_match(r: Raid, to_screen: np.ndarray, houses: list, tol: float, size) -> bool:
    """Is this mark from the match on screen? (always true for world-map marks)

    Every match puts its houses in other places. A mark made on the in-match map keeps the
    layout of the houses it saw; it is shown again only if its own house is on screen and
    the houses on screen are the ones it saw, no more, no less (a little shift is fine)."""
    if not r.houses:
        return True
    w, h = size
    pts = np.float64(houses).reshape(-1, 2)

    def found(vx, vy):
        sx, sy = to_screen @ (vx, vy, 1)
        if not (0 <= sx < w and 0 <= sy < h):
            return None  # off screen: can't tell
        return bool(len(pts)) and float(np.hypot(*(pts - (sx, sy)).T).min()) <= tol

    if found(r.x, r.y) is False:
        return False
    # compare both ways on what the screen shows: houses it saw that are missing, and houses
    # here that it never saw, both mean another match (houses often reuse nearby spots)
    sig = np.float64([to_screen @ (vx, vy, 1) for vx, vy in r.houses])
    def inside(a):  # away from the edges, where an icon may be cut and not seen
        return a[(a[:, 0] >= tol) & (a[:, 0] < w - tol) & (a[:, 1] >= tol) & (a[:, 1] < h - tol)]

    sig, pts = inside(sig), inside(pts)
    if not len(sig) or not len(pts):
        return True
    d = np.hypot(sig[:, None, 0] - pts[None, :, 0], sig[:, None, 1] - pts[None, :, 1])
    hits = int(min((d.min(1) <= tol).sum(), (d.min(0) <= tol).sum()))
    return hits >= 0.75 * max(len(sig), len(pts))


FAR = 0.5  # shown as an area once the map is zoomed out below half the zoom the base was marked at


def group_far(points: list[tuple[float, float, "Raid"]], radius: float) -> list[list[tuple[float, float, "Raid"]]]:
    """Groups marks that sit close together on screen (one badge per area when zoomed out)."""
    groups: list[list] = []
    for p in sorted(points, key=lambda p: -p[2].t):
        for g in groups:
            cx = sum(q[0] for q in g) / len(g)
            cy = sum(q[1] for q in g) / len(g)
            if np.hypot(p[0] - cx, p[1] - cy) <= radius:
                g.append(p)
                break
        else:
            groups.append([p])
    return groups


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
