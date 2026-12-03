"""Downloads item icons once and keeps them in a local cache.

The icons are only used on your own PC as reference pictures for recognising
items on screen. Nothing is redistributed with this tool.
"""
from __future__ import annotations

import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .data import ICON_URL, USER_AGENT, ItemInfo, app_dir


def icon_dir() -> Path:
    d = app_dir() / "icons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fetch(icon: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        return True
    try:
        req = urllib.request.Request(ICON_URL.format(icon=icon), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        dest.write_bytes(data)
        return True
    except Exception:
        return False


def ensure_icons(items: list[ItemInfo], directory: Path | None = None, log=print) -> dict[str, Path]:
    """Return {slug: icon path} for every item whose icon is available."""
    directory = directory or icon_dir()
    jobs = {i.slug: (i.icon, directory / f"{i.icon}.webp") for i in items if i.icon}
    missing = [s for s, (_, p) in jobs.items() if not p.exists()]
    if missing:
        log(f"[icons] downloading {len(missing)} icons...")
    with ThreadPoolExecutor(8) as ex:
        ok = dict(zip(jobs, ex.map(lambda v: _fetch(*v), jobs.values())))
    failed = [s for s, good in ok.items() if not good]
    if failed:
        log(f"[icons] {len(failed)} icons unavailable: {', '.join(failed[:5])}{'...' if len(failed) > 5 else ''}")
    return {s: jobs[s][1] for s, good in ok.items() if good}
