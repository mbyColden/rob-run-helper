from robrun_helper.app import describe, key_note, panel_for, boxes_for, Config
from robrun_helper.data import GameData
from robrun_helper.detect import Detection
from robrun_helper.hotkeys import parse

import json
from pathlib import Path

_MINI = json.loads(Path(__file__).with_name("mini_data.json").read_text("utf-8"))


def mini() -> GameData:
    """A small slice of real game data, so tests don't need the network."""
    return GameData(_MINI["items"], _MINI["collections"], "test")


def test_index():
    d = mini()
    statue = d.items["deity-statue"]
    assert len(statue.sets) == 2 and statue.best_set.crate_value == 150_000
    assert d.items["alcohol"].sets and dict((s.id, q) for s, q in d.items["alcohol"].sets)["kc5cd76fd"] == 10
    assert all(k.text for k in d.keys())
    assert describe(d.items["skydragon-lighter"])[0] == "500K"
    label, sub = describe(d.items["old-pocket-bottle"])
    assert "il en faut 4" in sub


def test_panel():
    d = mini()
    dets = [Detection("nightfall-collectible-knife", 0, 0, 10, 10, 1), Detection("skydragon-lighter", 0, 0, 10, 10, 1)]
    views = panel_for(dets, d)
    assert len(views) == 1 and views[0].done == 2 and len(views[0].rows) == 3


def test_hotkey_parse():
    assert parse("F8") == (0x4000, 0x77)
    assert parse("ctrl+F12") == (0x4002, 0x7B)


def test_stack_counts_in_panel():
    d = mini()
    dets = [Detection("alcohol", 0, 0, 10, 10, 1, count=7), Detection("alcohol", 0, 0, 10, 10, 1, count=3),
            Detection("black-pirate-bottle", 0, 0, 10, 10, 1)]
    v = next(v for v in panel_for(dets, d) if any(r.name == "Alcohol" for r in v.rows))
    alc = next(r for r in v.rows if r.name == "Alcohol")
    assert (alc.have, alc.need) == (10, 10)


def test_key_note_and_boxes():
    assert key_note("Opens the safe in the Pharmacy in Downtown.") == "Coffre · Pharmacy · Downtown"
    d = mini()
    cfg = Config()
    cfg.cell_px = 100
    boxes = boxes_for([Detection("ds-max-headphones", 10, 10, 60, 60, 1, count=2),
                       Detection("safe-key-10", 200, 10, 40, 40, 1)], d, cfg)
    head, key = boxes
    assert head.kind == "set" and head.badge == "150K" and head.price == 2 * d.items["ds-max-headphones"].sell
    assert (head.w, head.h) == (200, 100) and key.kind == "key" and key.note.startswith("Coffre")


def test_tier_toggles():
    from robrun_helper.render import tier_key
    assert [tier_key(v) for v in (500_000, 150_000, 50_000)] == ["or", "violet", "vert"]
    d = mini()
    cfg = Config()
    cfg.cell_px = 100
    dets = [Detection("ds-max-headphones", 10, 10, 60, 60, 1), Detection("skydragon-lighter", 300, 10, 60, 60, 1)]
    assert sorted(b.badge for b in boxes_for(dets, d, cfg) if b.kind == "set") == ["150K", "500K"]
    cfg.tiers = {"or": False, "violet": True, "vert": True}
    kinds = {b.badge or b.kind for b in boxes_for(dets, d, cfg)}
    assert "500K" not in kinds and "150K" in kinds          # gold off: the lighter only keeps its price tag
    assert all(v.crate_value < 500_000 for v in panel_for(dets, d, tiers=cfg.tiers))
    cfg.tiers = {"or": False, "violet": False, "vert": False}
    assert not [b for b in boxes_for(dets, d, cfg) if b.kind == "set"]
    assert panel_for(dets, d, tiers=cfg.tiers) == []


def test_old_config_gets_new_options(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    (tmp_path / "RobRunHelper").mkdir()
    Config.path().write_text(json.dumps({"version": 2, "scale": 1.3, "hotkeys": {"scan": "ctrl+F8"},
                                         "tiers": {"vert": False}}), "utf-8")
    c = Config.load()
    assert c.scale == 1.3 and c.hotkeys["scan"] == "ctrl+F8" and c.hotkeys["settings"] == "F1"
    assert c.tiers == {"or": True, "violet": True, "vert": False} and c.show_panel


def test_app_icon():
    from robrun_helper.branding import app_icon
    im = app_icon(64)
    assert im.size == (64, 64) and im.getpixel((32, 32))[3] == 255 and im.getpixel((0, 0))[3] == 0


def test_change_tracker():
    import numpy as np
    from robrun_helper.changes import ChangeTracker, merge
    img = np.full((400, 600, 3), 40, np.uint8)
    t = ChangeTracker()
    assert t.update(img, 50) is None           # first look: scan everything
    assert t.update(img.copy(), 50) == []      # nothing moved: nothing to do
    img2 = img.copy()
    img2[100:150, 200:250] = 220                # one item appears
    (x, y, w, h), = t.update(img2, 50)
    assert x <= 200 and y <= 100 and x + w >= 250 and y + h >= 150 and w * h < 0.2 * 400 * 600
    assert t.update(np.full_like(img, 200), 50) is None   # everything changed: full scan
    assert merge([(0, 0, 10, 10), (5, 5, 10, 10), (50, 50, 5, 5)]) == [(0, 0, 15, 15), (50, 50, 5, 5)]
