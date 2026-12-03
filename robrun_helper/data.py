"""Game data: items, prices, collections and keys from MetaForge.

Live data is fetched from MetaForge's public JSON endpoints and cached locally.
If the network is unavailable, the last cache is used (then a local dev snapshot, if present).
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

API_ITEMS = "https://metaforge.app/api/rob-run/items"
API_COLLECTIONS = "https://metaforge.app/api/rob-run/odds/collections"
ICON_URL = "https://static.metaforge.app/rob-run/items/{icon}.webp"
USER_AGENT = "rob-run-helper/1.0"
CACHE_MAX_AGE = 6 * 3600  # refetch at most every 6 hours

SNAPSHOT_DIR = Path(__file__).with_name("snapshot")


def app_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    d = Path(base) / "RobRunHelper"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _http_json(url: str, timeout: float = 15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _normalise_items(raw) -> list[dict]:
    items = raw["items"] if isinstance(raw, dict) else raw
    keep = ("slug", "name", "category", "type", "rarity", "icon", "size", "stack", "sell", "text")
    return [{k: it.get(k) for k in keep} for it in items]


def _normalise_collections(raw) -> list[dict]:
    out = []
    for s in raw:
        need = []
        for n in s["need"]:
            if isinstance(n, list):  # snapshot format
                need.append(n)
            else:
                need.append([n["item"]["slug"], n["n"]])
        out.append({
            "id": s["id"], "reward": s.get("reward"), "rewardSell": s.get("rewardSell") or 0,
            "itemsSell": s.get("itemsSell") or 0, "need": need,
        })
    return out


def load_raw(offline: bool = False, log=print) -> tuple[list[dict], list[dict], str]:
    """Return (items, collections, source) where source says where data came from."""
    cache = app_dir() / "data-cache.json"
    cached = None
    if cache.exists():
        try:
            cached = json.loads(cache.read_text("utf-8"))
        except Exception:
            cached = None

    fresh = cached and time.time() - cached.get("fetched", 0) < CACHE_MAX_AGE
    if not offline and not fresh:
        try:
            items = _normalise_items(_http_json(API_ITEMS))
            cols = _normalise_collections(_http_json(API_COLLECTIONS))
            cache.write_text(json.dumps({"fetched": time.time(), "items": items, "collections": cols}), "utf-8")
            return items, cols, "MetaForge (live)"
        except Exception as e:  # network down, site changed...
            log(f"[data] live fetch failed ({e}); using cached data")

    if cached:
        age_h = (time.time() - cached.get("fetched", 0)) / 3600
        return cached["items"], cached["collections"], f"cache ({age_h:.0f}h old)"

    if not (SNAPSHOT_DIR / "items.json").exists():
        raise RuntimeError("Impossible de récupérer les données depuis metaforge.app. "
                           "Vérifie ta connexion internet et relance (il la faut au premier lancement).")
    items = _normalise_items(json.loads((SNAPSHOT_DIR / "items.json").read_text("utf-8")))
    cols = _normalise_collections(json.loads((SNAPSHOT_DIR / "collections.json").read_text("utf-8")))
    return items, cols, "local snapshot"


@dataclass
class SetInfo:
    id: str
    label: str          # "Deity Statue + Vial With Liquid + Glucometer"
    reward: str
    crate_value: int
    items_value: int
    need: list[tuple[str, int]]

    @property
    def gain(self) -> int:
        return self.crate_value - self.items_value


@dataclass
class ItemInfo:
    slug: str
    name: str
    category: str
    type: str
    icon: str | None
    size: str | None
    sell: int
    text: str | None
    stack: int | None = None
    sets: list[tuple[SetInfo, int]] = field(default_factory=list)  # (set, qty needed)

    @property
    def is_key(self) -> bool:
        return self.category == "keys-tools" and self.type == "Key"

    @property
    def best_set(self) -> SetInfo | None:
        return max((s for s, _ in self.sets), key=lambda s: s.gain, default=None)

    @property
    def cells(self) -> tuple[int, int]:
        """(width, height) in inventory cells, from '1 × 2'."""
        try:
            w, h = (int(x) for x in (self.size or "1 × 1").replace("x", "×").split("×"))
            return w, h
        except ValueError:
            return 1, 1


class GameData:
    def __init__(self, items: list[dict], collections: list[dict], source: str = ""):
        self.source = source
        self.items: dict[str, ItemInfo] = {}
        for it in items:
            self.items[it["slug"]] = ItemInfo(
                slug=it["slug"], name=it["name"], category=it.get("category") or "",
                type=it.get("type") or "", icon=it.get("icon"), size=it.get("size"),
                sell=int(it.get("sell") or 0), text=it.get("text"), stack=it.get("stack"),
            )
        self.sets: list[SetInfo] = []
        for c in collections:
            names = [self.items[s].name if s in self.items else s for s, _ in c["need"]]
            label = " + ".join(f"{q}x {nm}" if q > 1 else nm for nm, (_, q) in zip(names, c["need"]))
            s = SetInfo(c["id"], label, c.get("reward") or "Collection Crate",
                        int(c["rewardSell"]), int(c["itemsSell"]), [(a, int(b)) for a, b in c["need"]])
            self.sets.append(s)
            for slug, qty in s.need:
                if slug in self.items:
                    self.items[slug].sets.append((s, qty))

    @classmethod
    def load(cls, offline: bool = False, log=print) -> "GameData":
        items, cols, src = load_raw(offline=offline, log=log)
        return cls(items, cols, src)

    def keep_items(self) -> list[ItemInfo]:
        return [i for i in self.items.values() if i.sets]

    def keys(self) -> list[ItemInfo]:
        return [i for i in self.items.values() if i.is_key]

    def watched_items(self, all_items: bool = False) -> list[ItemInfo]:
        """Items the scanner looks for."""
        if all_items:
            return [i for i in self.items.values() if i.icon]
        seen, out = set(), []
        for i in self.keep_items() + self.keys():
            if i.icon and i.slug not in seen:
                seen.add(i.slug)
                out.append(i)
        return out


def fmt_money(v: int) -> str:
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M"
    if v >= 10_000:
        return f"${v / 1000:.0f}k"
    if v >= 1000:
        return f"${v / 1000:.1f}k"
    return f"${v}"
