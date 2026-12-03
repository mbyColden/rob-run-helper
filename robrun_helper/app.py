"""ROB RUN helper: overlay that marks items worth keeping (UI text in French)."""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

from .data import GameData, ItemInfo, app_dir, fmt_money  # noqa: F401
from .changes import ChangeTracker
from .detect import CELL_TO_ICON, Detection, Scanner, load_template, nms
from .icons import ensure_icons
from .render import KEY as KEY_RGB, Box, SetRow, SetView, k, tier_key, tier_rgb

log = logging.getLogger("robrun")
from .stacks import estimate_cell_px, read_count

# allowed range of numeric settings: a hand-edited or damaged config can't break the helper
LIMITS = {"threshold": (0.5, 0.99), "other_threshold": (0.5, 0.99), "color_threshold": (0.2, 0.95),
          "scan_interval": (0.02, 5.0), "monitor": (1, 16), "min_price_to_show": (0, 10**9),
          "scale": (0.05, 5.0), "cell_px": (10.0, 600.0), "ui_scale": (0.4, 4.0),
          "panel_x": (-10000, 10000), "panel_y": (-10000, 10000)}


def _coerce(name: str, default, value):
    """value if it has the right shape for this setting, else raises ValueError."""
    if value is None and name in ("region", "scale", "cell_px", "calib_size", "ui_scale"):
        return None
    ref = default
    if ref is None:  # optional numbers / lists
        ref = [] if name in ("region", "calib_size") else 1.0
    if isinstance(ref, bool):
        if not isinstance(value, bool):
            raise ValueError(name)
        return value
    if isinstance(ref, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            raise ValueError(name)
        lo, hi = LIMITS.get(name, (-1e9, 1e9))
        value = min(hi, max(lo, value))
        return int(value) if isinstance(ref, int) else float(value)
    if isinstance(ref, list):
        if not isinstance(value, list) or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                  for v in value):
            raise ValueError(name)
        n = {"region": 4, "calib_size": 2, "scan_area": 4, "inventory_anchor": 4}.get(name)
        if n and len(value) != n:
            raise ValueError(name)
        return list(value)
    return value


@dataclass
class Config:
    version: int = 4
    monitor: int = 1                 # 1 = primary monitor (mss numbering)
    region: list[int] | None = None  # [x, y, w, h] in pixels; overrides scan_area
    scan_area: list[float] = field(default_factory=lambda: [0.22, 0.08, 0.78, 0.80])  # fraction of screen
    scale: float | None = None       # icon scale, found automatically the first time an inventory is open
    cell_px: float | None = None     # inventory cell size in pixels, found with the scale
    calib_size: list[int] | None = None  # screen size the two values above were found at
    tiers: dict = field(default_factory=lambda: {"or": True, "violet": True, "vert": True})  # crates to highlight
    show_panel: bool = True          # collections panel on the left
    read_stacks: bool = True         # read stack sizes (the small numbers) for stackable items
    threshold: float = 0.80          # collection items + keys: raise if wrong boxes, lower if missed
    other_threshold: float = 0.85    # every other item (price tags only): stricter to avoid wrong prices
    color_threshold: float = 0.55
    show_all_prices: bool = True     # tiny sell price on every recognised item
    show_keys: bool = True
    min_price_to_show: int = 0       # hide price tags below this
    continuous: bool = True          # scan by itself whenever an inventory is open
    scan_interval: float = 0.1       # pause between looks while an inventory is open (unchanged = almost free)
    inventory_anchor: list[float] = field(default_factory=lambda: [0.905, 0.825, 0.075, 0.05])
    ui_scale: float | None = None    # size of labels and panel; default follows screen height (1.0 at 1440p)
    panel_x: int = 24                # where the collections panel goes (pixels)
    panel_y: int = 330
    hotkeys: dict = field(default_factory=lambda: {
        "scan": "F8", "auto": "F9", "clear": "F10", "calibrate": "F7", "debug": "ctrl+F6", "quit": "ctrl+F12",
        "settings": "F1", "raid": "F2", "teach": "F6"})

    @classmethod
    def path(cls) -> Path:
        return app_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        p = cls.path()
        if p.exists():
            try:
                raw = json.loads(p.read_text("utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("not a JSON object")
            except Exception as e:
                # unreadable: keep a copy for the user instead of silently overwriting it
                log.warning("could not read %s: %s; using defaults (copy kept as config.bad.json)", p, e)
                try:
                    p.replace(p.with_name("config.bad.json"))
                except OSError:
                    pass
            else:
                return cls.from_dict(raw)
        c = cls()
        c.save()
        return c

    @classmethod
    def from_dict(cls, raw: dict) -> "Config":
        """Settings from a saved config: unknown keys are ignored, bad values fall back to defaults."""
        from .hotkeys import parse
        raw = dict(raw)
        version = raw.get("version", 1) if isinstance(raw.get("version"), int) else 1
        if version < 3:
            raw.pop("scan_interval", None)  # looks are much cheaper since v3: use the new default
        if version < 2:  # v1 config: take the new defaults for changed options
            for k in ("show_all_prices", "min_price_to_show", "auto_interval", "hotkeys"):
                raw.pop(k, None)
        hk = raw.get("hotkeys")
        if version < 4 and isinstance(hk, dict) and str(hk.get("debug", "")).upper() == "F6":
            hk["debug"] = "ctrl+F6"  # F6 now corrects a detection; the screenshot moved to Ctrl+F6
        c = cls()
        defaults = cls()
        for key, v in raw.items():
            if key == "version" or not hasattr(c, key):
                continue
            try:
                if key == "hotkeys":
                    for name, combo in (v.items() if isinstance(v, dict) else ()):
                        try:
                            if name in c.hotkeys and isinstance(combo, str):
                                parse(combo)  # raises on a key name that doesn't exist
                                c.hotkeys[name] = combo
                        except ValueError:
                            log.warning("config: ignoring bad hotkey %s: %r", name, combo)
                elif key == "tiers":
                    if isinstance(v, dict):
                        c.tiers.update({t: bool(on) for t, on in v.items() if t in c.tiers})
                else:
                    setattr(c, key, _coerce(key, getattr(defaults, key), v))
            except (ValueError, KeyError, TypeError):
                log.warning("config: ignoring bad value for %s: %r", key, v)
        c.version = cls.version
        return c

    def save(self):
        p = self.path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), "utf-8")
        tmp.replace(p)  # never leaves a half-written config behind


