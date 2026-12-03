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
