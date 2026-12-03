"""F6 corrections: "pas ça" drops a wrong box for good, "c'est ..." teaches a missed item."""
import json

import cv2
import numpy as np
import pytest

from robrun_helper.detect import Scanner
from robrun_helper.learn import Corrections, grid_phase, item_crop, snap_to_grid
from synth import icon_scale, inventory, make_icon, place, recolor, templates, write_icons

SPECS = {f"item{i}": (i, (1, 1)) for i in range(8)}
SPECS["long"] = (101, (1, 2))


@pytest.fixture
def tmpl(tmp_path):
    return templates(write_icons(tmp_path / "icons", SPECS), {k: v[1] for k, v in SPECS.items()})


def test_reject_removes_wrong_box_and_is_remembered(tmp_path, tmpl):
    img, o = inventory(101)
    place(img, o, 101, make_icon(2), 1, 1)
    place(img, o, 101, make_icon(2), 5, 3)
    sc = Scanner(tmpl, scale=icon_scale(101))
    dets = sc.scan(img)
    assert [d.slug for d in dets] == ["item2", "item2"]
    c = Corrections(tmp_path / "learned")
    d = dets[0]
    c.reject("item2", img[d.y:d.y + d.h, d.x:d.x + d.w])
    again = Corrections(tmp_path / "learned")  # restart
    assert again.filter(sc.scan(img), img) == []
    other, o2 = inventory(101)
    place(other, o2, 101, make_icon(3), 1, 1)
    assert [d.slug for d in again.filter(sc.scan(other), other)] == ["item3"]


@pytest.mark.parametrize("cells", [(1, 1), (1, 2)])
def test_teach_missed_item_then_found_everywhere(tmp_path, tmpl, cells):
    """The game shows the item unlike its MetaForge icon: missed, then taught once with F6."""
    slug = "item5" if cells == (1, 1) else "long"
    looks = recolor(make_icon(SPECS[slug][0], cells), 90).rotate(180)
    cell = 101
    img, o = inventory(cell)
    cx, cy = place(img, o, cell, looks, 2, 1, cells)
    sc = Scanner(tmpl, scale=icon_scale(cell))
    assert slug not in {d.slug for d in sc.scan(img)}
    c = Corrections(tmp_path / "learned")
    # the mouse is near the middle of the item, not on its exact centre
    sx, sy = snap_to_grid(img, cx + 0.3 * cell, cy - 0.2 * cell, cell, cells)
    assert abs(sx - cx) < 3 and abs(sy - cy) < 3
    crop, mask = item_crop(img, sx, sy, cells, cell)
    c.teach(slug, crop, mask, cells, sc.scale)
    sc.set_learned(Corrections(tmp_path / "learned").templates())
    # elsewhere in the bag, with a stack number, and at another resolution
    for cell2 in (101, 75):
        img2, o2 = inventory(cell2, seed=4)
        place(img2, o2, cell2, looks, 6, 2, cells, count=3)
        place(img2, o2, cell2, make_icon(1), 0, 0)
        sc.scale = icon_scale(cell2)
        found = sorted(d.slug for d in sc.scan(img2))
        assert found == sorted([slug, "item1"]), cell2


def test_clear(tmp_path):
    c = Corrections(tmp_path)
    c.reject("a", np.zeros((20, 20, 3), np.uint8))
    c.teach("b", np.zeros((30, 30, 3), np.uint8), np.full((30, 30), 255, np.uint8), (1, 1), 0.66)
    assert len(c) == 2
    c.clear()
    assert len(Corrections(tmp_path)) == 0 and [p.name for p in tmp_path.iterdir()] == ["corrections.json"]


def test_damaged_or_tampered_file(tmp_path):
    (tmp_path / "corrections.json").write_text(json.dumps({
        "rejects": [{"slug": "a", "file": "../../x.png"}, {"slug": 3, "file": "no-1.png"}, "junk"],
        "teaches": [{"slug": "b", "file": "C:\\\\x.png", "cells": [1, 1]}, {"slug": "b", "file": "is-1.png", "cells": "x"}]}))
    assert len(Corrections(tmp_path)) == 0
    (tmp_path / "corrections.json").write_text("{bad")
    assert len(Corrections(tmp_path)) == 0 and list(tmp_path.glob("corrections.bad-*.json"))


def test_grid_phase():
    img, o = inventory(88, margin=37)
    px, py = grid_phase(img, 88)
    assert abs((px - 37) % 88) < 2 or abs((px - 37) % 88) > 86


def test_item_crop_off_screen():
    img, _ = inventory(101)
    assert item_crop(img, 5, 5, (1, 1), 101) is None


def test_reject_doesnt_hide_look_alike_in_other_colour(tmp_path):
    """'Pas ça' on a key shown as the wrong key must not hide the real one."""
    base = make_icon(42)
    paths = {}
    for i, shift in enumerate((0, 60)):
        p = tmp_path / f"key{i}.png"
        recolor(base, shift).save(p)
        paths[f"key{i}"] = p
    ts = templates(paths, {k: (1, 1) for k in paths})
    sc = Scanner(ts, scale=icon_scale(101))
    img, o = inventory(101)
    place(img, o, 101, recolor(base, 0), 1, 1)
    d, = sc.scan(img)
    c = Corrections(tmp_path / "learned")
    c.reject("key1", img[d.y:d.y + d.h, d.x:d.x + d.w])  # as if it had been called key1 there
    img2, o2 = inventory(101, seed=3)
    place(img2, o2, 101, recolor(base, 60), 4, 2)
    assert [x.slug for x in c.filter(sc.scan(img2), img2)] == ["key1"]
