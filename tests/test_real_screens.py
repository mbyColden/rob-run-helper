"""Recognition regression test on real in-game screenshots (2560x1440, French UI).

Needs tests/fixtures/ (screenshots + icons at half size). Those are game assets
and private screenshots, so they are not distributed; the test skips without them.
Screens are halved to match the half-size icons.
"""
from pathlib import Path

import cv2
import pytest

from robrun_helper.data import GameData
from robrun_helper.detect import Scanner, load_template

FIX = Path(__file__).with_name("fixtures")
pytestmark = pytest.mark.skipif(not (FIX / "icons").exists(), reason="fixtures not present")

EXPECTED = {
    "storage-full.png": {"digital-soul-comic-book", "professional-gun-grease",
                         "professional-gun-cleaning-kit", "ds-max-headphones"},
    "storage-key.png": {"safe-key-10"},
    "bag.png": {"digital-soul-comic-book"},
    "empty.png": set(),
}


@pytest.fixture(scope="module")
def scanner():
    data = GameData.load(offline=True)
    ts = [load_template(i.slug, FIX / "icons" / f"{i.slug}.webp", i.cells) for i in data.watched_items()]
    return Scanner([t for t in ts if t])


def screen(name):
    img = cv2.imread(str(FIX / name))
    return cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def test_calibrate_from_single_key(scanner):
    scale, score = scanner.calibrate(screen("storage-key.png"), log=lambda *_: None)
    assert 0.62 < scale < 0.70 and score > 0.85


@pytest.mark.parametrize("name", list(EXPECTED))
def test_scan(scanner, name):
    scanner.scale = 0.664
    found = {d.slug for d in scanner.scan(screen(name))}
    assert found == EXPECTED[name]


STACKS = [  # (value, display x, display y) of numbers on storage-full.png, display = screen / 1.28
    (5, 703, 896), (3, 782, 896), (5, 862, 896), (2, 862, 659), (3, 941, 738), (2, 1099, 738),
    (3, 862, 817), (2, 1099, 500), (316, 775, 817), (360, 1090, 817), (3, 782, 421), (2, 1099, 342),
]
EMPTY_CORNERS = [(0, 0), (3, 0), (0, 7), (3, 7), (3, 8), (4, 5)]  # cells without a number


def test_stack_numbers():
    from robrun_helper.stacks import estimate_cell_px, read_count
    img = cv2.imread(str(FIX / "storage-full.png"))
    assert abs(estimate_cell_px(img) - 101) <= 1
    ox, oy, c = 813, 256, 101
    for value, x, y in STACKS:
        col, row = int((x * 1.28 - ox) // c), int((y * 1.28 - oy) // c)
        assert read_count(img, (ox + (col + 1) * c, oy + (row + 1) * c), c) == value
    for col, row in EMPTY_CORNERS:
        assert read_count(img, (ox + (col + 1) * c, oy + (row + 1) * c), c) is None


def test_full_res_pipeline_counts():
    from robrun_helper.app import attach_counts
    data = GameData.load(offline=True)
    ts = [load_template(i.slug, FIX / "icons" / f"{i.slug}.webp", i.cells) for i in data.watched_items()]
    sc = Scanner([t for t in ts if t], scale=0.664 * 2)
    img = cv2.imread(str(FIX / "storage-full.png"))
    dets = sc.scan(img)
    attach_counts(dets, img, (0, 0), data, 101)
    assert {d.slug: d.count for d in dets} == {"digital-soul-comic-book": 1, "ds-max-headphones": 2,
                                               "professional-gun-cleaning-kit": 2, "professional-gun-grease": 1}


def test_inventory_gate(tmp_path):
    from robrun_helper.app import Config, InventoryGate
    g = InventoryGate(Config().inventory_anchor, tmp_path / "anchor.png")
    ref = cv2.imread(str(FIX / "storage-key.png"))
    H, W = ref.shape[:2]
    mon = {"left": 0, "top": 0, "width": W, "height": H}
    g.learn(ref, mon)
    r = g.rect(mon, InventoryGate.PAD)
    for n in ["storage-full.png", "bag.png", "empty.png"]:
        im = cv2.imread(str(FIX / n))
        assert g.is_open(im[r["top"]:r["top"] + r["height"], r["left"]:r["left"] + r["width"]])
        assert not g.is_open(im[50:50 + r["height"], 200:200 + r["width"]])


@pytest.mark.parametrize("factor", [1.0, 0.75, 0.5625])  # 1440p, 1080p, 810p
def test_auto_setup_any_resolution(scanner, factor):
    """No calibration step: the grid gives the cell size, which gives the icon scale."""
    from robrun_helper.stacks import estimate_cell_px
    img = cv2.imread(str(FIX / "storage-full.png"))
    if factor < 1:
        img = cv2.resize(img, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    H, W = img.shape[:2]
    crop = img[int(.08 * H):int(.88 * H), int(.22 * W):W]
    cell = estimate_cell_px(crop)
    assert abs(cell - 101 * factor) <= 1.5
    sc = Scanner(scanner.templates)
    sc.scale, _ = sc.auto_calibrate(crop, cell)
    assert {d.slug for d in sc.scan(crop)} == EXPECTED["storage-full.png"]
