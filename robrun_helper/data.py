"""Game data: items, prices, collections and keys from MetaForge.

Live data is fetched from MetaForge's public JSON endpoints and cached locally.
If the network is unavailable, the last cache is used (then a local dev snapshot, if present).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

API_ITEMS = "https://metaforge.app/api/rob-run/items"
API_COLLECTIONS = "https://metaforge.app/api/rob-run/odds/collections"
ICON_URL = "https://static.metaforge.app/rob-run/items/{icon}.webp"
USER_AGENT = "rob-run-helper/1.0"
CACHE_MAX_AGE = 6 * 3600  # refetch at most every 6 hours
STALE_AFTER = 3 * 24 * 3600  # older offline data gets a visible warning
SCHEMA = 2                # cache format version
ALLOWED_HOSTS = {"metaforge.app", "static.metaforge.app"}
MAX_JSON_BYTES = 20 * 1024 * 1024
MIN_ITEMS = 50            # fewer items than this means the site answered something unexpected
_ICON_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

SNAPSHOT_DIR = Path(__file__).with_name("snapshot")


def app_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    d = Path(base) / "RobRunHelper"
    d.mkdir(parents=True, exist_ok=True)
    return d


class DataError(ValueError):
    """The data source answered something we can't trust (format changed, empty...)."""


