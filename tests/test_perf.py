"""Speed and long-session checks. Limits are loose (CI machines vary); the ratios are what matter.

    python -m pytest tests/test_perf.py -q -s     prints the timings
"""
import gc
import time
import tracemalloc

import numpy as np
import pytest

from robrun_helper.changes import ChangeTracker
from robrun_helper.detect import Scanner, grid_lines
from robrun_helper.render import Box, SetRow, SetView, render
from synth import icon_scale, inventory, make_icon, place, templates, write_icons

N_ITEMS = 480  # about as many as the game has


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    specs = {f"i{i}": (i, (1, 1)) for i in range(N_ITEMS - 100)}
    specs.update({f"l{i}": (1000 + i, (1, 2)) for i in range(60)})
    specs.update({f"b{i}": (2000 + i, (2, 2)) for i in range(40)})
    ts = templates(write_icons(tmp_path_factory.mktemp("big"), specs), {k: v[1] for k, v in specs.items()})
    img, o = inventory(101, cols=13, rows=9)  # 2560x1440 storage area
    rng = np.random.default_rng(1)
    placed = set()
    for k, (c, r) in zip(rng.choice([k for k in specs if k.startswith("i")], 25, replace=False),
                         [(c, r) for r in range(0, 9, 2) for c in range(0, 13, 3)]):
        place(img, o, 101, make_icon(specs[k][0]), c, r)
        placed.add(str(k))
    sc = Scanner(ts, scale=icon_scale(101))
    sc.scan(img)  # icons prepared once, like at startup
    sc.scan(img, cell_px=101)
    return sc, img, placed


def timed(fn, n=3):
    fn()
    t = time.perf_counter()
    for _ in range(n):
        out = fn()
    return (time.perf_counter() - t) / n * 1000, out


def test_grid_scan_much_faster_and_same_result(big):
    sc, img, placed = big
    slow, a = timed(lambda: sc.scan(img), 2)
    fast, b = timed(lambda: sc.scan(img, cell_px=101), 3)
    print(f"\nfull search {slow:.0f} ms, grid scan {fast:.0f} ms ({slow / fast:.1f}x), {len(placed)} items")
    assert {d.slug for d in a} == {d.slug for d in b} == placed
    assert fast * 3 < slow
    assert fast < 1500


def test_grid_lines_fast(big):
    _, img, _ = big
    ms, lines = timed(lambda: grid_lines(img, 101))
    print(f"\ngrid lines {ms:.0f} ms")
    assert lines and ms < 300


def test_unchanged_inventory_almost_free(big):
    _, img, _ = big
    ct = ChangeTracker()
    ct.update(img, 101)
    ms, regions = timed(lambda: ct.update(img, 101), 20)
    print(f"\nunchanged look {ms:.1f} ms")
    assert regions == [] and ms < 50


def test_render_fast_and_cached():
    boxes = [Box(100 + i * 110, 200 + (i % 5) * 110, 101, 101, "set" if i % 3 == 0 else "price",
                 (255, 180, 0) if i % 3 == 0 else None, "150K" if i % 3 == 0 else "", 1234 * i, 1 + i % 4)
             for i in range(40)]
    sets = [SetView(150000, 20000, [SetRow("Deity Statue", 1, 1, 100), SetRow("Vial", 0, 2, 50)])] * 4
    ms, img = timed(lambda: render((2560, 1440), boxes, sets, (24, 330), None, 1.15), 5)
    print(f"\nrender 40 items + panel at 1440p {ms:.0f} ms")
    assert ms < 400
    t = time.perf_counter()
    img.convert("RGBa").tobytes("raw", "BGRa")  # what the overlay sends to Windows
    print(f"to screen format {(time.perf_counter() - t) * 1000:.0f} ms")


def test_long_session_memory_stays_flat(big):
    """Hundreds of looks at a changing inventory: memory must not keep growing."""
    sc, img, _ = big
    ct = ChangeTracker()
    frames = [img.copy() for _ in range(3)]
    for i, f in enumerate(frames):
        f[50 + 40 * i:90 + 40 * i, 50:90] = 255  # something moves
    for f in frames:  # warm up caches
        ct.update(f, 101)
        sc.scan(f[:400, :600], cell_px=101)
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.take_snapshot()
    for i in range(150):
        f = frames[i % 3]
        ct.update(f, 101)
        sc.scan(f[:400, :600], cell_px=101)
    gc.collect()
    grown = sum(s.size_diff for s in tracemalloc.take_snapshot().compare_to(base, "filename"))
    tracemalloc.stop()
    print(f"\nmemory after 150 looks: {grown / 1024:+.0f} KB")
    assert grown < 5 * 1024 * 1024
