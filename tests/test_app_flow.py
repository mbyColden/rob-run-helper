"""App logic without a screen: corrections (F6), UI size change, data refresh, warnings."""
import threading
import time
import types

import numpy as np

import pytest

from robrun_helper import app as app_mod
from robrun_helper.app import App, Config
from robrun_helper.changes import ChangeTracker
from robrun_helper.data import GameData
from robrun_helper.detect import Scanner
from robrun_helper.learn import Corrections
from synth import icon_scale, inventory, make_icon, place, recolor, templates, write_icons

SPECS = {f"item{i}": (i, (1, 1)) for i in range(6)}


class FakeOverlay:
    ui_scale = 1.0
    root = None

    def __init__(self):
        self.toasts = []

    def call(self, fn, *a):
        fn(*a)

    def status(self, text, *a):
        self.toasts.append(text)

    def draw(self, *a):
        pass

    def clear(self):
        pass


@pytest.fixture
def app(tmp_path, isolated_app_dir):
    ts = templates(write_icons(tmp_path / "icons", SPECS), {k: v[1] for k, v in SPECS.items()})
    items = [{"slug": s, "name": f"Thing {s[-1]}", "sell": 100, "size": "1 × 1", "icon": s} for s in SPECS]
    data = GameData(items, [{"id": "c", "reward": "x", "rewardSell": 50000, "itemsSell": 10,
                             "need": [["item1", 1], ["item2", 1]]}], "test")
    a = App.__new__(App)
    a.cfg, a.data = Config(), data
    a.cfg.cell_px, a.cfg.scale = 101.0, icon_scale(101)
    a.scanner = Scanner(ts, scale=a.cfg.scale)
    a.overlay = FakeOverlay()
    a.monitor = {"left": 0, "top": 0, "width": 2560, "height": 1440}
    a.busy = threading.Lock()
    a.changes = ChangeTracker()
    a.learned = Corrections(tmp_path / "learned")
    a.scanner.veto = a.learned.is_rejected
    a.settings = None
    a._last_dets, a._last_full, a._grid_off = [], 0.0, 0
    return a


def test_reject_then_teach_through_app(app):
    img, o = inventory(101)
    place(img, o, 101, make_icon(2), 1, 1)
    looks = recolor(make_icon(4), 90).rotate(180)  # item4 drawn unlike its icon: missed
    cx, cy = place(img, o, 101, looks, 4, 2)
    dets = app._detect(img, (0, 0))
    assert [d.slug for d in dets] == ["item2"]
    d = dets[0]
    # F6 on item2's box: "pas ça"
    app.apply_correction({"img": img, "off": (0, 0), "hit": d, "x": d.x + 5, "y": d.y + 5}, None, True)
    assert app._detect(img, (0, 0)) == []
    # F6 on the missed item: "c'est item4"
    app.apply_correction({"img": img, "off": (0, 0), "hit": None, "x": cx + 10, "y": cy - 10}, "item4", False)
    assert [d.slug for d in app._detect(img, (0, 0))] == ["item4"]
    assert any("Retenu" in t for t in app.overlay.toasts)
    app.forget_corrections()
    assert [d.slug for d in app._detect(img, (0, 0))] == ["item2"]


def test_wrong_label_corrected(app):
    """Box says item2, it's really item3: one F6 fixes both."""
    img, o = inventory(101)
    place(img, o, 101, make_icon(2), 1, 1)
    d, = app._detect(img, (0, 0))
    app.apply_correction({"img": img, "off": (0, 0), "hit": d, "x": d.x, "y": d.y}, "item3", False)
    assert [x.slug for x in app._detect(img, (0, 0))] == ["item3"]


def test_ui_size_change_triggers_setup_again(app, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "_grid_cell", lambda img: 120.0)
    monkeypatch.setattr(app, "_grab_full", lambda: (None, None))
    monkeypatch.setattr(app, "auto_setup", lambda *a, **k: calls.append(1) or True)
    app._check_grid(None)
    app._check_grid(None)
    assert not calls  # could be another panel opened for a moment
    app._check_grid(None)
    assert calls and any("réajusté" in t for t in app.overlay.toasts)


def test_same_grid_no_setup(app, monkeypatch):
    monkeypatch.setattr(app, "_grid_cell", lambda img: 102.0)
    monkeypatch.setattr(app, "auto_setup", lambda *a, **k: pytest.fail("should not set up again"))
    for _ in range(5):
        app._check_grid(None)


def test_warnings_shown_in_status(app):
    app.data.warnings.append("Prix vieux de 9 jours")
    assert "9 jours" in app.state_text()


def test_menu_change_during_scan_is_kept(app):
    """A look that leaves items out for itself must not undo a setting changed meanwhile."""
    img, o = inventory(101)
    place(img, o, 101, make_icon(2), 1, 1)
    app.scanner.skip = {"item5"}
    app._detect(img, (0, 0), skip={"item1", "item2"})
    assert app.scanner.skip == {"item5"}
    assert app._detect(img, (0, 0), skip={"item2"}) == []


class FakeShot:
    def __init__(self, w, h):
        self.size = (w, h)

    def __array__(self, dtype=None, copy=None):
        return np.zeros((self.size[1], self.size[0], 4), np.uint8)


class FakeMSS:
    monitors = [{"left": -1920, "top": 0, "width": 4480, "height": 1440},
                {"left": 0, "top": 0, "width": 2560, "height": 1440},
                {"left": -1920, "top": 200, "width": 1920, "height": 1080}]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def grab(self, mon):
        return FakeShot(mon["width"], mon["height"])


def test_second_monitor_positions_are_relative(app):
    """On a screen that doesn't start at 0,0 the boxes must still land on the items."""
    app.sct_factory = FakeMSS
    app.monitor = FakeMSS.monitors[2]
    img, off = app.grab()
    W, H = 1920, 1080
    assert off == (round(0.22 * W), round(0.08 * H)) and img.shape[:2] == (round(0.80 * H), round(0.78 * W))
    full, off = app.grab(dict(app.monitor))
    assert off == (0, 0)


def test_unplugged_monitor_falls_back(monkeypatch, isolated_app_dir):
    import mss
    monkeypatch.setattr(mss, "MSS", FakeMSS, raising=False)
    monkeypatch.setattr(mss, "mss", FakeMSS, raising=False)
    cfg = Config()
    cfg.monitor = 5
    a = App.__new__(App)
    try:
        App.__init__(a, cfg, GameData([], [], "t"), Scanner([]), Scanner([]))
    except Exception:
        pass  # the overlay needs a real screen; only the monitor choice matters here
    assert cfg.monitor == 1


def test_continuous_scan_full_then_partial(app, monkeypatch):
    """First look scans everything (grid), later looks only what changed: results stay right."""
    img, o = inventory(101, cols=10, rows=6)
    place(img, o, 101, make_icon(1), 1, 1)
    frames = [img.copy()]
    place(img, o, 101, make_icon(3), 6, 3)
    frames.append(img.copy())
    shown = []
    monkeypatch.setattr(app, "grab", lambda rect=None: (frames[0], (0, 0)))
    monkeypatch.setattr(app, "redraw", lambda: shown.append(sorted(d.slug for d in app._last_dets)))
    app._last_exhaustive = time.monotonic()  # the 30 s full search is not due
    app.scan()
    assert shown[-1] == ["item1"] and app._lines
    frames.pop(0)
    app.scan()  # only the changed area
    assert shown[-1] == ["item1", "item3"]
    n = len(shown)
    app.scan()  # nothing changed: nothing redrawn
    assert len(shown) == n
