"""ROB RUN helper: overlay that marks items worth keeping (UI text in French)."""
from __future__ import annotations

import json
import sys
import threading
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

from .data import GameData, ItemInfo, app_dir, fmt_money  # noqa: F401
from .detect import Detection, Scanner, load_template
from .icons import ensure_icons
from .render import KEY as KEY_RGB, Box, SetRow, SetView, k, tier_rgb
from .stacks import estimate_cell_px, read_count

# crate tiers -> box colour


@dataclass
class Config:
    version: int = 2
    monitor: int = 1                 # 1 = primary monitor (mss numbering)
    region: list[int] | None = None  # [x, y, w, h] in pixels; overrides scan_area
    scan_area: list[float] = field(default_factory=lambda: [0.22, 0.08, 0.78, 0.80])  # fraction of screen
    scale: float | None = None       # set by calibration (F7)
    cell_px: float | None = None     # inventory cell size, set by calibration
    read_stacks: bool = True         # read stack sizes (the small numbers) for stackable items
    threshold: float = 0.80          # collection items + keys: raise if wrong boxes, lower if missed
    other_threshold: float = 0.85    # every other item (price tags only): stricter to avoid wrong prices
    color_threshold: float = 0.55
    show_all_prices: bool = True     # tiny sell price on every recognised item
    show_keys: bool = True
    min_price_to_show: int = 0       # hide price tags below this
    continuous: bool = True          # scan by itself whenever an inventory is open
    scan_interval: float = 0.4       # pause between scans while an inventory is open
    inventory_anchor: list[float] = field(default_factory=lambda: [0.905, 0.825, 0.075, 0.05])
    ui_scale: float | None = None    # size of labels and panel; default follows screen height (1.0 at 1440p)
    panel_x: int = 24                # where the collections panel goes (pixels)
    panel_y: int = 330
    hotkeys: dict = field(default_factory=lambda: {
        "scan": "F8", "auto": "F9", "clear": "F10", "calibrate": "F7", "debug": "F6", "quit": "ctrl+F12"})

    @classmethod
    def path(cls) -> Path:
        return app_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        p = cls.path()
        if p.exists():
            try:
                raw = json.loads(p.read_text("utf-8"))
                if raw.get("version", 1) < 2:  # v1 config: take the new defaults for changed options
                    for k in ("show_all_prices", "min_price_to_show", "auto_interval", "hotkeys"):
                        raw.pop(k, None)
                c = cls()
                for k, v in raw.items():
                    if hasattr(c, k):
                        setattr(c, k, v)
                return c
            except Exception as e:
                print(f"[config] could not read {p}: {e}; using defaults")
        c = cls()
        c.save()
        return c

    def save(self):
        self.path().write_text(json.dumps(asdict(self), indent=2), "utf-8")


def describe(item: ItemInfo) -> tuple[str, str]:
    """(short badge, longer description)."""
    if item.sets:
        best = item.best_set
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


