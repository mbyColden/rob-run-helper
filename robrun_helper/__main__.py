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
        scanner.scale, _ = calib.calibrate(img)
    dets = scanner.scan(img)
    if cfg.read_stacks and cfg.cell_px:
        attach_counts(dets, img, (0, 0), data, cfg.cell_px)
    from PIL import Image
    from .render import render
    base = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).convert("RGBA")
    ui = cfg.ui_scale or 1.15 * img.shape[0] / 1440
    base.alpha_composite(render(base.size, boxes_for(dets, data, cfg), panel_for(dets, data),
                                (cfg.panel_x, cfg.panel_y), None, ui))
    dest = image.rsplit(".", 1)[0] + "-marked.png"
    base.convert("RGB").save(dest)
    for d in dets:
        print(f"{d.score:.2f}  {data.items[d.slug].name}  at {d.x},{d.y} {d.w}x{d.h}")
    for v in panel_for(dets, data):
        print(f"crate ${v.crate_value}: " + ", ".join(f"{r.name} {r.have}/{r.need}" for r in v.rows))
    print(f"Wrote {dest} (scale {scanner.scale:.3f})")


def main(argv=None):
    p = argparse.ArgumentParser(prog="robrun_helper")
    p.add_argument("command", nargs="?", default="run", choices=["run", "sets", "keys", "test"])
    p.add_argument("image", nargs="?")
    p.add_argument("--offline", action="store_true", help="don't fetch fresh data")
    a = p.parse_args(argv)

    if a.command == "run":
        from .app import set_dpi_aware
        set_dpi_aware()  # must happen before any window or screenshot
    data = GameData.load(offline=a.offline)
    if a.command == "sets":
        return cmd_sets(data)
    if a.command == "keys":
        return cmd_keys(data)
    if a.command == "test":
        if not a.image:
            sys.exit("usage: python -m robrun_helper test screenshot.png")
        return cmd_test(data, a.image, a.offline)

    from .app import App, Config, build_scanners
    cfg = Config.load()
    print(f"[data] {data.source}: {len(data.items)} items, {len(data.sets)} collection sets")
    scanner, calib = build_scanners(data, cfg)
    App(cfg, data, scanner, calib).run()


if __name__ == "__main__":
    main()