def enabled_set(item: ItemInfo, tiers: dict | None = None):
    """Most profitable collection set of the item among the crate tiers switched on (None if none)."""
    sets = [s for s, _ in item.sets if tiers is None or tiers.get(tier_key(s.crate_value), True)]
    return max(sets, key=lambda s: s.gain, default=None)


def describe(item: ItemInfo, tiers: dict | None = None) -> tuple[str, str]:
    """(short badge, longer description)."""
    best = enabled_set(item, tiers)
    if best is not None:
        qty = max(q for s, q in item.sets if s is best)
        need = f" (il en faut {qty})" if qty > 1 else ""
        return k(best.crate_value), f"{item.name}{need} · se vend {fmt_money(item.sell)}"
    if item.is_key:
        return "CLÉ", key_note(item.text or item.name)
    return fmt_money(item.sell), item.name


def key_note(text: str) -> str:
    """'Opens the safe in the Pharmacy in Downtown.' -> 'Coffre · Pharmacy · Downtown'."""
    t = text.strip().rstrip(".")
    for en, fr in (("Opens the safe in one of the ", "Coffre · un des "), ("Opens the safe in the ", "Coffre · "),
                   ("Opens the safe in ", "Coffre · "),
                   ("Opens the locked room in one of the ", "Salle fermée · un des "),
                   ("Opens the locked room in the ", "Salle fermée · "), ("Opens the locked room in ", "Salle fermée · "),
                   ("Opens the ", "Ouvre : ")):
        if t.startswith(en):
            t = fr + t[len(en):]
            break
    return t.replace(" in the ", " · ").replace(" in ", " · ")


def panel_for(dets: list[Detection], data: GameData, limit: int = 6, tiers: dict | None = None) -> list[SetView]:
    """Collection sets touched by what's on screen, most complete first (only the tiers switched on)."""
    counts: dict[str, int] = {}
    dets = [d for d in dets if d.slug in data.items]
    for d in dets:
        counts[d.slug] = counts.get(d.slug, 0) + max(1, d.count)
    touched = {}
    for slug in counts:
        for s, _ in data.items[slug].sets:
            if tiers is None or tiers.get(tier_key(s.crate_value), True):
                touched[s.id] = s
    views = []
    for s in touched.values():
        rows = [SetRow(data.items[slug].name if slug in data.items else slug, counts.get(slug, 0), q,
                       data.items[slug].sell if slug in data.items else 0) for slug, q in s.need]
        views.append(SetView(s.crate_value, s.gain, rows))
    views.sort(key=lambda v: (v.done / len(v.rows), sum(min(1, r.have / r.need) for r in v.rows), v.crate_value),
               reverse=True)
    return views[:limit]


def attach_counts(dets: list[Detection], img: np.ndarray, offset: tuple[int, int],
                  data: GameData, cell_px: float | None) -> None:
    """Fill in Detection.count for stackable items by reading the number in their corner."""
    if not cell_px:
        return
    for d in dets:
        it = data.items.get(d.slug)
        if it is None or (it.stack or 0) <= 1:
            continue
        w, h = it.cells
        cx = d.x - offset[0] + d.w / 2
        cy = d.y - offset[1] + d.h / 2
        corner = (int(cx + w * cell_px / 2), int(cy + h * cell_px / 2))
        d.count = read_count(img, corner, cell_px) or 1


def boxes_for(dets: list[Detection], data: GameData, cfg: Config) -> list[Box]:
    """Collection items and keys get a highlighted frame; everything else just a small price tag."""
    out = []
    for d in dets:
        it = data.items.get(d.slug)
        if it is None:
            continue
        # draw on the item's whole cell area when the cell size is known, else around the icon
        if cfg.cell_px:
            w, h = it.cells
            cx, cy = d.x + d.w / 2, d.y + d.h / 2
            bw, bh = round(w * cfg.cell_px), round(h * cfg.cell_px)
            x, y = round(cx - bw / 2), round(cy - bh / 2)
        else:
            pad = 6
            x, y, bw, bh = d.x - pad, d.y - pad, d.w + 2 * pad, d.h + 2 * pad
        total = it.sell * max(1, d.count)
        price = total if (cfg.show_all_prices and it.sell and total >= cfg.min_price_to_show) else 0
        best = enabled_set(it, cfg.tiers)
        if best is not None:
            badge, _ = describe(it, cfg.tiers)
            out.append(Box(x, y, bw, bh, "set", tier_rgb(best.crate_value), badge, price, d.count))
        elif it.is_key and cfg.show_keys:
            badge, note = describe(it)
            out.append(Box(x, y, bw, bh, "key", KEY_RGB, badge, price, d.count, note))
        elif price:
            out.append(Box(x, y, bw, bh, "price", None, "", price, d.count))
    return out


