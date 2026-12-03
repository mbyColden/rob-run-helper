"""Entry point.

    python -m robrun_helper            start the overlay
    python -m robrun_helper sets       print every collection set and what to keep
    python -m robrun_helper keys       print every key and what it opens
    python -m robrun_helper test IMG   run recognition on a saved screenshot and write IMG-marked.png
"""
from __future__ import annotations

import argparse
import sys

from .data import GameData, fmt_money


def cmd_sets(data: GameData):
    print(f"Data: {data.source}\n")
    for s in sorted(data.sets, key=lambda s: s.gain, reverse=True):
        print(f"{fmt_money(s.crate_value):>6} crate  (+{fmt_money(s.gain)} vs selling)  {s.label}")
    keep = sorted(data.keep_items(), key=lambda i: -i.best_set.crate_value)
    print(f"\n{len(keep)} items to keep for collections.")


def cmd_keys(data: GameData):
    for k in sorted(data.keys(), key=lambda k: k.name):
        print(f"{k.name:<28} {fmt_money(k.sell):>6}  {k.text or ''}")


def cmd_test(data: GameData, image: str, offline: bool):
    import cv2
    from .app import Config, attach_counts, boxes_for, build_scanners, panel_for
    cfg = Config.load()
    scanner, calib = build_scanners(data, cfg)
    img = cv2.imread(image)
    if img is None:
        sys.exit(f"Could not read {image}")
    if not scanner.scale:
        from .stacks import estimate_cell_px
        cell = estimate_cell_px(img)
        if cell:
            scanner.scale, _ = calib.auto_calibrate(img, cell)
            cfg.cell_px = cell
        else:
            scanner.scale, _ = calib.calibrate(img)
    dets = scanner.scan(img)
    if cfg.read_stacks and cfg.cell_px:
        attach_counts(dets, img, (0, 0), data, cfg.cell_px)
    from PIL import Image
    from .render import render
    base = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).convert("RGBA")
    ui = cfg.ui_scale or 1.15 * img.shape[0] / 1440
    base.alpha_composite(render(base.size, boxes_for(dets, data, cfg), panel_for(dets, data, tiers=cfg.tiers),
                                (cfg.panel_x, cfg.panel_y), None, ui))
    dest = image.rsplit(".", 1)[0] + "-marked.png"
    base.convert("RGB").save(dest)
    for d in dets:
        print(f"{d.score:.2f}  {data.items[d.slug].name}  at {d.x},{d.y} {d.w}x{d.h}")
    for v in panel_for(dets, data):
        print(f"crate ${v.crate_value}: " + ", ".join(f"{r.name} {r.have}/{r.need}" for r in v.rows))
    print(f"Wrote {dest} (scale {scanner.scale:.3f})")


def setup_logging(to_file: bool):
    import logging
    from .data import app_dir
    handlers = [logging.StreamHandler()] if sys.stderr else []
    if to_file:
        from logging.handlers import RotatingFileHandler
        handlers.append(RotatingFileHandler(app_dir() / "helper.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def message_box(text: str, title: str = "ROB RUN helper", error: bool = True):
    """A native Windows message box (the app has no console window)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)
    else:
        print(f"{title}: {text}", file=sys.stderr)


def single_instance() -> bool:
    """False if the helper is already running (a second copy would draw everything twice)."""
    if sys.platform != "win32":
        return True
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    global _MUTEX  # keep the handle for the whole run
    _MUTEX = k32.CreateMutexW(None, False, "Local\\RobRunHelper")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def run_app(offline: bool):
    import logging
    log = logging.getLogger("robrun")
    from . import __version__
    from .app import App, Config, build_scanners, set_dpi_aware
    set_dpi_aware()  # must happen before any window or screenshot
    if not single_instance():
        message_box("ROB RUN helper est déjà lancé.\n\nCherche son icône près de l'horloge (flèche ^), "
                    "ou appuie sur F1 en jeu pour ouvrir les réglages.", error=False)
        return
    log.info("ROB RUN helper %s starting", __version__)
    from .tkfix import install
    install()
    try:
        def load(step):
            step("Chargement des prix (MetaForge)…")
            data = GameData.load(offline=offline, log=log.info)
            log.info("data: %s: %d items, %d collection sets", data.source, len(data.items), len(data.sets))
            step("Préparation des icônes… (plus long au premier lancement)")
            cfg = Config.load()
            return data, cfg, build_scanners(data, cfg)
        from .splash import with_splash
        data, cfg, (scanner, calib) = with_splash(load)
        App(cfg, data, scanner, calib).run()
    except Exception as e:
        log.exception("fatal error")
        from .data import app_dir
        hint = str(e) if isinstance(e, RuntimeError) else f"{e.__class__.__name__}: {e}"
        message_box("ROB RUN helper s'est arrêté à cause d'une erreur.\n\n"
                    f"{hint}\n\nLe détail est dans :\n{app_dir() / 'helper.log'}")
        sys.exit(1)


def main(argv=None):
    p = argparse.ArgumentParser(prog="robrun_helper")
    p.add_argument("command", nargs="?", default="run", choices=["run", "sets", "keys", "test"])
    p.add_argument("image", nargs="?")
    p.add_argument("--offline", action="store_true", help="don't fetch fresh data")
    a = p.parse_args(argv)
    setup_logging(to_file=a.command == "run")

    if a.command == "run":
        return run_app(a.offline)
    data = GameData.load(offline=a.offline)
    if a.command == "sets":
        return cmd_sets(data)
    if a.command == "keys":
        return cmd_keys(data)
    if not a.image:
        sys.exit("usage: python -m robrun_helper test screenshot.png")
    return cmd_test(data, a.image, a.offline)


if __name__ == "__main__":
    main()
