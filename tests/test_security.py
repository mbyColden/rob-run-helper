"""Security checks: network limited to MetaForge over HTTPS, safe files, nothing that touches the game."""
import io
import re
from pathlib import Path

import pytest

from robrun_helper import data, icons
from robrun_helper.data import DataError, check_url, http_get, safe_icon

SRC = Path(__file__).parents[1] / "robrun_helper"
ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("url", [
    "http://metaforge.app/api/rob-run/items",            # not HTTPS
    "https://evil.example/api",                          # other host
    "https://metaforge.app.evil.example/x",              # look-alike host
    "https://user@metaforge.app/x",                      # credentials in URL
    "https://metaforge.app:8443/x",                      # other port
    "file:///C:/Windows/win.ini",                        # local file
    "ftp://metaforge.app/x",
])
def test_only_https_metaforge(url):
    with pytest.raises(DataError):
        check_url(url)


def test_allowed_urls():
    assert check_url(data.API_ITEMS) and check_url(data.ICON_URL.format(icon="x"))


class FakeResp(io.BytesIO):
    def __init__(self, body, url):
        super().__init__(body)
        self.url = url

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_size_limit(monkeypatch):
    monkeypatch.setattr(data.urllib.request, "urlopen", lambda req, timeout: FakeResp(b"x" * 101, req.full_url))
    with pytest.raises(DataError):
        http_get(data.API_ITEMS, 100)


def test_redirect_off_site_refused(monkeypatch):
    monkeypatch.setattr(data.urllib.request, "urlopen", lambda req, timeout: FakeResp(b"{}", "https://evil.example/"))
    with pytest.raises(DataError):
        http_get(data.API_ITEMS, 100)


@pytest.mark.parametrize("name", ["../../evil", "..\\x", "/etc/passwd", "C:\\x", "a/b", "", None, 5, "x" * 300,
                                  "a..b"])
def test_bad_icon_names_refused(name):
    assert safe_icon(name) is None


def test_good_icon_name():
    assert safe_icon("safe-key-10_v2") == "safe-key-10_v2"


def test_icons_never_written_outside_folder(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(icons, "http_get", lambda url, *a, **k: calls.append(url) or b"RIFF....WEBP")
    item = data.ItemInfo("x", "X", "", "", "../../outside", None, 0, None)
    good = data.ItemInfo("y", "Y", "", "", "good", None, 0, None)
    got = icons.ensure_icons([item, good], tmp_path / "icons_dir", log=lambda *_: None)
    assert set(got) == {"y"} and len(calls) == 1
    assert not (tmp_path / "outside.webp").exists()


def test_non_image_download_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(icons, "http_get", lambda *a, **k: b"<html>error page</html>")
    (tmp_path / "d").mkdir()
    got = icons.ensure_icons([data.ItemInfo("y", "Y", "", "", "good", None, 0, None)], tmp_path / "d", log=lambda *_: None)
    assert got == {} and not list((tmp_path / "d").iterdir())


def _code():
    return {p: p.read_text("utf-8") for p in SRC.glob("*.py")}


def test_only_metaforge_urls_in_code():
    for p, text in _code().items():
        for url in re.findall(r"https?://[^\s\"')]+", text):
            host = re.match(r"https?://([^/]+)", url).group(1)
            assert url.startswith("https://") and host in data.ALLOWED_HOSTS, f"{p.name}: {url}"


def test_no_dangerous_calls():
    banned = [r"\beval\(", r"\bexec\(", r"pickle", r"shell\s*=\s*True", r"os\.system", r"marshal\.loads",
              r"yaml\.load\("]
    for p, text in _code().items():
        for pat in banned:
            assert not re.search(pat, text), f"{p.name}: {pat}"


def test_never_touches_game_process():
    """Screen pixels only: no process memory, no input injection, no game files."""
    banned = ["OpenProcess", "ReadProcessMemory", "WriteProcessMemory", "VirtualAllocEx", "CreateRemoteThread",
              "SendInput", "keybd_event", "mouse_event", "SetWindowsHookEx", "DLL_PROCESS_ATTACH", "psutil"]
    for p, text in _code().items():
        for word in banned:
            assert word not in text, f"{p.name}: {word}"


def test_no_admin_rights_requested():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
    assert "uac-admin" not in wf and "uac_admin" not in wf
