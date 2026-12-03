"""Settings file: damaged or hand-edited values never stop the helper."""
import json

from robrun_helper.app import Config


def write(cfg_dir, raw):
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "config.json").write_text(raw if isinstance(raw, str) else json.dumps(raw), "utf-8")


def test_defaults_created(isolated_app_dir):
    c = Config.load()
    assert (isolated_app_dir / "config.json").exists() and c.threshold == 0.80


def test_round_trip(isolated_app_dir):
    c = Config.load()
    c.threshold, c.tiers["vert"], c.scale = 0.75, False, 0.66
    c.save()
    d = Config.load()
    assert d.threshold == 0.75 and d.tiers["vert"] is False and d.scale == 0.66


def test_corrupt_file_kept_aside(isolated_app_dir):
    write(isolated_app_dir, "{oops")
    c = Config.load()
    assert c.threshold == 0.80
    assert (isolated_app_dir / "config.bad.json").read_text("utf-8") == "{oops"


def test_bad_values_fall_back(isolated_app_dir):
    write(isolated_app_dir, {"version": 4, "threshold": "high", "show_keys": "yes", "monitor": 99,
                             "scan_interval": -1, "region": [1, 2], "scale": float("nan") if False else None,
                             "tiers": {"or": 0, "hack": True}, "hotkeys": {"scan": "F99", "auto": "ctrl+K"},
                             "unknown": 1, "panel_x": 1e12, "calib_size": "1920x1080"})
    c = Config.load()
    assert c.threshold == 0.80 and c.show_keys is True and c.monitor == 16 and c.scan_interval == 0.02
    assert c.region is None and c.tiers == {"or": False, "violet": True, "vert": True}
    assert c.hotkeys["scan"] == "F8" and c.hotkeys["auto"] == "ctrl+K"
    assert c.panel_x == 10000 and c.calib_size is None and not hasattr(c, "unknown")


def test_not_an_object(isolated_app_dir):
    write(isolated_app_dir, "[1, 2]")
    assert Config.load().threshold == 0.80


def test_old_f6_screenshot_moves_to_ctrl_f6(isolated_app_dir):
    write(isolated_app_dir, {"version": 3, "hotkeys": {"debug": "F6", "scan": "F8"}})
    c = Config.load()
    assert c.hotkeys["debug"] == "ctrl+F6" and c.hotkeys["teach"] == "F6"


def test_save_is_atomic(isolated_app_dir):
    Config.load().save()
    assert not list(isolated_app_dir.glob("*.tmp"))
