"""Recognition on synthetic inventories: every resolution / UI scale, noise, look-alikes.

Runs everywhere (CI included) since it needs no game asset. The real-screenshot test
(test_real_screens.py) complements it on a PC that has the private fixtures.
"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from robrun_helper.detect import Scanner
from robrun_helper.stacks import estimate_cell_px, read_count
from synth import icon_scale, inventory, jpeg, make_icon, place, recolor, templates, world, write_icons

SPECS = {f"item{i}": (i, (1, 1)) for i in range(16)}
SPECS.update({"long": (101, (1, 2)), "wide": (102, (2, 1)), "big": (103, (2, 2))})
PLACED = {"item0": (0, 0), "item3": (2, 1), "item7": (5, 3), "item12": (7, 5), "long": (3, 2), "wide": (4, 0),
          "big": (0, 3), "item9": (6, 1)}


@pytest.fixture(scope="module")
def tmpl(tmp_path_factory):
    paths = write_icons(tmp_path_factory.mktemp("icons"), SPECS)
    return templates(paths, {k: v[1] for k, v in SPECS.items()})


def filled(cell, **kw):
    img, o = inventory(cell, **kw)
    for slug, (c, r) in PLACED.items():
        seed, cells = SPECS[slug]
        place(img, o, cell, make_icon(seed, cells), c, r, cells)
    return img, o


# 1080p small UI .. 4K large UI
CELLS = [40, 48, 60, 67, 75, 90, 101, 120, 135, 160]


@pytest.mark.parametrize("cell", CELLS)
def test_grid_size_found_at_every_ui_size(cell):
    img, _ = filled(cell)
    est = estimate_cell_px(img)
    assert est is not None and abs(est - cell) / cell < 0.015


@pytest.mark.parametrize("cell", CELLS)
def test_auto_setup_and_scan_at_every_ui_size(tmpl, cell):
    img, _ = filled(cell)
    sc = Scanner(tmpl)
    scale, _ = sc.auto_calibrate(img, estimate_cell_px(img))
    assert abs(scale / icon_scale(cell) - 1) < 0.035
    sc.scale = scale
    dets = sc.scan(img)
    assert sorted(d.slug for d in dets) == sorted(PLACED)


@pytest.mark.parametrize("cell", [60, 101])
@pytest.mark.parametrize("damage", ["jpeg", "noise", "darker", "brighter", "blur"])
def test_survives_image_damage(tmpl, cell, damage):
    img, _ = filled(cell)
    rng = np.random.default_rng(1)
    if damage == "jpeg":
        img = jpeg(img, 60)
    elif damage == "noise":
        img = cv2.add(img, rng.integers(0, 12, img.shape, dtype=np.uint8))
    elif damage == "darker":
        img = cv2.convertScaleAbs(img, alpha=0.85)
    elif damage == "brighter":
        img = cv2.convertScaleAbs(img, alpha=1.1, beta=8)
    else:
        img = cv2.GaussianBlur(img, (3, 3), 0.8)
    sc = Scanner(tmpl, scale=icon_scale(cell))
    found = {d.slug for d in sc.scan(img)}
    assert found == set(PLACED)


@pytest.mark.parametrize("error", [0.98, 1.02])  # auto setup is within 1-2 %
def test_scale_slightly_off_still_matches(tmpl, error):
    img, _ = filled(101)
    sc = Scanner(tmpl, scale=icon_scale(101) * error)
    assert {d.slug for d in sc.scan(img)} == set(PLACED)


def test_nothing_on_empty_inventory(tmpl):
    img, _ = inventory(101)
    assert Scanner(tmpl, scale=icon_scale(101)).scan(img) == []


def test_nothing_on_game_world(tmpl):
    w = world()
    assert estimate_cell_px(w) is None
    assert Scanner(tmpl, scale=icon_scale(101)).scan(w) == []


def test_positions_are_right_and_offset_applied(tmpl):
    img, o = inventory(101)
    cx, cy = place(img, o, 101, make_icon(5), 4, 2)
    d, = Scanner(tmpl, scale=icon_scale(101)).scan(img, offset=(1000, 500))
    assert d.slug == "item5"
    assert abs(d.x + d.w / 2 - (cx + 1000)) <= 3 and abs(d.y + d.h / 2 - (cy + 500)) <= 3


def test_look_alikes_told_apart(tmp_path):
    """Same drawing in other colours (like the safe keys): each copy keeps its own name."""
    base = make_icon(42)
    folder = tmp_path / "keys"
    folder.mkdir()
    paths = {}
    for i, shift in enumerate((0, 30, 60, 90)):
        p = folder / f"key{i}.png"
        recolor(base, shift).save(p)
        paths[f"key{i}"] = p
    ts = templates(paths, {k: (1, 1) for k in paths})
    img, o = inventory(101)
    for i, shift in enumerate((0, 30, 60, 90)):
        place(img, o, 101, recolor(base, shift), i * 2, 1)
    dets = Scanner(ts, scale=icon_scale(101)).scan(img)
    by_x = [d.slug for d in sorted(dets, key=lambda d: d.x)]
    assert by_x == ["key0", "key1", "key2", "key3"]


def test_many_items_full_inventory(tmpl):
    img, o = inventory(90, cols=10, rows=4)
    want = []
    for i in range(10):
        place(img, o, 90, make_icon(i), i, i % 4)
        want.append(f"item{i}")
    assert sorted(d.slug for d in Scanner(tmpl, scale=icon_scale(90)).scan(img)) == sorted(want)


@pytest.mark.parametrize("cell", [75, 101, 135])
@pytest.mark.parametrize("count", [2, 7, 15, 99, 360])
def test_stack_numbers(cell, count):
    img, o = inventory(cell)
    place(img, o, cell, make_icon(3), 2, 2, count=count)
    corner = (round(o[0] + 3 * cell), round(o[1] + 3 * cell))
    assert read_count(img, corner, cell) == count


def test_no_stack_number_on_single_item():
    img, o = inventory(101)
    place(img, o, 101, make_icon(3), 2, 2)
    assert read_count(img, (o[0] + 3 * 101, o[1] + 3 * 101), 101) is None
