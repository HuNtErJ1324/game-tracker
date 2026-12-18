"""What VALORANT is: its queues, and the names and icons of maps, agents, ranks and weapons (from valorant-api.com)."""
import os
import re
from datetime import datetime

import requests

from ... import net
from ...config import CACHE_DIR

PRODUCT = "valorant"         # Riot's id for the game
GAME_ID = f"riot:{PRODUCT}"  # its id in the library


QUEUES = {
    "competitive": "Competitive", "unrated": "Unrated", "swiftplay": "Swiftplay", "spikerush": "Spike Rush",
    "deathmatch": "Deathmatch", "ggteam": "Escalation", "onefa": "Replication", "hurm": "Team Deathmatch",
    "premier": "Premier", "newmap": "New Map", "abilitydraftarena": "Ability Draft", "": "Custom",
}


def queue_name(q):
    """Display name for a stored queue (older rows stored the raw id title-cased)."""
    return {v.replace(" ", "").lower(): v for v in QUEUES.values()}.get((q or "").replace(" ", "").lower()) \
        or QUEUES.get((q or "").lower()) or q or "Custom"


NON_ROUND_QUEUES = {"deathmatch", "hurm"}  # no rounds: ACS/ADR and round scores don't apply


ABILITY_SLOTS = {"Grenade": "c", "Ability1": "q", "Ability2": "e", "Ultimate": "x"}  # valorant-api slot -> default key


def load():
    """Static content, cached on disk for a week."""
    maps = net.cached_json("val_maps", "https://valorant-api.com/v1/maps")["data"]
    agents = net.cached_json("val_agents", "https://valorant-api.com/v1/agents?isPlayableCharacter=true")["data"]
    tiers = net.cached_json("val_tiers", "https://valorant-api.com/v1/competitivetiers")["data"][-1]["tiers"]
    weapons = net.cached_json("val_weapons", "https://valorant-api.com/v1/weapons")["data"]
    seasons = net.cached_json("val_seasons", "https://valorant-api.com/v1/seasons")["data"]
    try:
        gear = net.cached_json("val_gear", "https://valorant-api.com/v1/gear")["data"]
    except Exception:  # only names shields in the round replay
        gear = []
    return {
        "gear": {g["uuid"].lower(): g["displayName"] for g in gear},
        "acts": _acts(seasons),
        "maps": {m["mapUrl"]: m for m in maps},
        "agents": {a["uuid"].lower(): {"name": a["displayName"], "icon": a.get("displayIcon"),
                                       "dev": a.get("developerName"), "abilities": {
            ABILITY_SLOTS[x["slot"]]: x["displayName"] for x in a.get("abilities") or [] if x.get("slot") in ABILITY_SLOTS}}
                   for a in agents},
        "tiers": {t["tier"]: {"name": t["tierName"].title(), "icon": t.get("smallIcon") or t.get("largeIcon")} for t in tiers},
        "weapons": {w["uuid"].lower(): w["displayName"] for w in weapons},
    }


ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9}


def _acts(seasons):
    """Season id -> {"label": "E4 A2" / "V26 A6", "start": unix time} for every act."""
    episodes = {s["uuid"].lower(): s["displayName"] for s in seasons if not s.get("parentUuid")}
    out = {}
    for s in seasons:
        if s.get("type") != "EAresSeasonType::Act":
            continue
        ep = re.sub(r"(?i)episode\s*(\d+)", r"E\1", episodes.get((s.get("parentUuid") or "").lower(), ""))
        act = re.sub(r"(?i)act\s+([IVX]+)", lambda m: f"A{ROMAN.get(m.group(1).upper(), m.group(1))}", s["displayName"])
        try:
            start = datetime.fromisoformat(s["startTime"].replace("Z", "+00:00")).timestamp()
        except (KeyError, TypeError, ValueError):
            start = None
        out[s["uuid"].lower()] = {"label": f"{ep} {act}".strip(), "start": start}
    return out


MINIMAP_DIR = os.path.join(CACHE_DIR, "val_minimaps")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def minimap_path(map_uuid):
    """Local copy of a map's minimap for /valmap/<map uuid>.png, or None. The tracker serves it itself so the round
    replay can read its pixels (it routes players along the corridors the minimap shows); valorant-api's own copy
    doesn't allow that."""
    if not UUID.fullmatch(map_uuid or ""):
        return None
    path = os.path.join(MINIMAP_DIR, map_uuid + ".png")
    if os.path.exists(path):
        return path
    try:
        r = net.http.get(f"https://media.valorant-api.com/maps/{map_uuid}/displayicon.png", timeout=20)
        r.raise_for_status()
    except requests.RequestException:
        return None
    if not r.content.startswith(b"\x89PNG"):
        return None
    os.makedirs(MINIMAP_DIR, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(r.content)
    os.replace(path + ".tmp", path)
    return path
