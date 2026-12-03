"""Price data: bad or changed answers from MetaForge never break the helper."""
import json
import time

import pytest

from robrun_helper import data
from robrun_helper.app import Config, boxes_for, panel_for
from robrun_helper.data import DataError, GameData, load_data, validate
from robrun_helper.detect import Detection


def items(n=80, price=100):
    return [{"slug": f"it{i}", "name": f"Item {i}", "sell": price + i, "icon": f"it{i}", "size": "1 × 1"}
            for i in range(n)]


def cols():
    return [{"id": "s1", "reward": "Crate", "rewardSell": 50000, "itemsSell": 1000,
             "need": [{"item": {"slug": "it1"}, "n": 2}, {"item": {"slug": "it2"}, "n": 1}]}]


@pytest.fixture
def live(monkeypatch):
    answers = {}

    def fake(url, timeout=15):
        a = answers[url]
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(data, "_http_json", fake)
    return answers


def test_live_then_cached(live):
    live[data.API_ITEMS], live[data.API_COLLECTIONS] = items(), cols()
    it, cl, src, warn = load_data(log=lambda *_: None)
    assert src.startswith("MetaForge") and len(it) == 80 and warn == []
    live[data.API_ITEMS] = OSError("offline")
    it, cl, src, warn = load_data(log=lambda *_: None)  # still fresh: no fetch
    assert src.startswith("cache")


@pytest.mark.parametrize("bad", [
    {"error": "maintenance"}, [], items(5), [{"slug": 1}] * 100, [dict(i, sell=0) for i in items()], "<html>",
])
def test_bad_answer_keeps_good_cache(live, bad):
    live[data.API_ITEMS], live[data.API_COLLECTIONS] = items(), cols()
    load_data(log=lambda *_: None)
    cache = data.app_dir() / "data-cache.json"
    before = cache.read_text("utf-8")
    live[data.API_ITEMS] = bad
    it, _, src, warn = load_data(log=lambda *_: None, force=True)
    assert src.startswith("cache") and len(it) == 80 and cache.read_text("utf-8") == before
    assert any("non mis à jour" in w for w in warn)


def test_stale_cache_warns(live):
    live[data.API_ITEMS], live[data.API_COLLECTIONS] = items(), cols()
    load_data(log=lambda *_: None)
    cache = data.app_dir() / "data-cache.json"
    c = json.loads(cache.read_text("utf-8"))
    c["fetched"] = time.time() - 10 * 86400
    cache.write_text(json.dumps(c), "utf-8")
    live[data.API_ITEMS] = OSError("offline")
    _, _, _, warn = load_data(log=lambda *_: None)
    assert any("10 jours" in w for w in warn)


def test_corrupt_cache_ignored(live):
    (data.app_dir() / "data-cache.json").write_text("{not json", "utf-8")
    live[data.API_ITEMS], live[data.API_COLLECTIONS] = items(), cols()
    assert load_data(log=lambda *_: None)[2].startswith("MetaForge")


def test_odd_fields_normalised():
    raw = items()
    raw[0].update(sell="12.7", stack="x", name=None, icon="../bad")
    raw.append({"name": "no slug"})
    raw.append("garbage")
    out = data._normalise_items(raw)
    assert len(out) == 80
    assert out[0]["sell"] == 12 and out[0]["stack"] is None and out[0]["name"] == "it0" and out[0]["icon"] is None


def test_odd_collections_skipped():
    c = cols() + [{"id": "s2"}, {"id": "s3", "need": [{"item": {}}]}, "junk"]
    assert [x["id"] for x in data._normalise_collections(c)] == ["s1"]


def test_validate():
    good = data._normalise_collections(cols())
    with pytest.raises(DataError):
        validate(items(10), good)
    with pytest.raises(DataError):
        validate(items(), [])
    assert validate(items(), good) == []
    c = data._normalise_collections(cols() + [{"id": "s9", "need": [["gone", 1]]}])
    assert validate(items(), c)  # unknown collection item: a warning, not an error


def test_price_changes():
    a, b = items(), items()
    b[3]["sell"] = 1
    assert data.price_changes(a, b) == 1


def test_items_removed_by_update_dont_crash_drawing():
    d = GameData(data._normalise_items(items()), data._normalise_collections(cols()))
    dets = [Detection("it1", 0, 0, 10, 10, 1), Detection("removed-item", 0, 0, 10, 10, 1)]
    cfg = Config()
    assert len(boxes_for(dets, d, cfg)) == 1
    assert panel_for(dets, d)
