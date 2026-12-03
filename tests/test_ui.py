"""F6 window: search and pick (needs a display; skipped where Tk can't open a window)."""
import pytest

tk = pytest.importorskip("tkinter")

from robrun_helper.data import GameData  # noqa: E402
from robrun_helper.learn_ui import ask_item, search  # noqa: E402


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def data():
    names = ["Safe Key 10", "Safe Key 1", "Deity Statue", "Old Pocket Bottle", "Café Mug"]
    return GameData([{"slug": n.lower().replace(" ", "-"), "name": n, "sell": 1} for n in names], [])


def test_search():
    d = data()
    assert [s for s, _ in search(d.items, "safe key")][:2] == ["safe-key-1", "safe-key-10"]
    assert [s for s, _ in search(d.items, "cafe")] == ["café-mug"]
    assert [s for s, _ in search(d.items, "statue deity")] == ["deity-statue"]
    assert search(d.items, "zzz") == []


def test_pick_with_keyboard(root):
    app = type("A", (), {"data": data()})()
    got = []
    win = ask_item(root, app, "Safe Key 1", lambda slug, rej: got.append((slug, rej)))
    entry = [w for w in win.winfo_children() if isinstance(w, tk.Entry)][0]
    entry.insert(0, "bottle")
    root.update()
    entry.event_generate("<Return>")
    root.update()
    assert got == [("old-pocket-bottle", True)]


def test_escape_does_nothing(root):
    app = type("A", (), {"data": data()})()
    got = []
    win = ask_item(root, app, None, lambda slug, rej: got.append((slug, rej)))
    root.update()
    win.event_generate("<Escape>")
    root.update()
    assert got == [(None, False)]