class InventoryGate:
    """Tells whether an inventory is open by checking a small piece of fixed UI.

    The reference picture (the "ESC  FERMER" button corner by default) is taken
    from your own screen when you calibrate, so it matches your language and resolution.
    """
    PAD = 8

    def __init__(self, rel: list[float], ref_path: Path):
        self.rel = rel
        self.ref_path = ref_path
        self.ref = None
        if ref_path.exists():
            import cv2
            self.ref = cv2.imread(str(ref_path), cv2.IMREAD_GRAYSCALE)

    def rect(self, mon: dict, pad: int = 0) -> dict:
        x, y, w, h = self.rel
        W, H = mon["width"], mon["height"]
        return {"left": mon["left"] + max(0, round(x * W) - pad), "top": mon["top"] + max(0, round(y * H) - pad),
                "width": round(w * W) + 2 * pad, "height": round(h * H) + 2 * pad}

    def learn(self, full_bgr: np.ndarray, mon: dict):
        import cv2
        r = self.rect({"left": 0, "top": 0, "width": mon["width"], "height": mon["height"]})
        crop = full_bgr[r["top"]:r["top"] + r["height"], r["left"]:r["left"] + r["width"]]
        self.ref = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        cv2.imwrite(str(self.ref_path), self.ref)

    def is_open(self, padded_bgr: np.ndarray) -> bool:
        if self.ref is None:
            return True  # not calibrated yet: assume open
        import cv2
        g = cv2.cvtColor(padded_bgr, cv2.COLOR_BGR2GRAY)
        if g.shape[0] < self.ref.shape[0] or g.shape[1] < self.ref.shape[1]:
            return False
        res = np.nan_to_num(cv2.matchTemplate(g, self.ref, cv2.TM_CCOEFF_NORMED))
        return float(res.max()) >= 0.7