def panel_for(dets: list[Detection], data: GameData, limit: int = 6) -> list[SetView]:
    """Collection sets touched by what's on screen, most complete first."""
    counts: dict[str, int] = {}
    for d in dets:
        counts[d.slug] = counts.get(d.slug, 0) + max(1, d.count)
    touched = {}
    for slug in counts:
        for s, _ in data.items[slug].sets:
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
        it = data.items[d.slug]
        if (it.stack or 0) <= 1:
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
        it = data.items[d.slug]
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
        if it.sets:
            badge, _ = describe(it)
            out.append(Box(x, y, bw, bh, "set", tier_rgb(it.best_set.crate_value), badge, price, d.count))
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
    def __init__(self, cfg: Config, data: GameData, scanner: Scanner, calib_scanner: Scanner):
        import mss
        self.cfg, self.data, self.scanner, self.calib_scanner = cfg, data, scanner, calib_scanner
        self.sct_factory = getattr(mss, "MSS", None) or mss.mss
        with self.sct_factory() as s:
            self.monitor = s.monitors[cfg.monitor]
        from .overlay import Overlay
        ui = cfg.ui_scale or (1.15 * self.monitor["height"] / 1440)
        self.overlay = Overlay(self.monitor, ui, (cfg.panel_x, cfg.panel_y))
        self.auto = cfg.continuous
        self.busy = threading.Lock()
        self.gate = InventoryGate(cfg.inventory_anchor, app_dir() / "inventory-anchor.png")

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
        return np.ascontiguousarray(shot), (mon["left"], mon["top"])

    def scan(self):
        if not self.busy.acquire(blocking=False):
            return
        try:
            if not self.scanner.scale:
                self.overlay.call(self.overlay.status, "Pas calibré : ouvre un inventaire avec un objet de collection ou une clé visible, puis appuie sur "
                                  + self.cfg.hotkeys["calibrate"], "#ffb02e", 5000)
                return
            t0 = time.perf_counter()
            img, off = self.grab()
            dets = self.scanner.scan(img, off)
            if self.cfg.read_stacks:
                attach_counts(dets, img, off, self.data, self.cfg.cell_px)
            boxes = boxes_for(dets, self.data, self.cfg)
            panel = panel_for(dets, self.data)
            ms = (time.perf_counter() - t0) * 1000
            self.overlay.call(self.overlay.draw, boxes, panel)
            if not self.auto:
                self.overlay.call(self.overlay.status, f"{len(boxes)} objets reconnus ({ms:.0f} ms)", "#e8e6e3", 1500)
        except Exception as e:
            self.overlay.call(self.overlay.status, f"Erreur de scan : {e}", "#f87171", 5000)
        finally:
            self.busy.release()

    def calibrate(self):
        with self.busy:
            self.overlay.call(self.overlay.clear)
            self.overlay.call(self.overlay.status, "Calibrage... garde l'inventaire ouvert (jusqu'à 1 minute)", "#ffb02e", 0)
            full, _ = self.grab(dict(self.monitor))
            r = self.scan_rect()
            ox, oy = r["left"] - self.monitor["left"], r["top"] - self.monitor["top"]
            img = full[oy:oy + r["height"], ox:ox + r["width"]]
            scale, score = self.calib_scanner.calibrate(img)
            if score < 0.7:
                self.overlay.call(self.overlay.status,
                                  f"Calibrage incertain (score {score:.2f}). Vérifie qu'un objet de collection ou une clé est visible et réessaie.",
                                  "#f87171", 6000)
                return
            self.cfg.scale = round(scale, 4)
            self.scanner.scale = self.cfg.scale
            cell = estimate_cell_px(img)
            self.cfg.cell_px = round(cell or 1.41 * scale * self.scanner.icon_cell_px, 1)
            self.cfg.save()
            self.gate.learn(full, self.monitor)
            self.overlay.call(self.overlay.status, f"Calibré ! Le scan se lance tout seul dès qu'un inventaire est ouvert.", "#4ade80", 4000)

    def toggle_auto(self):
        self.auto = not self.auto
        self.overlay.call(self.overlay.status, "Scan auto ACTIVÉ" if self.auto else "Scan auto EN PAUSE", "#e8e6e3", 1500)
        if not self.auto:
            self.overlay.call(self.overlay.clear)

    def _loop(self):
        """Scan continuously while an inventory is open; idle (cheap check only) otherwise."""
        was_open = False
        while True:
            if not self.auto or not self.scanner.scale:
                time.sleep(0.3)
                continue
            try:
                anchor, _ = self.grab(self.gate.rect(self.monitor, InventoryGate.PAD))
                is_open = self.gate.is_open(anchor)
            except Exception:
                is_open = False
            if is_open:
                self.scan()
                was_open = True
                time.sleep(self.cfg.scan_interval)
            else:
                if was_open:
                    self.overlay.call(self.overlay.clear)
                    was_open = False
                time.sleep(0.2)

    def debug_shot(self):
        import cv2
        img, _ = self.grab(dict(self.monitor))
        p = app_dir() / f"screenshot-{time.strftime('%Y%m%d-%H%M%S')}.png"
        cv2.imwrite(str(p), img)
        self.overlay.call(self.overlay.status, f"Capture enregistrée : {p}", "#e8e6e3", 4000)

    def run(self):
        from .hotkeys import HotkeyThread
        hk = self.cfg.hotkeys
        actions = {
            hk["scan"]: lambda: threading.Thread(target=self.scan, daemon=True).start(),
            hk["auto"]: self.toggle_auto,
            hk["clear"]: lambda: (setattr(self, "auto", False), self.overlay.call(self.overlay.clear)),
            hk["calibrate"]: lambda: threading.Thread(target=self.calibrate, daemon=True).start(),
            hk["debug"]: lambda: threading.Thread(target=self.debug_shot, daemon=True).start(),
            hk["quit"]: lambda: self.overlay.call(self.overlay.quit),
        }
        HotkeyThread(actions).start()
        threading.Thread(target=self._loop, daemon=True).start()
        if self.scanner.scale:
            msg = (f"ROB RUN helper prêt : scan automatique dès qu'un inventaire est ouvert. "
                   f"{hk['auto']} pause · {hk['calibrate']} recalibrer · {hk['quit']} quitter")
        else:
            msg = f"ROB RUN helper : ouvre un inventaire avec un objet de collection ou une clé visible, puis appuie une fois sur {hk['calibrate']}"
        self.overlay.call(self.overlay.status, msg, "#4ade80", 8000)
        self.overlay.run()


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


def build_scanners(data: GameData, cfg: Config, log=print) -> tuple[Scanner, Scanner]:
    """(scanner used while playing, smaller scanner used for calibration)."""
    watched = data.watched_items(all_items=cfg.show_all_prices)
    paths = ensure_icons(watched, log=log)
    templates = [load_template(i.slug, paths[i.slug], i.cells) for i in watched if i.slug in paths]
    templates = [t for t in templates if t is not None]
    important = {i.slug for i in data.watched_items()}
    strict = {t.slug for t in templates if t.slug not in important}
    log(f"[scan] watching {len(templates)} items")
    main = Scanner(templates, scale=cfg.scale, threshold=cfg.threshold, color_threshold=cfg.color_threshold,
                   strict=strict, strict_threshold=cfg.other_threshold)
    calib = Scanner([t for t in templates if t.slug in important], threshold=cfg.threshold,
                    color_threshold=cfg.color_threshold)
    return main, calib