def check_url(url: str) -> str:
    """Only HTTPS requests to MetaForge are ever made."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.port:
        raise DataError(f"refused URL: {url!r}")
    return url


def http_get(url: str, max_bytes: int, accept: str = "*/*", timeout: float = 15) -> bytes:
    req = urllib.request.Request(check_url(url), headers={"User-Agent": USER_AGENT, "Accept": accept})
    # https + MetaForge host checked above, so no file:// or other scheme can get here
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
        final = r.geturl() if hasattr(r, "geturl") else url
        check_url(final)  # a redirect may not leave MetaForge either
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise DataError(f"answer too large from {url}")
    return data


def _http_json(url: str, timeout: float = 15):
    return json.loads(http_get(url, MAX_JSON_BYTES, "application/json", timeout).decode("utf-8"))


def safe_icon(icon) -> str | None:
    """Icon names end up in a file name and a URL: only plain names are accepted."""
    if isinstance(icon, str) and _ICON_RE.match(icon) and ".." not in icon:
        return icon
    return None


def _num(v) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 0
    return max(0, min(n, 10**12))


def validate(items: list[dict], cols: list[dict]) -> list[str]:
    """Raises DataError when the data is unusable; returns warnings for smaller oddities."""
    if not isinstance(items, list) or len(items) < MIN_ITEMS:
        raise DataError(f"only {len(items) if isinstance(items, list) else 0} items")
    slugs = {i.get("slug") for i in items if isinstance(i, dict)}
    bad = sum(1 for i in items if not (isinstance(i.get("slug"), str) and isinstance(i.get("name"), str)))
    if bad > len(items) * 0.1:
        raise DataError(f"{bad} items without slug/name")
    warnings = []
    priced = sum(1 for i in items if _num(i.get("sell")) > 0)
    if priced < len(items) * 0.3:
        raise DataError(f"only {priced} items have a price")
    if not isinstance(cols, list) or not cols:
        raise DataError("no collection sets")
    missing = {s for c in cols for s, _ in c["need"] if s not in slugs}
    if missing:
        warnings.append(f"{len(missing)} objets de collection inconnus")
    return warnings


def _normalise_items(raw) -> list[dict]:
    items = raw["items"] if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise DataError("items: not a list")
    keep = ("slug", "name", "category", "type", "rarity", "icon", "size", "stack", "sell", "text")
    out = []
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("slug"), str) or not it["slug"]:
            continue
        row = {k: it.get(k) for k in keep}
        if not isinstance(row["name"], str):
            row["name"] = row["slug"]
        for k in ("category", "type", "rarity", "size", "text"):
            if row[k] is not None and not isinstance(row[k], str):
                row[k] = str(row[k])
        row["icon"] = safe_icon(row["icon"])
        row["sell"] = _num(row["sell"])
        row["stack"] = _num(row["stack"]) or None
        out.append(row)
    return out


def _normalise_collections(raw) -> list[dict]:
    if not isinstance(raw, list):
        raise DataError("collections: not a list")
    out = []
    for s in raw:
        try:
            need = []
            for n in s["need"]:
                if isinstance(n, list):  # snapshot / cache format
                    slug, q = n
                else:
                    slug, q = n["item"]["slug"], n["n"]
                if isinstance(slug, str) and _num(q) > 0:
                    need.append([slug, _num(q)])
            if need:
                out.append({"id": str(s["id"]), "reward": s.get("reward"), "rewardSell": _num(s.get("rewardSell")),
                            "itemsSell": _num(s.get("itemsSell")), "need": need})
        except (KeyError, TypeError, ValueError):
            continue  # one odd set doesn't throw the others away
    return out


def _read_cache(path: Path):
    try:
        c = json.loads(path.read_text("utf-8"))
        items, cols = _normalise_items(c["items"]), _normalise_collections(c["collections"])
        validate(items, cols)
        return {"fetched": float(c.get("fetched", 0)), "items": items, "collections": cols}
    except Exception:
        return None


def price_changes(old: list[dict], new: list[dict]) -> int:
    before = {i["slug"]: i.get("sell") for i in old}
    return sum(1 for i in new if i["slug"] in before and before[i["slug"]] != i.get("sell"))


def fetch_live() -> tuple[list[dict], list[dict], list[str]]:
    """Fresh data from MetaForge, checked before it is trusted (raises on anything odd)."""
    items = _normalise_items(_http_json(API_ITEMS))
    cols = _normalise_collections(_http_json(API_COLLECTIONS))
    return items, cols, validate(items, cols)


def load_raw(offline: bool = False, log=print, force: bool = False) -> tuple[list[dict], list[dict], str]:
    """Return (items, collections, source) where source says where data came from."""
    items, cols, src, _ = load_data(offline, log, force)
    return items, cols, src


def load_data(offline: bool = False, log=print, force: bool = False):
    """(items, collections, source, warnings). Live data first, then the last good cache,
    then the bundled snapshot. Bad answers are never written over a good cache."""
    cache = app_dir() / "data-cache.json"
    cached = _read_cache(cache) if cache.exists() else None
    if cache.exists() and cached is None:
        log("[data] cache unreadable, ignored")
    warnings: list[str] = []
    fresh = cached and time.time() - cached["fetched"] < CACHE_MAX_AGE
    if not offline and (force or not fresh):
        try:
            items, cols, warnings = fetch_live()
            if cached:
                n = price_changes(cached["items"], items)
                if n:
                    log(f"[data] {n} prices changed since the last update")
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps({"schema": SCHEMA, "fetched": time.time(), "items": items,
                                       "collections": cols}), "utf-8")
            tmp.replace(cache)
            return items, cols, "MetaForge (live)", warnings
        except Exception as e:  # network down, site changed...
            log(f"[data] live fetch failed ({e}); using cached data")
            warnings.append("Prix non mis à jour (MetaForge injoignable ou format changé)")

    if cached:
        age = time.time() - cached["fetched"]
        if age > STALE_AFTER:
            warnings.append(f"Prix vieux de {age / 86400:.0f} jours")
        return cached["items"], cached["collections"], f"cache ({age / 3600:.0f}h old)", warnings

    if not (SNAPSHOT_DIR / "items.json").exists():
        raise RuntimeError("Impossible de récupérer les données depuis metaforge.app. "
                           "Vérifie ta connexion internet et relance (il la faut au premier lancement).")
    items = _normalise_items(json.loads((SNAPSHOT_DIR / "items.json").read_text("utf-8")))
    cols = _normalise_collections(json.loads((SNAPSHOT_DIR / "collections.json").read_text("utf-8")))
    warnings.append("Prix hors ligne (copie locale)")
    return items, cols, "local snapshot", warnings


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
    def __init__(self, items: list[dict], collections: list[dict], source: str = "", warnings=None):
        self.source = source
        self.warnings: list[str] = list(warnings or [])
        self.loaded_at = time.time()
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
        items, cols, src, warnings = load_data(offline=offline, log=log)
        return cls(items, cols, src, warnings)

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