class App:
    """Ties it together: screen capture, recognition, overlay, settings window, tray icon, hotkeys."""
    AUTO_SETUP_EVERY = 1.5   # seconds between grid checks while not set up yet
    REGATE_EVERY = 3.0       # seconds between grid checks while the learned gate says "closed"

    def __init__(self, cfg: Config, data: GameData, scanner: Scanner, calib_scanner: Scanner):
        import mss
        self.cfg, self.data, self.scanner, self.calib_scanner = cfg, data, scanner, calib_scanner
        self.sct_factory = getattr(mss, "MSS", None) or mss.mss
        with self.sct_factory() as s:
            mons = s.monitors
        if not 1 <= cfg.monitor < len(mons):  # that screen was unplugged: use the main one
            log.warning("monitor %s not found (%d screens): using monitor 1", cfg.monitor, len(mons) - 1)
            cfg.monitor = 1
        self.monitor = mons[cfg.monitor]
        from .overlay import Overlay
        ui = cfg.ui_scale or (1.15 * self.monitor["height"] / 1440)
        self.overlay = Overlay(self.monitor, ui, (cfg.panel_x, cfg.panel_y))
        self.auto = cfg.continuous
        self.busy = threading.Lock()
        self.gate = InventoryGate(cfg.inventory_anchor, app_dir() / "inventory-anchor.png")
        self.settings = None
        self.tray = None
        self._icons: dict = {}
        self._last_dets: list[Detection] = []
        self.changes = ChangeTracker()
        from .raids import RaidBook
        self.raids = RaidBook(app_dir() / "raids")
        from .learn import Corrections
        self.learned = Corrections(app_dir() / "learned")
        self.scanner.set_learned(self.learned.templates(set(data.items)))
        self.scanner.veto = self.learned.is_rejected  # "pas ça" corrections (F6)
        self._grid_off = 0       # full scans in a row where the grid no longer has the learned size
        self._started = time.monotonic()
        self._setup_hint_shown = False
        self._inv_open = False
        self._snaps: dict[str, tuple[float, float, float]] = {}  # raid id -> offset to its house icon
        self._map_force = False
        self._last_full = 0.0
        self._last_img = None
        size = [self.monitor["width"], self.monitor["height"]]
        if cfg.calib_size and cfg.calib_size != size:
            # resolution changed: what was learned no longer fits, so it is found again automatically
            log.info("screen size changed from %s to %s: setting up again", cfg.calib_size, size)
            self.forget_setup()
        self.scanner.skip = set() if cfg.show_all_prices else set(self.scanner.strict)

    # -- state -------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        return bool(self.scanner.scale and self.cfg.cell_px)

    def warnings(self) -> list[str]:
        """Things the user should know about (old prices, missing icons...)."""
        return list(self.data.warnings)

    def state_text(self) -> str:
        W, H = self.monitor["width"], self.monitor["height"]
        warn = self.warnings()
        if warn:
            return "⚠ " + " · ".join(warn)
        if not self.ready:
            return f"Configuration automatique : ouvre un inventaire en jeu · {W}×{H}"
        if not self.auto:
            return "En pause"
        return f"Actif · cases de {self.cfg.cell_px:.0f} px · {W}×{H}"

    def forget_setup(self):
        self.cfg.scale = self.cfg.cell_px = self.cfg.calib_size = None
        self.scanner.scale = None
        self.gate.ref = None
        try:
            self.gate.ref_path.unlink()
        except OSError:
            pass
        self.cfg.save()

    def toast(self, text: str, color="#e8e6e3", ms: int = 2500):
        self.overlay.call(self.overlay.status, text, color, ms)

    # -- capture -----------------------------------------------------------------------
    def scan_rect(self) -> dict:
        mon = self.monitor
        if self.cfg.region:
            x, y, w, h = self.cfg.region
            return {"left": mon["left"] + x, "top": mon["top"] + y, "width": w, "height": h}
        x, y, w, h = self.cfg.scan_area
        W, H = mon["width"], mon["height"]
        return {"left": mon["left"] + round(x * W), "top": mon["top"] + round(y * H),
                "width": round(w * W), "height": round(h * H)}

    def grab(self, rect: dict | None = None) -> tuple[np.ndarray, tuple[int, int]]:
        mon = rect or self.scan_rect()
        with self.sct_factory() as s:
            shot = np.asarray(s.grab(mon))[:, :, :3]  # BGRA -> BGR
        # positions are relative to the monitor the overlay covers (it may not start at 0,0)
        return np.ascontiguousarray(shot), (mon["left"] - self.monitor["left"], mon["top"] - self.monitor["top"])

    def _grab_full(self):
        full, _ = self.grab(dict(self.monitor))
        r = self.scan_rect()
        ox, oy = r["left"] - self.monitor["left"], r["top"] - self.monitor["top"]
        return full, full[oy:oy + r["height"], ox:ox + r["width"]]

    def _grid_cell(self, img) -> float | None:
        cell = estimate_cell_px(img)
        H = self.monitor["height"]
        return cell if cell and 0.03 * H <= cell <= 0.12 * H else None

    # -- scanning ----------------------------------------------------------------------
    FULL_SCAN_EVERY = 5.0  # seconds: safety net on top of the change tracking

    def scan(self):
        """Looks at the inventory. Only the parts that changed since the last look are scanned
        again; a first look shows collection items and keys first, then prices."""
        if not self.busy.acquire(blocking=False):
            return
        try:
            if not self.ready:
                self.toast("Pas encore configuré : ouvre un inventaire en jeu, la configuration est automatique.", "#ffb02e", 4000)
                return
            t0 = time.perf_counter()
            img, off = self.grab()
            regions = self.changes.update(img, self.cfg.cell_px)
            if time.monotonic() - self._last_full > self.FULL_SCAN_EVERY:
                regions = None
            if regions == []:
                return  # nothing moved: keep what's drawn
            if regions is None:
                dets = self._full_scan(img, off)
            else:
                dets = self._partial_scan(img, off, regions)
            self._last_dets = dets
            self.redraw()
            ms = (time.perf_counter() - t0) * 1000
            log.debug("scan %s: %d items in %.0f ms", "full" if regions is None else f"{len(regions)} areas", len(dets), ms)
            if not self.auto:
                self.toast(f"{len(dets)} objets reconnus ({ms:.0f} ms)", "#e8e6e3", 1500)
        except Exception as e:
            log.exception("scan failed")
            self.toast(f"Le scan a échoué ({e.__class__.__name__}). Détails dans helper.log.", "#f87171", 5000)
        finally:
            self.busy.release()

    EXHAUSTIVE_EVERY = 30.0  # seconds: a full search off the grid too (items outside the grid, odd panels)

    def _detect(self, img, off, skip: set[str] | None = None, lines=None) -> list[Detection]:
        # extra items to leave out for this look only (the shared setting is never touched here,
        # so a change made in the menu during a scan isn't undone)
        if lines is False:  # exhaustive search
            dets = self.scanner.scan(img, off, skip=skip)
        else:
            dets = self.scanner.scan(img, off, cell_px=self.cfg.cell_px, lines=lines, skip=skip)
        if self.cfg.read_stacks:
            attach_counts(dets, img, off, self.data, self.cfg.cell_px)
        return dets

    def _full_scan(self, img, off) -> list[Detection]:
        from .detect import grid_lines
        now = time.monotonic()
        self._last_full = now
        self._check_grid(img)
        if now - getattr(self, "_last_exhaustive", 0.0) > self.EXHAUSTIVE_EVERY:
            self._last_exhaustive = now
            lines = False
        else:
            lines = grid_lines(img, self.cfg.cell_px) or False  # no grid found: search everywhere
        self._lines = (lines, img.shape[:2]) if lines else None
        prices = set(self.scanner.strict) - self.scanner.skip
        if not prices:
            return self._detect(img, off, lines=lines)
        # what matters most is on screen in a fraction of the time, prices follow
        first = self._detect(img, off, skip=prices, lines=lines)
        self._last_dets = first
        self.redraw()
        rest = self._detect(img, off, skip=set(self.scanner.templates_slugs) - prices, lines=lines)
        return nms(first + rest)

    def _partial_scan(self, img, off, regions) -> list[Detection]:
        from .changes import overlaps, union, clip
        H, W = img.shape[:2]
        pad = round(self.cfg.cell_px / 2)
        keep = []
        for d in self._last_dets:
            box = clip((d.x - off[0] - pad, d.y - off[1] - pad, d.w + 2 * pad, d.h + 2 * pad), W, H)
            hit = [i for i, r in enumerate(regions) if overlaps(box, r)]
            if hit:  # an item touched by a change is looked at again, in full
                for i in hit:
                    regions[i] = union(regions[i], box)
            else:
                keep.append(d)
        found = []
        known = getattr(self, "_lines", None)
        for x, y, w, h in regions:
            sub = np.ascontiguousarray(img[y:y + h, x:x + w])
            if not sub.size:
                continue
            lines = False
            if known and known[1] == img.shape[:2]:  # grid lines of the last full look, moved into this area
                xl = [v - x for v in known[0][0] if -1 <= v - x <= w + 1]
                yl = [v - y for v in known[0][1] if -1 <= v - y <= h + 1]
                lines = (xl, yl) if len(xl) >= 2 and len(yl) >= 2 else False
            found += self._detect(sub, (off[0] + x, off[1] + y), lines=lines)
        return nms(keep + found)

    def redraw(self):
        """Draws the last scan again with the current settings (used when a setting changes)."""
        dets = self._last_dets
        boxes = boxes_for(dets, self.data, self.cfg)
        panel = panel_for(dets, self.data, tiers=self.cfg.tiers) if self.cfg.show_panel else []
        self.overlay.call(self.overlay.draw, boxes, panel)

    def clear(self):
        self._last_dets = []
        self.changes.reset()
        self.overlay.call(self.overlay.clear)

    def _check_grid(self, img):
        """The in-game interface size can change (game update, UI scale option): when the grid
        no longer has the learned cell size twice in a row, everything is set up again."""
        cell = self._grid_cell(img)
        if cell and self.cfg.cell_px and abs(cell - self.cfg.cell_px) > 0.05 * self.cfg.cell_px:
            self._grid_off += 1
        else:
            self._grid_off = 0
        if self._grid_off >= 3:  # 15 s in a row: not just another panel opened for a moment
            self._grid_off = 0
            log.info("grid is now %.1f px (was %.1f): setting up again", cell, self.cfg.cell_px)
            full, img2 = self._grab_full()
            if self.auto_setup(full, img2, quiet=True):
                self.toast("Taille de l'interface changée : helper réajusté automatiquement.", "#4ade80", 4000)

    # -- setup -------------------------------------------------------------------------
    def auto_setup(self, full=None, img=None, quiet=False) -> bool:
        """Learns everything from one look at an open inventory: cell size, icon scale and
        the "ESC FERMER" corner. Works with an empty inventory too. Returns True on success."""
        if full is None:
            full, img = self._grab_full()
        cell = self._grid_cell(img)
        if not cell:
            return False
        scale, score = self.calib_scanner.auto_calibrate(img, cell)
        self.cfg.scale, self.cfg.cell_px = round(scale, 4), round(cell, 1)
        self.cfg.calib_size = [self.monitor["width"], self.monitor["height"]]
        self.scanner.scale = self.cfg.scale
        self.gate.learn(full, self.monitor)
        self.cfg.save()
        log.info("auto setup: cell %.1f px, scale %.4f (item score %.2f)", cell, scale, score)
        if not quiet:
            self.toast("Prêt ! Le helper s'affiche dès qu'un inventaire est ouvert.", "#4ade80", 5000)
        self.refresh_settings()
        return True

    def calibrate(self):
        """F7 / "Recalibrer": the automatic setup, with the slower full search as a fallback."""
        with self.busy:
            self.clear()
            self.toast("Calibrage... garde l'inventaire ouvert", "#ffb02e", 0)
            full, img = self._grab_full()
            if self.auto_setup(full, img):
                return
            scale, score = self.calib_scanner.calibrate(img, log=log.info)
            if score < 0.7:
                self.toast("Aucun inventaire reconnu. Ouvre un inventaire en jeu, puis réessaie.", "#f87171", 6000)
                return
            self.cfg.scale = round(scale, 4)
            self.scanner.scale = self.cfg.scale
            self.cfg.cell_px = round(CELL_TO_ICON * scale * self.scanner.icon_cell_px, 1)
            self.cfg.calib_size = [self.monitor["width"], self.monitor["height"]]
            self.cfg.save()
            self.gate.learn(full, self.monitor)
            self.toast("Calibré ! Le helper s'affiche dès qu'un inventaire est ouvert.", "#4ade80", 4000)
            self.refresh_settings()

    def request_calibrate(self):
        threading.Thread(target=self.calibrate, daemon=True).start()

    # -- loop --------------------------------------------------------------------------
    def _inventory_open(self) -> bool:
        try:
            anchor, _ = self.grab(self.gate.rect(self.monitor, InventoryGate.PAD))
            return self.gate.is_open(anchor)
        except Exception:
            return False

    def _loop(self):
        """Scan continuously while an inventory is open; cheap checks only otherwise."""
        was_open = False
        last_check = 0.0
        while True:
            try:
                if not self.auto:
                    time.sleep(0.3)
                    continue
                now = time.monotonic()
                if not self.ready:
                    if now - last_check >= self.AUTO_SETUP_EVERY:
                        last_check = now
                        with self.busy:
                            self.auto_setup()
                    if not self.ready and not self._setup_hint_shown and now - self._started > 600:
                        self._setup_hint_shown = True  # 10 min without finding an inventory grid
                        self.toast(f"Inventaire toujours pas reconnu. Ouvre-le puis {self.cfg.hotkeys['calibrate']}. "
                                   "Si le jeu a changé d'interface, une capture (Ctrl+F6) aide à corriger.",
                                   "#ffb02e", 9000)
                    time.sleep(0.2)
                    continue
                is_open = self._inventory_open()
                if not is_open and now - last_check >= self.REGATE_EVERY:
                    # self-healing: the grid is on screen but the learned corner doesn't match
                    # (other language, moved UI...): learn the corner again
                    last_check = now
                    full, img = self._grab_full()
                    cell = self._grid_cell(img)
                    if cell and abs(cell - self.cfg.cell_px) <= 0.05 * self.cfg.cell_px:
                        log.info("grid visible but gate closed: learning the gate again")
                        self.gate.learn(full, self.monitor)
                        is_open = True
                self._inv_open = is_open
                if is_open:
                    self.scan()
                    was_open = True
                    time.sleep(self.cfg.scan_interval)
                else:
                    if was_open:
                        self.clear()
                        was_open = False
                    time.sleep(0.1)
            except Exception:
                log.exception("loop error")
                time.sleep(1)

    # -- raided bases on the map --------------------------------------------------------
    MAP_FPS = 12
    MAP_IDLE_FPS = 2  # while no marked map is on screen

    def cursor_pos(self) -> tuple[int, int]:
        """Mouse position relative to the monitor (screen centre where unavailable)."""
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            pt = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return pt.x - self.monitor["left"], pt.y - self.monitor["top"]
        return self.monitor["width"] // 2, self.monitor["height"] // 2

    def mark_raid(self):
        """F2: marks the base under the mouse as raided, or removes the mark that's there."""
        from .raids import HOUSE_R, find_houses, to_work
        try:
            full, _ = self.grab(dict(self.monitor))
            gray, f = to_work(full)
            x, y = self.cursor_pos()
            radius = HOUSE_R * full.shape[0]
            houses = find_houses(full, x, y, radius)
            if houses and houses[0].own:
                self.toast("C'est ta propre base, elle ne se marque pas", "#e8e6e3", 2500)
                return
            layout = None
            if houses:  # in-match map: the mark sits on the house icon, and remembers this match's houses
                x, y = houses[0].x, houses[0].y
                layout = [(h.x * f, h.y * f) for h in self._all_houses(full) if not h.own]
            what, r = self.raids.toggle_at(gray, x * f, y * f, near_px=34 * f * self.overlay.ui_scale,
                                           houses=layout, tol=radius * f)
        except Exception:
            log.exception("marking a raid failed")
            self.toast("Impossible de marquer cette base. Détails dans helper.log.", "#f87171", 4000)
            return
        if what == "added":
            self.toast(f"{r.name} marquée comme raidée · F1 › Raids pour ajouter une note", "#f87171", 2500)
        else:
            self.toast(f"Marque retirée : {r.name}", "#e8e6e3", 2000)
        self.raids_changed()

    def raids_changed(self):
        self._map_force = True
        if self.settings is not None:
            self.overlay.call(lambda: self.settings.select(getattr(self.settings, "_page", "settings")))

    @staticmethod
    def _all_houses(full):
        from .raids import find_houses
        h, w = full.shape[:2]
        return find_houses(full, w / 2, h / 2, float(np.hypot(w, h)))

    def _snap(self, houses: list, radius: float, near: list) -> list:
        """Moves each mark onto the house icon really on screen near it.

        Houses shift a little with the zoom, so nothing is trusted as fixed: every frame each
        mark takes the free house closest to where the map says it should be. The last offset
        is kept briefly so a missed frame doesn't make it jump."""
        now = time.monotonic()
        taken, out = set(), []
        for sx, sy, r in near:
            best = None
            for i, h in enumerate(houses):
                d = float(np.hypot(h.x - sx, h.y - sy))
                if not h.own and i not in taken and d <= radius and (best is None or d < best[0]):
                    best = (d, i, h)
            if best is not None:
                taken.add(best[1])
                self._snaps[r.id] = (best[2].x - sx, best[2].y - sy, now)
            off = self._snaps.get(r.id)
            if off and now - off[2] < 1.0:
                sx, sy = sx + off[0], sy + off[1]
            out.append((sx, sy, r))
        return out

    def _map_marks(self, view_id: str, to_screen: np.ndarray, f: float, full=None):
        from .raids import FAR, HOUSE_R, age_color, age_text, group_far, map_scale, same_match
        from .render import MapMark, MapPanel
        book = self.raids
        delay = book.delay_min
        marks, rows = [], []
        near, far = [], []
        zoom_now = map_scale(to_screen)
        houses, radius = [], 0.0
        if full is not None and any(r.houses and r.view == view_id for r in book.raids):
            houses = self._all_houses(full)  # in-match map: which houses are on screen right now
            radius = HOUSE_R * full.shape[0]
            work = [(h.x * f, h.y * f) for h in houses if not h.own]
            size = (round(full.shape[1] * f), round(full.shape[0] * f))
        here = []
        for r in book.sorted_raids():
            m = r.minutes()
            c = age_color(m, delay)
            rows.append((r.name, age_text(m, delay, short=True), c, m >= delay))
            if r.view != view_id:
                continue
            if r.houses and not (houses and same_match(r, to_screen, work, radius * f, size)):
                continue  # a mark from another match: its houses aren't here
            here.append(rows[-1])
            sx, sy = to_screen @ (r.x, r.y, 1)
            (far if zoom_now < FAR * r.zoom else near).append((sx / f, sy / f, r))
        if houses:
            near = self._snap(houses, radius, near)
        for sx, sy, r in near:  # zoomed in (numbered view): exactly which base
            m = r.minutes()
            marks.append(MapMark(round(sx), round(sy), age_color(m, delay), min(1.0, m / delay), r.name,
                                 age_text(m, delay)))
        u = self.overlay.ui_scale
        for g in group_far(far, radius=150 * u):  # zoomed out: only that you raided this area
            r = g[0][2]                          # most recent raid of the area
            m = r.minutes()
            cx = sum(p[0] for p in g) / len(g)
            cy = sum(p[1] for p in g) / len(g)
            title = "Raidé ici" if len(g) == 1 else f"{len(g)} bases raidées"
            marks.append(MapMark(round(cx), round(cy), age_color(m, delay), min(1.0, m / delay), title,
                                 age_text(m, delay), count=len(g)))
        n = len(book.raids)
        from .raids import delay_text
        if houses:  # in-match map: only this match's bases, other matches don't matter here
            k = len(here)
            panel = MapPanel("CETTE PARTIE", f"{k} base{'s' if k > 1 else ''} raidée{'s' if k > 1 else ''}"
                             f" · {n} au total", here)
        else:
            panel = MapPanel("BASES RAIDÉES", f"{n} base{'s' if n > 1 else ''} · délai {delay_text(delay)}", rows)
        return marks, panel

    def _map_loop(self):
        """While a map you marked on is on screen, keeps the marks on it (follows pan and zoom)."""
        from .raids import to_work
        import cv2
        smooth = None
        last_tiny = last_state = None
        last_draw = 0.0
        visible_until = 0.0
        hk = self.cfg.hotkeys
        hint = f"{hk.get('raid', 'F2')}  marquer / démarquer la base sous la souris   ·   {hk.get('settings', 'F1')}  onglet Raids"
        while True:
            t0 = time.monotonic()
            try:
                book = self.raids
                if not (self.auto and book.show_on_map and book.views) or self._inv_open:
                    if smooth is not None:
                        self.overlay.call(self.overlay.clear_map)
                        smooth = None
                    time.sleep(0.25)
                    continue
                full, _ = self.grab(dict(self.monitor))
                gray, f = to_work(full)
                now = time.monotonic()
                tiny = cv2.resize(gray, (320, 180), interpolation=cv2.INTER_AREA)
                state = (book.delay_min, tuple((r.id, r.name, r.t) for r in book.raids))
                if smooth is not None and last_tiny is not None and not self._map_force and state == last_state \
                        and now - last_draw < 2.0 and int((cv2.absdiff(tiny, last_tiny) > 16).sum()) <= 2:
                    visible_until = now + 0.4  # map hasn't moved: the marks are already right
                    time.sleep(max(0.0, 1 / self.MAP_FPS - (time.monotonic() - t0)))
                    continue
                found = book.locate(gray)
                last_tiny, last_state = (tiny if found else None), state  # "still" only counts from a frame where the map was seen
                if found:
                    vid, M, _ = found
                    # steady marks: ignore sub-pixel jitter, follow real moves at once
                    if smooth is not None and smooth[0] == vid and np.abs(smooth[1] - M).max() < 0.75 \
                            and not self._map_force:
                        M = smooth[1]
                    smooth = (vid, M)
                    visible_until = now + 0.4
                    self._map_force = False
                    marks, panel = self._map_marks(vid, M, f, full)
                    self.overlay.call(self.overlay.draw_map, marks, panel, hint)
                    last_draw = now
                elif smooth is not None and now > visible_until:
                    self.overlay.call(self.overlay.clear_map)
                    smooth = None
            except Exception:
                log.exception("map loop error")
                time.sleep(1)
            fps = self.MAP_FPS if smooth is not None else self.MAP_IDLE_FPS  # no map: look less often
            time.sleep(max(0.0, 1 / fps - (time.monotonic() - t0)))

    # -- actions -----------------------------------------------------------------------
    def toggle_auto(self):
        self.auto = not self.auto
        self.toast("Scan auto ACTIVÉ" if self.auto else "Scan auto EN PAUSE", "#e8e6e3", 1500)
        if not self.auto:
            self.clear()
        self.refresh_settings()
        self.update_tray()

    def settings_changed(self):
        """Called by the settings window after any change: save, apply, redraw."""
        self.cfg.save()
        self.scanner.threshold = self.cfg.threshold
        self.scanner.skip = set() if self.cfg.show_all_prices else set(self.scanner.strict)
        self._last_full = 0.0  # next look scans everything with the new settings
        self.redraw()

    # -- corrections (F6) ------------------------------------------------------------
    def correct(self):
        """F6 over an item: tell the helper what it really is (or that a box is wrong)."""
        if not self.ready:
            self.toast("Ouvre d'abord un inventaire (configuration automatique).", "#ffb02e", 3000)
            return
        try:
            img, off = self.grab()
            cx, cy = self.cursor_pos()
            mx, my = cx, cy  # both relative to the monitor
            hit = None
            for d in self._last_dets:
                it = self.data.items.get(d.slug)
                w, h = it.cells if it else (1, 1)
                bw, bh = max(d.w, w * self.cfg.cell_px), max(d.h, h * self.cfg.cell_px)
                if abs(mx - (d.x + d.w / 2)) <= bw / 2 and abs(my - (d.y + d.h / 2)) <= bh / 2:
                    hit = d
                    break
            if not (0 <= mx - off[0] < img.shape[1] and 0 <= my - off[1] < img.shape[0]):
                self.toast("Place la souris sur un objet de l'inventaire, puis F6.", "#ffb02e", 3000)
                return
        except Exception:
            log.exception("correction failed")
            return
        ctx = {"img": img, "off": off, "hit": hit, "x": mx - off[0], "y": my - off[1]}
        from .learn_ui import ask_item, label
        it = self.data.items.get(hit.slug) if hit else None
        current = label(it, it.is_key) if it else None
        def done(slug, no):  # saved away from the window's thread, never during a scan
            threading.Thread(target=self._locked, args=(self.apply_correction, ctx, slug, no), daemon=True).start()
        self.overlay.call(lambda: ask_item(self.overlay.root, self, current, done))

    def _locked(self, fn, *args):
        with self.busy:
            fn(*args)

    def apply_correction(self, ctx, slug: str | None, reject: bool):
        """slug: what the item really is (None = nothing to add). reject: the box shown was wrong."""
        from .learn import item_crop, snap_to_grid
        img, hit = ctx["img"], ctx["hit"]
        try:
            if hit is not None and (reject or (slug and slug != hit.slug)):
                x, y = hit.x - ctx["off"][0], hit.y - ctx["off"][1]
                patch = img[max(0, y):y + hit.h, max(0, x):x + hit.w]
                if patch.size:
                    self.learned.reject(hit.slug, patch)
            if slug and slug in self.data.items:
                cells = self.data.items[slug].cells
                if hit is not None and self.data.items.get(hit.slug) and self.data.items[hit.slug].cells == cells:
                    cx, cy = hit.x - ctx["off"][0] + hit.w / 2, hit.y - ctx["off"][1] + hit.h / 2
                else:
                    cx, cy = snap_to_grid(img, ctx["x"], ctx["y"], self.cfg.cell_px, cells)
                got = item_crop(img, cx, cy, cells, self.cfg.cell_px)
                if got is None:
                    self.toast("Objet trop près du bord : rapproche-le du centre et réessaie.", "#ffb02e", 3000)
                    return
                self.learned.teach(slug, got[0], got[1], cells, self.scanner.scale)
                self.scanner.set_learned(self.learned.templates(set(self.data.items)))
                self.toast(f"Retenu : {self.data.items[slug].name}", "#4ade80", 2500)
            elif hit is not None:
                self.toast(f"Retenu : ce n'est pas {self.data.items[hit.slug].name}", "#4ade80", 2500)
        except Exception:
            log.exception("saving a correction failed")
            self.toast("Correction non enregistrée. Détails dans helper.log.", "#f87171", 4000)
            return
        self._last_full = 0.0
        self.changes.reset()
        self.refresh_settings()

    def forget_corrections(self):
        threading.Thread(target=self._locked, args=(self._forget_corrections,), daemon=True).start()

    def _forget_corrections(self):
        self.learned.clear()
        self.scanner.set_learned([])
        self._last_full = 0.0
        self.toast("Corrections oubliées", "#e8e6e3", 2000)
        self.refresh_settings()

    # -- prices kept up to date -------------------------------------------------------
    def _refresh_loop(self):
        """Prices change with game updates: fetched again every few hours while running."""
        from .data import CACHE_MAX_AGE, load_data
        wait = CACHE_MAX_AGE if self.data.source.startswith("MetaForge") else 900
        while True:
            time.sleep(wait)
            wait = 900  # after a failed update, try again in 15 min rather than 6 h
            try:
                items, cols, src, warnings = load_data(log=log.info, force=True)
                data = GameData(items, cols, src, warnings)
                if src.startswith("MetaForge"):
                    wait = CACHE_MAX_AGE
                    self.data = data  # one assignment: scans in progress keep the old data
                    log.info("data refreshed: %d items", len(data.items))
                    self.redraw()
                else:
                    self.data.warnings = warnings
                self.refresh_settings()
            except Exception:
                log.exception("data refresh failed")

    def debug_shot(self):
        import cv2
        img, _ = self.grab(dict(self.monitor))
        p = app_dir() / f"screenshot-{time.strftime('%Y%m%d-%H%M%S')}.png"
        cv2.imwrite(str(p), img)
        for old in sorted(app_dir().glob("screenshot-*.png"))[:-20]:  # keep the last 20 (5 MB each)
            old.unlink(missing_ok=True)
        self.toast(f"Capture enregistrée : {p}", "#e8e6e3", 4000)

    def open_settings(self):
        self.overlay.call(self._open_settings)

    def _open_settings(self):
        if self.settings is not None:
            self.settings.show()

    def refresh_settings(self):
        if self.settings is not None:
            self.overlay.call(self.settings.refresh)

    def quit(self):
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.overlay.call(self.overlay.quit)

    # -- icons / tray ------------------------------------------------------------------
    def icon_photo(self, master, size: int = 32):
        """App icon as a Tk image (kept alive by this App)."""
        from PIL import ImageTk
        from .branding import app_icon
        key = (str(master), size)
        if key not in self._icons:
            self._icons[key] = ImageTk.PhotoImage(app_icon(size), master=master)
        return self._icons[key]

    def start_tray(self):
        try:
            import pystray
        except ImportError:
            log.info("pystray not installed: no tray icon")
            return
        from .branding import app_icon
        menu = pystray.Menu(
            pystray.MenuItem("Réglages", lambda: self.open_settings(), default=True),
            pystray.MenuItem("Bases raidées", lambda: self.overlay.call(lambda: self.settings and self.settings.show_raids())),
            pystray.MenuItem("Scan automatique", lambda: self.toggle_auto(), checked=lambda _: self.auto),
            pystray.MenuItem("Recalibrer", lambda: self.request_calibrate()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quitter", lambda: self.quit()),
        )
        self.tray = pystray.Icon("RobRunHelper", app_icon(64), "ROB RUN helper", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def update_tray(self):
        if self.tray is not None:
            try:
                self.tray.update_menu()
            except Exception:
                pass

    # -- run ---------------------------------------------------------------------------
    def run(self):
        from .hotkeys import HotkeyThread
        hk = self.cfg.hotkeys
        actions = {
            hk["scan"]: lambda: threading.Thread(target=self.scan, daemon=True).start(),
            hk["auto"]: self.toggle_auto,
            hk["clear"]: lambda: (setattr(self, "auto", False), self.clear(), self.refresh_settings()),
            hk["calibrate"]: self.request_calibrate,
            hk["debug"]: lambda: threading.Thread(target=self.debug_shot, daemon=True).start(),
            hk["settings"]: self.open_settings,
            hk.get("raid", "F2"): lambda: threading.Thread(target=self.mark_raid, daemon=True).start(),
            hk.get("teach", "F6"): lambda: threading.Thread(target=self.correct, daemon=True).start(),
            hk["quit"]: self.quit,
        }
        HotkeyThread(actions).start()
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._map_loop, daemon=True).start()
        threading.Thread(target=self._refresh_loop, daemon=True).start()
        self.start_tray()
        if self.ready:
            msg = (f"ROB RUN helper actif · {hk['settings']} réglages · {hk['auto']} pause · {hk['quit']} quitter")
        else:
            msg = f"ROB RUN helper lancé · ouvre un inventaire en jeu, la configuration est automatique · {hk['settings']} réglages"
        warn = self.warnings()
        if warn:
            msg += "   ·   ⚠ " + " · ".join(warn)
        self.toast(msg, "#ffb02e" if warn else "#4ade80", 8000)

        def on_root(root):
            from .settings import SettingsWindow
            self.settings = SettingsWindow(root, self)
            if not self.cfg.calib_size and not self.cfg.scale:  # very first launch: show the menu once
                root.after(600, self.settings.show)
        self.overlay.run(on_root)


def set_dpi_aware():
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def build_scanners(data: GameData, cfg: Config, log=log.info) -> tuple[Scanner, Scanner]:
    """(scanner used while playing, smaller scanner used for setup).

    The main scanner always knows every item so that "prices on every item" can be
    switched on and off live; when it's off, those items are skipped (Scanner.skip).
    """
    watched = data.watched_items(all_items=True)
    paths = ensure_icons(watched, log=log)
    templates = [load_template(i.slug, paths[i.slug], i.cells) for i in watched if i.slug in paths]
    templates = [t for t in templates if t is not None]
    important = {i.slug for i in data.watched_items()}
    strict = {t.slug for t in templates if t.slug not in important}
    log(f"[scan] watching {len(templates)} items")
    missing = [i for i in data.watched_items() if i.slug not in paths]
    if missing:  # MetaForge down on first launch, or icons renamed: those items can't be recognised
        data.warnings.append(f"{len(missing)} icônes de collection/clé indisponibles")
    main = Scanner(templates, scale=cfg.scale, threshold=cfg.threshold, color_threshold=cfg.color_threshold,
                   strict=strict, strict_threshold=cfg.other_threshold)
    calib = Scanner([t for t in templates if t.slug in important], threshold=cfg.threshold,
                    color_threshold=cfg.color_threshold)
    return main, calib
