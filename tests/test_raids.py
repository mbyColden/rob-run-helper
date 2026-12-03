"""Raided-base marks must follow the map when it is moved or zoomed."""
import time

import cv2
import numpy as np

from robrun_helper.raids import RaidBook, age_color, age_text, to_work


def fake_map(w=2560, h=1440, seed=3):
    """A textured stand-in for a game map (blobs, lines, labels)."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), (90, 150, 200), np.uint8)
    for _ in range(400):
        c = tuple(int(v) for v in rng.integers(40, 230, 3))
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(8, 90)), c, -1)
    for _ in range(60):
        p = rng.integers(0, [w, h], size=(2, 2))
        cv2.line(img, tuple(map(int, p[0])), tuple(map(int, p[1])), (60, 60, 60), 4)
    for i in range(40):
        cv2.putText(img, f"#{i}", (int(rng.integers(0, w - 80)), int(rng.integers(30, h))),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3)
    return img


def view(img, z, cx, cy):
    h, w = img.shape[:2]
    M = np.float32([[z, 0, w / 2 - z * cx], [0, z, h / 2 - z * cy]])
    return cv2.warpAffine(img, M, (w, h)), M


def test_marks_follow_pan_and_zoom(tmp_path):
    world = fake_map()
    book = RaidBook(tmp_path)
    g, f = to_work(world)
    assert book.toggle_at(g, 1200 * f, 700 * f)[0] == "added"
    for z in (1.0, 1.4, 2.0, 2.8, 3.6, 1.2):
        img, M = view(world, z, 1250, 720)
        g, f = to_work(img)
        found = book.locate(g)
        assert found, f"map lost at zoom {z}"
        _, T, _ = found
        r = book.raids[0]
        x, y = T @ (r.x, r.y, 1) / f
        tx, ty = M @ (1200, 700, 1)
        assert np.hypot(x - tx, y - ty) < 6, (z, x, y, tx, ty)


def test_unmark_save_and_reload(tmp_path):
    world = fake_map()
    book = RaidBook(tmp_path)
    g, f = to_work(world)
    book.toggle_at(g, 500 * f, 400 * f)
    book.toggle_at(g, 1500 * f, 900 * f)
    book.edit(book.raids[0].id, note="2 tourelles")
    again = RaidBook(tmp_path)
    assert len(again.raids) == 2 and again.raids[0].note == "2 tourelles"
    assert again.toggle_at(g, 503 * f, 401 * f)[0] == "removed" and len(again.raids) == 1
    other = cv2.resize(fake_map(seed=9), None, fx=1, fy=1)
    assert again.locate(to_work(other)[0]) is None   # another picture is not mistaken for the map


def test_colours_and_texts():
    assert age_text(5, 60) == "il y a 5 min" and age_text(75, 120, short=True) == "1 h 15"
    assert age_text(60, 60) == "raidable ?" and age_color(60, 60) == (120, 230, 140)
    assert age_color(0, 60)[0] > age_color(0, 60)[1]   # red right after the raid
    assert time.time() > 0
