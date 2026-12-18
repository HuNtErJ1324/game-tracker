"""Names and icons for Deadlock's heroes, items and ranks, and the map, from deadlock-api's asset files.

The full files are several megabytes, so a slim copy of what the summaries use is cached for a week.
"""
import colorsys
import json
import os
import time

from ... import net
from ...config import CACHE_DIR
from .api import API
from .common import MAP_RADIUS

_PATH = os.path.join(CACHE_DIR, "deadlock_content.json")
_TTL = 7 * 86400
_VERSION = 1
_cache = None


def load():
    """{"heroes": {id: {name, icon, mm}}, "items": {id: {name, icon, type, tier, slot, cost}},
    "ranks": {tier: {name, icon}}, "map": {radius, image, objectives: {name: [x, y]}, lanes: [[x, name]]}}.
    Ids are strings (it's JSON)."""
    global _cache
    if _cache:
        return _cache
    stale = None
    try:
        with open(_PATH, encoding="utf-8") as f:
            stale = json.load(f)
        if stale.get("v") == _VERSION and time.time() - os.path.getmtime(_PATH) < _TTL:
            _cache = stale
            return _cache
    except (OSError, ValueError):
        pass
    try:
        fresh = _fetch()
    except Exception:
        if stale and stale.get("v") == _VERSION:  # stale names beat none
            return stale
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(_PATH, "w", encoding="utf-8") as f:
        json.dump(fresh, f)
    _cache = fresh
    return _cache


def _fetch():
    heroes = {str(h["id"]): {"name": h.get("name"), "icon": (h.get("images") or {}).get("icon_image_small"),
                             "mm": (h.get("images") or {}).get("minimap_image")}
              for h in net.get_json(f"{API}/assets/heroes", timeout=60)}
    items = {str(i["id"]): {"name": i.get("name"), "icon": i.get("shop_image") or i.get("image"), "type": i.get("type"),
                            "tier": i.get("item_tier"), "slot": i.get("item_slot_type"), "cost": i.get("cost")}
             for i in net.get_json(f"{API}/assets/items", timeout=120)}
    ranks = {str(r["tier"]): {"name": r.get("name"), "icon": (r.get("images") or {}).get("large")}
             for r in net.get_json(f"{API}/assets/ranks", timeout=60)}
    return {"v": _VERSION, "heroes": heroes, "items": items, "ranks": ranks,
            "map": _map(net.get_json(f"{API}/assets/map", timeout=60))}


def _map(m):
    radius = m.get("radius") or MAP_RADIUS
    lanes = []  # each lane's zip line: where it crosses the middle of the map, and the colour players call it by
    for z in m.get("zipline_paths") or []:
        ox = (z.get("origin") or [0])[0]
        xs = [ox + p[0] for p in z.get("P0_points") or []] or [ox]
        lanes.append([round((sum(xs) / len(xs) + radius) / (2 * radius), 3), _colour_name(z.get("color") or "")])
    return {"radius": radius, "image": (m.get("images") or {}).get("minimap"),
            "objectives": {k: [v.get("left_relative"), v.get("top_relative")]
                           for k, v in (m.get("objective_positions") or {}).items()},
            "lanes": sorted(lanes)}


def _colour_name(hex_colour):
    try:
        r, g, b = (int(hex_colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return "?"
    hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
    for limit, name in ((20, "Red"), (45, "Orange"), (70, "Yellow"), (165, "Green"), (255, "Blue"), (330, "Purple")):
        if hue < limit:
            return name
    return "Red"


def lane_at(static, x_rel):
    """The lane (by its colour) nearest a left-to-right position on the map."""
    lanes = (static.get("map") or {}).get("lanes") or []
    return min(lanes, key=lambda l: abs(l[0] - x_rel))[1] if lanes else None


def badge(static, n):
    """A rank badge number (tier * 10 + subrank) -> ("Ritualist 3", icon) or (None, None) when unranked."""
    if not n:
        return None, None
    r = (static.get("ranks") or {}).get(str(n // 10))
    return (f"{r['name']} {n % 10}", r.get("icon")) if r else (None, None)
