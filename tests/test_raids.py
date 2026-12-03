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


def _house(img, cx, cy, s, color):
    """Draws a simple house icon (roof + body with a door) like the in-match map."""
    import cv2
    pts = np.int32([[cx - s, cy - s // 5], [cx, cy - s], [cx + s, cy - s // 5]])
    cv2.fillPoly(img, [pts], color)
    cv2.rectangle(img, (cx - 3 * s // 4, cy - s // 5), (cx + 3 * s // 4, cy + s), color, -1)
    cv2.rectangle(img, (cx - s // 4, cy + s // 4), (cx + s // 4, cy + s), (90, 120, 160), -1)


def test_find_houses_snaps_to_white_house_and_knows_own_base():
    from robrun_helper.raids import find_houses
    img = np.full((1440, 2560, 3), (96, 135, 175), np.uint8)
    _house(img, 800, 600, 16, (242, 242, 242))
    _house(img, 880, 640, 16, (50, 251, 196))          # own base, lime green
    import cv2
    cv2.putText(img, "DUNES DU NORD", (700, 560), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240, 240, 240), 2)
    hs = find_houses(img, 812, 590, 46)
    assert hs and not hs[0].own and abs(hs[0].x - 800) < 3 and abs(hs[0].y - 605) < 6
    hs = find_houses(img, 876, 636, 46)
    assert hs[0].own
    assert find_houses(img, 1500, 1000, 46) == []


def test_in_match_marks_only_show_in_their_own_match():
    from robrun_helper.raids import Raid, same_match
    ident = np.float64([[1, 0, 0], [0, 1, 0]])
    layout = [[300, 250], [330, 290], [270, 660], [460, 880], [670, 160]]
    r = Raid("a", "v", 300, 250, 0, houses=layout)
    size, tol = (1280, 1000), 23
    same = [(x + 6, y - 5) for x, y in layout]                    # same match, houses shifted a bit
    other = [(305, 262), (675, 172), (272, 676), (780, 320), (910, 400), (145, 440), (835, 690)]
    assert same_match(r, ident, same, tol, size)
    assert not same_match(r, ident, other, tol, size)              # several spots reused, but not the layout
    assert not same_match(r, ident, same[1:], tol, size)           # its own house isn't there
    assert same_match(Raid("b", "v", 1, 1, 0), ident, other, tol, size)  # world-map marks: always
