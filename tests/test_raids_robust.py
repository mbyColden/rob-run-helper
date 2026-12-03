"""raids.json damaged or tampered with: marks that can be saved are, nothing is read outside the folder."""
import json

import cv2

from robrun_helper.raids import RaidBook, to_work
from test_raids import fake_map


def book_with_one(tmp_path):
    book = RaidBook(tmp_path)
    g, f = to_work(fake_map())
    book.toggle_at(g, 1200 * f, 700 * f)
    return book


def test_reload(tmp_path):
    book_with_one(tmp_path)
    again = RaidBook(tmp_path)
    assert len(again.raids) == 1 and again.views


def test_corrupt_file_kept_aside(tmp_path):
    (tmp_path / "raids.json").write_text("{broken", "utf-8")
    book = RaidBook(tmp_path)
    assert book.raids == [] and list(tmp_path.glob("raids.bad-*.json"))


def test_damaged_entries_skipped(tmp_path):
    book_with_one(tmp_path)
    raw = json.loads((tmp_path / "raids.json").read_text("utf-8"))
    good = raw["raids"][0]
    raw["raids"] += [{"id": "x"}, "junk", dict(good, x="NaN"), dict(good, t=None), dict(good, zoom=-1),
                     dict(good, id="ok2", name="Deux")]
    raw["delay_min"] = "soon"
    (tmp_path / "raids.json").write_text(json.dumps(raw), "utf-8")
    book = RaidBook(tmp_path)
    assert [r.name for r in book.raids][-1] == "Deux" and len(book.raids) == 2 and book.delay_min == 60


def test_paths_outside_folder_ignored(tmp_path):
    secret = tmp_path.parent / "secret.png"
    cv2.imwrite(str(secret), fake_map()[:50, :50])
    folder = tmp_path / "raids"
    folder.mkdir()
    raw = {"views": [{"id": "v", "keys": [{"file": "../secret.png", "to_view": [[1, 0, 0], [0, 1, 0]]},
                                          {"file": str(secret), "to_view": [[1, 0, 0], [0, 1, 0]]}]}],
           "raids": [{"id": "r", "view": "v", "x": 1, "y": 1, "t": 1}]}
    (folder / "raids.json").write_text(json.dumps(raw), "utf-8")
    book = RaidBook(folder)
    assert book.views == {} and book.raids == []
