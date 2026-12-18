"""Names and icons for League's champions, items, summoner spells and runes, from Riot's Data Dragon (public, no key).

The full files are large, so a slim copy of what the summaries use is cached for a few days. Icon links point at
Data Dragon and CommunityDragon, so the dashboard can show them wherever the server runs.
"""
import json
import os
import time

from ... import net
from ...config import CACHE_DIR

CDN = "https://ddragon.leagueoflegends.com/cdn"
CRESTS = "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/global/default/images/ranked-mini-crests"
_PATH = os.path.join(CACHE_DIR, "lol_content.json")
_TTL = 3 * 86400
_VERSION = 1
_cache = None


def load():
    """{"version", "champions": {key: {id, name, icon}}, "items": {id: {name, icon, gold, kind}},
    "spells": {key: {name, icon}}, "runes": {id: {name, icon, style}}, "styles": {id: {name, icon}},
    "maps": {map id: image}}. Keys and ids are strings (it's JSON)."""
    global _cache
    if _cache and time.time() - _cache["_loaded"] < _TTL:
        return _cache
    stale = None
    try:
        with open(_PATH, encoding="utf-8") as f:
            stale = json.load(f)
        if stale.get("v") == _VERSION and time.time() - os.path.getmtime(_PATH) < _TTL:
            _cache = dict(stale, _loaded=time.time())
            return _cache
    except (OSError, ValueError):
        pass
    try:
        fresh = _fetch()
    except Exception:
        if stale and stale.get("v") == _VERSION:  # stale names beat none
            return dict(stale, _loaded=time.time())
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(_PATH + ".tmp", "w", encoding="utf-8") as f:
        json.dump(fresh, f)
    os.replace(_PATH + ".tmp", _PATH)
    _cache = dict(fresh, _loaded=time.time())
    return _cache


def _item_kind(item):
    tags = set(item.get("tags") or [])
    gold = (item.get("gold") or {}).get("total") or 0
    if "Trinket" in tags:
        return "trinket"
    if "Consumable" in tags or item.get("consumed"):
        return "consumable"
    if "Boots" in tags:
        return "boots" if (item.get("depth") or 1) >= 2 else "component"
    if item.get("into"):
        return "component"
    if not item.get("from") and gold <= 500:
        return "starter"  # Doran's items, jungle pets, support starters
    return "completed" if gold >= 1500 or (item.get("depth") or 1) >= 3 else "component"


def _fetch():
    version = net.get_json("https://ddragon.leagueoflegends.com/api/versions.json", timeout=30)[0]
    data = lambda name: net.get_json(f"{CDN}/{version}/data/en_US/{name}.json", timeout=60)["data"]
    champions = {c["key"]: {"id": c["id"], "name": c["name"], "icon": f"{CDN}/{version}/img/champion/{c['image']['full']}"}
                 for c in data("champion").values()}
    items = {iid: {"name": i.get("name"), "icon": f"{CDN}/{version}/img/item/{iid}.png",
                   "gold": (i.get("gold") or {}).get("total") or 0, "kind": _item_kind(i)}
             for iid, i in data("item").items()}
    spells = {s["key"]: {"name": s["name"], "icon": f"{CDN}/{version}/img/spell/{s['image']['full']}"}
              for s in data("summoner").values()}
    runes, styles = {}, {}
    for style in net.get_json(f"{CDN}/{version}/data/en_US/runesReforged.json", timeout=60):
        styles[str(style["id"])] = {"name": style["name"], "icon": f"{CDN}/img/{style['icon']}"}
        for slot in style.get("slots") or []:
            for r in slot.get("runes") or []:
                runes[str(r["id"])] = {"name": r["name"], "icon": f"{CDN}/img/{r['icon']}", "style": style["id"]}
    return {"v": _VERSION, "version": version, "champions": champions, "items": items, "spells": spells,
            "runes": runes, "styles": styles,
            "maps": {m: f"{CDN}/{version}/img/map/map{m}.png" for m in ("11", "12", "30")}}


def champion(static, key):
    """A champion by its numeric key -> {id, name, icon}."""
    return (static.get("champions") or {}).get(str(key)) or {"id": None, "name": f"Champion {key}", "icon": None}


def item(static, iid):
    return (static.get("items") or {}).get(str(iid)) or {"name": f"Item {iid}", "icon": None, "gold": 0, "kind": "component"}


def spell(static, key):
    return (static.get("spells") or {}).get(str(key)) or {"name": f"Spell {key}", "icon": None}


def rune(static, rid):
    return (static.get("runes") or {}).get(str(rid)) or (static.get("styles") or {}).get(str(rid))


def crest(tier):
    """The small ranked crest for a tier (IRON ... CHALLENGER), or the unranked one."""
    t = (tier or "").lower()
    return f"{CRESTS}/{t if t and t != 'none' else 'unranked'}.svg"
