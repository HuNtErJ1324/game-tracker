"""League of Legends for the demo: matches as the League client records them (the match and its timeline), with the
live log the tracker keeps while you play and, for the newest two, what a downloaded replay adds. All of it goes
through the plugin's own summarizer (games/league/summary.py), so the stored matches have the current shape. Also
rank, champion mastery, and OP.GG-style builds and matchups for the champion pages, written into the OP.GG cache so
nothing is fetched.

Champion, item, spell and rune names and icons come from a slim copy of Riot's Data Dragon files (data/), copied
into the cache where the plugin looks for them.
"""
import json
import math
import os
import shutil
import time

from .common import LOL, ME, NAMES, R, gauss_int

DATA = os.path.join(os.path.dirname(__file__), "data")
PUUID = "demo0000-0000-4000-8000-000000000001"
PATCH, BUILD = "16.24", "16.24.537.3022"

POOL = {  # who the other players pick in each role
    "TOP": ["Darius", "Garen", "Malphite", "Sett", "Ornn", "Jax", "Camille", "Teemo"],
    "JUNGLE": ["Lee Sin", "Vi", "Amumu", "Kayn", "Graves", "Hecarim"],
    "MIDDLE": ["Zed", "Yasuo", "Annie", "Akali", "LeBlanc", "Malzahar", "Veigar", "Galio", "Fizz", "Syndra", "Orianna"],
    "BOTTOM": ["Jinx", "Caitlyn", "Ezreal", "Kai'Sa", "Ashe", "Jhin"],
    "UTILITY": ["Thresh", "Lulu", "Nautilus", "Leona", "Soraka", "Sona"],
}
MINE = [("MIDDLE", "Ahri", 9), ("MIDDLE", "Orianna", 4), ("MIDDLE", "Syndra", 3), ("MIDDLE", "Viktor", 2),
        ("UTILITY", "Lux", 1.5)]
ROLE_ORDER = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
KIND = {
    **dict.fromkeys(["Ahri", "Orianna", "Syndra", "Viktor", "Lux", "Annie", "Malzahar", "Veigar", "LeBlanc", "Brand",
                     "Ziggs"], "mage"),
    **dict.fromkeys(["Akali", "Fizz"], "apbruiser"), "Zed": "lethality", "Yasuo": "crit",
    **dict.fromkeys(["Jinx", "Caitlyn", "Ezreal", "Kai'Sa", "Ashe", "Jhin"], "crit"),
    **dict.fromkeys(["Darius", "Garen", "Sett", "Jax", "Camille", "Teemo"], "bruiser"),
    **dict.fromkeys(["Malphite", "Ornn", "Galio"], "tank"),
    **dict.fromkeys(["Lee Sin", "Vi", "Kayn", "Graves", "Hecarim"], "jungle"), "Amumu": "tank",
    **dict.fromkeys(["Lulu", "Soraka", "Sona"], "enchanter"),
    **dict.fromkeys(["Thresh", "Nautilus", "Leona"], "engage"),
}
LUX_SUPPORT = "enchanter"  # Lux in the support role builds like one
ARAM = ["Jinx", "Ezreal", "Brand", "Ziggs", "Veigar", "Sona", "Darius", "Lux", "Thresh", "Malphite", "Ahri", "Annie",
        "Garen", "Caitlyn", "Lulu", "Syndra", "Teemo", "Ashe", "Galio", "Viktor"]

# What each kind of champion builds: starting items, boots, and a few orders of finished items (the first three are
# the core, the rest fill the slots). COMPONENTS: what each finished item is built from (bought first).
START = {"mage": [1056, 2003], "apbruiser": [1056, 2003], "lethality": [1055, 2003], "crit": [1055, 2003],
         "bruiser": [1055, 2003], "tank": [1054, 2003], "jungle": [1101, 2003], "enchanter": [3865, 2003],
         "engage": [3865, 2003]}
BOOTS = {"mage": 3020, "apbruiser": 3020, "lethality": 3158, "crit": 3006, "bruiser": 3047, "tank": 3111, "jungle": 3047,
         "enchanter": 3158, "engage": 3111}
CORES = {
    "mage": [[6655, 4645, 3089, 3135, 3157], [3118, 4645, 3089, 3135, 3157], [6655, 3157, 3089, 3135, 4645],
             [4646, 4645, 3089, 3135, 3165]],
    "apbruiser": [[3152, 3100, 3157, 3089, 3135], [4646, 3152, 3089, 3157, 3135]],
    "lethality": [[3142, 6694, 6676, 6333, 3036], [6692, 3142, 6694, 3072, 6333]],
    "crit": [[6672, 3031, 3046, 3036, 3072], [3087, 3031, 3046, 3036, 3072], [3094, 3031, 3036, 3085, 3072]],
    "bruiser": [[3071, 3053, 6333, 3065, 3143], [6610, 3053, 6333, 3065, 3075], [3078, 3053, 6333, 3065, 3143]],
    "tank": [[3068, 3075, 3084, 3065, 2502], [3084, 3068, 2502, 3065, 3143]],
    "jungle": [[6692, 3071, 6333, 3053, 3065], [6699, 3142, 6694, 6333, 3053], [3071, 3053, 6333, 3065, 3143]],
    "enchanter": [[6617, 3504, 3107, 2065, 3065], [6617, 2065, 3107, 3504, 3065]],
    "engage": [[3190, 3107, 3075, 3143, 2502]],
}
COMPONENTS = {
    6655: [3802, 1052], 3118: [3802, 1052], 4645: [1058, 1052], 4646: [1026], 3089: [1058, 1058], 3135: [1026, 1052],
    3157: [2420, 1058], 3165: [3916, 1052], 3152: [1026, 1052], 3100: [3108], 3031: [1038, 1018], 6672: [6670, 1042],
    3046: [1018, 1042], 3036: [3035, 1038], 3072: [1038, 1053], 3085: [1018, 1042], 3094: [1018, 1042],
    3087: [1018, 1042], 3071: [3044, 3133], 3053: [3044, 1028], 6333: [1037, 3133], 6610: [3133, 3067],
    3078: [3044, 1037], 3065: [3067, 1028], 3068: [1031, 1028], 3075: [3076, 1031], 3084: [3067, 1028],
    2502: [1031, 1028], 3143: [3082, 1028], 6692: [1037, 1036], 3142: [3134, 1036], 6694: [3133, 1036],
    6676: [3134, 1018], 6699: [3134, 1036], 6617: [3067], 3504: [1052], 3107: [3067], 2065: [3067], 3190: [3067, 1029],
    **dict.fromkeys([3020, 3006, 3047, 3111, 3158], [1001]),
}
SUPPORT_ITEM = {"enchanter": [(480, 3866), (840, 3867), (960, 3870)], "engage": [(480, 3866), (840, 3867), (960, 3869)]}
SPELLS = {"TOP": [(4, 12), (4, 14)], "JUNGLE": [(4, 11)], "MIDDLE": [(4, 14), (4, 12)], "BOTTOM": [(4, 7), (4, 21)],
          "UTILITY": [(4, 14), (4, 3)], "ARAM": [(4, 32), (4, 6)]}
# Rune pages: (primary style, keystone and three more, secondary style, two runes)
PAGES = {
    "mage": [(8100, [8112, 8139, 8140, 8106], 8200, [8226, 8210]), (8200, [8229, 8226, 8210, 8237], 8300, [8304, 8347])],
    "apbruiser": [(8100, [8112, 8143, 8140, 8135], 8200, [8210, 8237])],
    "lethality": [(8100, [8112, 8143, 8140, 8106], 8200, [8210, 8237])],
    "crit": [(8000, [8008, 9111, 9104, 8014], 8100, [8139, 8135]), (8000, [8005, 9111, 9104, 8299], 8100, [8139, 8135])],
    "bruiser": [(8000, [8010, 9111, 9104, 8299], 8400, [8444, 8451])],
    "tank": [(8400, [8437, 8446, 8444, 8451], 8300, [8304, 8347])],
    "jungle": [(8000, [8010, 9111, 9104, 8299], 8100, [8139, 8106])],
    "enchanter": [(8200, [8214, 8226, 8210, 8236], 8400, [8473, 8453])],
    "engage": [(8400, [8439, 8463, 8473, 8242], 8300, [8345, 8347])],
}
MAX = {"Ahri": "QWE", "Orianna": "QWE", "Syndra": "QWE", "Viktor": "QEW", "Lux": "EQW"}  # the order you max abilities
DPM = {"mage": 850, "apbruiser": 800, "lethality": 700, "crit": 800, "bruiser": 600, "tank": 380, "jungle": 520,
       "enchanter": 260, "engage": 300}
XP = [0, 280, 660, 1140, 1720, 2400, 3180, 4060, 5040, 6120, 7300, 8580, 9960, 11440, 13020, 14700, 16480, 18360]

# Summoner's Rift on the 0..1 map (y up, as in games/league/common.py): each lane's path from Blue's end to Red's,
# where the fountains are, Blue's jungle camps (Red's are the mirror image), the two pits and every tower.
LANES = {"top": [(0.07, 0.45), (0.08, 0.92), (0.55, 0.93)], "mid": [(0.3, 0.3), (0.7, 0.7)],
         "bot": [(0.45, 0.07), (0.92, 0.08), (0.93, 0.55)]}
LANE_OF = {"TOP": "top", "MIDDLE": "mid", "BOTTOM": "bot", "UTILITY": "bot", "JUNGLE": None}
FOUNTAIN = {100: (0.035, 0.04), 200: (0.965, 0.96)}
CAMPS = [(0.25, 0.54), (0.15, 0.57), (0.26, 0.44), (0.48, 0.36), (0.53, 0.26), (0.57, 0.15)]
PITS = {"dragon": (0.67, 0.30), "baron": (0.32, 0.71)}
TOWERS = [  # Blue's (Red's mirror them): lane, tower type, where
    ("TOP_LANE", "OUTER_TURRET", (0.07, 0.71)), ("TOP_LANE", "INNER_TURRET", (0.08, 0.48)),
    ("TOP_LANE", "BASE_TURRET", (0.07, 0.33)), ("MID_LANE", "OUTER_TURRET", (0.40, 0.41)),
    ("MID_LANE", "INNER_TURRET", (0.33, 0.34)), ("MID_LANE", "BASE_TURRET", (0.26, 0.26)),
    ("BOT_LANE", "OUTER_TURRET", (0.70, 0.05)), ("BOT_LANE", "INNER_TURRET", (0.47, 0.07)),
    ("BOT_LANE", "BASE_TURRET", (0.30, 0.07)),
]
INHIBS = {"TOP_LANE": (0.07, 0.27), "MID_LANE": (0.21, 0.21), "BOT_LANE": (0.27, 0.07)}
NEXUS_TOWERS = [(0.12, 0.15), (0.15, 0.12)]
DRAGONS = ["FIRE_DRAGON", "WATER_DRAGON", "AIR_DRAGON", "EARTH_DRAGON", "HEXTECH_DRAGON", "CHEMTECH_DRAGON"]
SR_MIN, SR_MAX = (-120, -120), (14870, 14980)


def _units(uv):
    u, v = uv
    return {"x": round(SR_MIN[0] + u * (SR_MAX[0] - SR_MIN[0])), "y": round(SR_MIN[1] + v * (SR_MAX[1] - SR_MIN[1]))}


def _mirror(uv, team):
    return uv if team == 100 else (1 - uv[0], 1 - uv[1])


def _jit(uv, d=0.02):
    return (min(0.99, max(0.01, uv[0] + R.uniform(-d, d))), min(0.99, max(0.01, uv[1] + R.uniform(-d, d))))


def _along(path, s):
    """The point a share s (0..1) of the way along a polyline."""
    segs = [math.dist(a, b) for a, b in zip(path, path[1:])]
    d = max(0.0, min(1.0, s)) * sum(segs)
    for (a, b), L in zip(zip(path, path[1:]), segs):
        if d <= L:
            w = d / L if L else 0
            return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w)
        d -= L
    return path[-1]


# ---------------- the content files ----------------

def _install():
    """Put the Data Dragon copy where content.load() looks, and return it."""
    from ..config import CACHE_DIR
    os.makedirs(CACHE_DIR, exist_ok=True)
    shutil.copyfile(os.path.join(DATA, "lol_content.json"), os.path.join(CACHE_DIR, "lol_content.json"))
    from ..games.league import content
    return content.load()


def seed(sessions, now):
    """(match rows, snapshots) for League: matches inside its sessions, rank after each ranked match, mastery, and
    the OP.GG cache for the champion pages."""
    from ..games.league import common, summary
    static = _install()
    by_name = {c["name"]: int(k) for k, c in static["champions"].items()}
    others = R.sample(NAMES, len(NAMES))
    rows, snaps, played = [], [], []
    tier, div, lp = "GOLD", 2, 47
    wins = losses = 0
    plan = []
    for g, s, e in sessions:
        if g != LOL:
            continue
        t = s + R.uniform(2, 5) * 60
        while True:
            aram = R.random() < 0.28
            length = R.uniform(960, 1380) if aram else R.uniform(1500, 2250)
            if t + length > e and plan and plan[-1][0] >= s:
                break
            plan.append((t, length, aram))
            t += length + R.uniform(3, 8) * 60
    for i, (start, length, aram) in enumerate(plan):
        queue = 450 if aram else 420 if R.random() < 0.78 else 400
        g, tl, live, me_role = _game(start, length, queue, by_name, others, static)
        replay = _replay(g, tl) if not aram and i >= len(plan) - 3 else None
        lp_change = None
        if queue == 420:
            won = next(p for p in g["participants"] if p["participantId"] == g["_me"])["stats"]["win"]
            lp_change = R.randint(18, 25) if won else -R.randint(15, 21)
            wins, losses = wins + won, losses + (not won)
            lp += lp_change
            if lp >= 100:
                tier, div, lp = (tier, div - 1, lp - 100) if div > 1 else (_next(tier), 4, lp - 100)
            elif lp < 0:
                tier, div, lp = (tier, div + 1, lp + 100) if div < 4 else (_prev(tier), 1, lp + 100)
        g.pop("_me")
        got = summary.summarize(g, tl, PUUID, static, live=live, lp_change=lp_change, replay=replay)
        m, tracks = got
        rows.append({"id": common.match_id(g["gameId"]), "game_id": LOL, "ts": m["start"], "data": m})
        if tracks:
            snaps.append({"game_id": LOL, "kind": f"lol_tracks:{g['gameId']}", "ts": m["start"] + m["length_sec"],
                          "data": tracks})
        if queue == 420:
            snaps.append({"game_id": LOL, "kind": "lol_rank", "ts": m["start"] + m["length_sec"] + 90,
                          "data": _rank(static, tier, div, lp, 38 + wins, 33 + losses)})
        played.append(m)
    if not any(s["kind"] == "lol_rank" for s in snaps):
        snaps.append({"game_id": LOL, "kind": "lol_rank", "ts": now - 86400, "data": _rank(static, tier, div, lp, 38, 33)})
    snaps.append({"game_id": LOL, "kind": "lol_mastery", "ts": now - 3 * 86400, "data": _mastery(static, played)})
    _opgg(played, now)
    return rows, snaps


TIER_ORDER = ("IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND")


def _next(tier):
    return TIER_ORDER[min(len(TIER_ORDER) - 1, TIER_ORDER.index(tier) + 1)]


def _prev(tier):
    return TIER_ORDER[max(0, TIER_ORDER.index(tier) - 1)]


def _rank(static, tier, div, lp, wins, losses):
    from ..games.league import common, content
    divs = {1: "I", 2: "II", 3: "III", 4: "IV"}
    solo = {"queue": "RANKED_SOLO_5x5", "name": "Ranked Solo/Duo", "tier": tier, "division": divs[div], "lp": lp,
            "wins": wins, "losses": losses, "crest": content.crest(tier), "provisional": 0, "previous": "SILVER"}
    flex = {"queue": "RANKED_FLEX_SR", "name": "Ranked Flex", "tier": "SILVER", "division": "I", "lp": 12, "wins": 6,
            "losses": 5, "crest": content.crest("SILVER"), "provisional": 0, "previous": None}
    return {"name": ME, "level": 214, "queues": [solo, flex],
            "values": {q["queue"]: common.rank_value(q["tier"], q["division"], q["lp"]) for q in (solo, flex)},
            "icon": f"{content.CDN}/{static['version']}/img/profileicon/29.png"}


def _mastery(static, played):
    from ..games.league import content
    points = {"Ahri": 418_000, "Orianna": 151_000, "Syndra": 96_000, "Viktor": 54_000, "Lux": 71_000, "Jinx": 38_000,
              "Brand": 22_000, "Ziggs": 19_000, "Thresh": 17_000, "Veigar": 15_000, "Annie": 12_000, "Sona": 9_000}
    last = {}
    for m in played:
        last[m["champion"]] = m["start"] + m["length_sec"]
        points[m["champion"]] = points.get(m["champion"], 6000) + R.randint(400, 900)
    out = []
    for name, pts in sorted(points.items(), key=lambda t: -t[1]):
        if name not in last:
            continue  # every champion listed has a page (champion pages are built from tracked matches)
        ch = next((c for c in static["champions"].values() if c["name"] == name), None)
        out.append({"champion": name, "icon": (ch or {}).get("icon"), "level": max(1, min(60, pts // 11_000 + 1)),
                    "points": pts, "last_played": last.get(name) or time.time() - R.uniform(20, 200) * 86400})
    return {"champions": out}


# ---------------- one match ----------------

def _pick_mine():
    role, champ, _ = R.choices(MINE, [w for _, _, w in MINE])[0]
    return role, champ


def _game(start, length, queue, by_name, others, static):
    """(the client's match record, its timeline, the live log, your role) for one match."""
    aram = queue == 450
    my_team = R.choice((100, 200))
    won = R.random() < 0.54
    names = R.sample(others, 9)
    if aram:
        champs = R.sample(ARAM, 10)
        roles = [None] * 10
    else:
        my_role, my_champ = _pick_mine()
        champs, roles, used = [], [], {my_champ}
        for team in (100, 200):
            for role in ROLE_ORDER:
                if team == my_team and role == my_role:
                    champs.append(my_champ)
                else:
                    champs.append(R.choice([c for c in POOL[role] if c not in used]))
                used.add(champs[-1])
                roles.append(role)
    mine = [i for i in range(10) if (100 if i < 5 else 200) == my_team]
    me_idx = mine[0] if aram else next(i for i in mine if roles[i] == my_role)
    players = []
    name_iter = iter(names)
    for i in range(10):
        team = 100 if i < 5 else 200
        champ = champs[i]
        kind = KIND.get(champ, "mage")
        if roles[i] == "UTILITY" and kind == "mage":
            kind = LUX_SUPPORT
        name = ME if i == me_idx else next(name_iter)
        players.append({"pid": i + 1, "team": team, "champ": champ, "kind": kind, "role": roles[i], "name": name,
                        "me": i == me_idx, "skill": R.uniform(0.85, 1.15) + (0.08 if (team == my_team) == won else -0.04)})
    me = players[me_idx]
    win_team = my_team if won else 300 - my_team
    events, deaths = _fights(players, length, win_team, aram)
    objectives, team_obj = _objectives(players, length, win_team, aram)
    events += objectives
    events.sort(key=lambda e: e["timestamp"])
    econ = {p["pid"]: _economy(p, length, deaths, events, aram) for p in players}
    frames = _frames(players, length, deaths, events, econ, aram)
    # the client's per-player record
    minutes = length / 60
    parts, idents = [], []
    for p in players:
        st = econ[p["pid"]]
        k = sum(1 for e in events if e["type"] == "CHAMPION_KILL" and e["killerId"] == p["pid"])
        d = sum(1 for e in events if e["type"] == "CHAMPION_KILL" and e["victimId"] == p["pid"])
        a = sum(1 for e in events if e["type"] == "CHAMPION_KILL" and p["pid"] in e["assistingParticipantIds"])
        spells = R.choice(SPELLS["ARAM" if aram else p["role"]])
        primary, runes, sub, sub_runes = R.choice(PAGES[p["kind"]])
        if p["me"] and not aram and p["champ"] == "Ahri" and R.random() < 0.3:
            primary, runes, sub, sub_runes = PAGES["mage"][1]  # sometimes Comet instead of Electrocute
        dmg = round(DPM[p["kind"]] * minutes * p["skill"] * (1.6 if aram else 1) * R.uniform(0.8, 1.2) + k * 400)
        magic = p["kind"] in ("mage", "apbruiser", "enchanter")
        taken = round(minutes * (1250 if p["kind"] in ("tank", "engage", "bruiser") else 800) * R.uniform(0.8, 1.25)
                      * (1.5 if aram else 1))
        items = st["final"]
        stats = {
            "win": p["team"] == win_team, "kills": k, "deaths": d, "assists": a, "champLevel": st["level"],
            "totalMinionsKilled": st["cs"], "neutralMinionsKilled": st["jungle"], "goldEarned": st["gold"],
            "goldSpent": st["spent"], "totalDamageDealtToChampions": dmg,
            "magicDamageDealtToChampions": round(dmg * (0.85 if magic else 0.1)),
            "physicalDamageDealtToChampions": round(dmg * (0.1 if magic else 0.82)),
            "trueDamageDealtToChampions": round(dmg * (0.05 if magic else 0.08)),
            "totalDamageTaken": taken, "physicalDamageTaken": round(taken * 0.55), "magicalDamageTaken": round(taken * 0.4),
            "trueDamageTaken": round(taken * 0.05), "damageSelfMitigated": round(taken * R.uniform(0.3, 1.1)),
            "totalHeal": round(minutes * R.uniform(60, 400)), "totalUnitsHealed": R.randint(1, 5),
            "damageDealtToObjectives": round(minutes * (600 if p["role"] == "JUNGLE" else 250) * R.uniform(0.6, 1.4)),
            "damageDealtToTurrets": round(minutes * R.uniform(40, 250)),
            "visionScore": round(minutes * {"UTILITY": 2.4, "JUNGLE": 1.3}.get(p["role"], 0.75) * R.uniform(0.75, 1.25) * (0.2 if aram else 1)),
            "wardsPlaced": 0 if aram else round(minutes * {"UTILITY": 1.1, "JUNGLE": 0.5}.get(p["role"], 0.35) * R.uniform(0.7, 1.3)),
            "wardsKilled": 0 if aram else R.randint(0, 9 if p["role"] == "UTILITY" else 4),
            "visionWardsBoughtInGame": 0 if aram else R.randint(*{"UTILITY": (3, 8), "JUNGLE": (2, 5)}.get(p["role"], (0, 3))),
            "timeCCingOthers": R.randint(5, 60), "totalTimeCrowdControlDealt": R.randint(30, 400),
            "turretKills": sum(1 for e in events if e["type"] == "BUILDING_KILL" and e["killerId"] == p["pid"] and e["buildingType"] == "TOWER_BUILDING"),
            "inhibitorKills": sum(1 for e in events if e["type"] == "BUILDING_KILL" and e["killerId"] == p["pid"] and e["buildingType"] == "INHIBITOR_BUILDING"),
            "largestKillingSpree": min(k, R.randint(0, 4)), "largestMultiKill": 1 if k else 0,
            "doubleKills": 1 if k >= 4 and R.random() < 0.4 else 0, "tripleKills": 1 if k >= 7 and R.random() < 0.2 else 0,
            "largestCriticalStrike": R.randint(300, 900) if p["kind"] == "crit" else 0,
            "longestTimeSpentLiving": R.randint(240, 900),
            "firstBloodKill": False, "firstBloodAssist": False, "firstTowerKill": False,
            "gameEndedInSurrender": length < 1800 and not aram and R.random() < 0.4, "gameEndedInEarlySurrender": False,
            "perkPrimaryStyle": primary, "perkSubStyle": sub,
            **{f"perk{i}": r for i, r in enumerate(runes + sub_runes)},
            **{f"item{i}": items[i] if i < len(items) else 0 for i in range(6)}, "item6": st["trinket"],
        }
        parts.append({"participantId": p["pid"], "teamId": p["team"], "championId": by_name[p["champ"]],
                      "spell1Id": spells[0], "spell2Id": spells[1], "teamPosition": p["role"] or "", "stats": stats})
        game_name, _, tag = p["name"].partition("#")
        idents.append({"participantId": p["pid"], "player": {
            "puuid": PUUID if p["me"] else f"demo{p['pid']:04d}-{R.getrandbits(32):08x}", "gameName": game_name,
            "tagLine": tag, "summonerName": game_name}})
    first = next((e for e in events if e["type"] == "CHAMPION_KILL"), None)
    if first:
        parts[first["killerId"] - 1]["stats"]["firstBloodKill"] = True
    bans = [c for c in (ARAM if aram else sum(POOL.values(), [])) if c not in champs]
    teams = []
    for team in (100, 200):
        ob = team_obj[team]
        teams.append({"teamId": team, "win": "Win" if team == win_team else "Fail", "towerKills": ob["towers"],
                      "inhibitorKills": ob["inhibitors"], "dragonKills": ob["dragons"], "baronKills": ob["barons"],
                      "riftHeraldKills": ob["heralds"], "hordeKills": ob["grubs"],
                      "bans": [] if aram else [{"championId": by_name[c], "pickTurn": i + 1}
                                               for i, c in enumerate(R.sample(bans, 5))]})
    game_id = R.randint(7_100_000_000, 7_400_000_000)
    g = {"gameId": game_id, "gameCreation": int(start * 1000), "gameDuration": round(length), "gameVersion": BUILD,
         "queueId": queue, "gameMode": "ARAM" if aram else "CLASSIC", "mapId": 12 if aram else 11,
         "participants": parts, "participantIdentities": idents, "teams": teams, "_me": me["pid"]}
    return g, {"frames": frames}, _live(players, me, econ, deaths, length, aram), me["role"]


def _fights(players, length, win_team, aram):
    """Every champion kill: (timeline events, {pid: [(died at, seconds dead)]})."""
    by_team = {t: [p for p in players if p["team"] == t] for t in (100, 200)}
    per_min = R.uniform(2.2, 3.0) if aram else R.uniform(1.15, 1.6)
    n = gauss_int(length / 60 * per_min, 4, 8, 90)
    dead = {p["pid"]: [] for p in players}
    events = []

    def alive(p, t):
        return not any(a <= t < a + d for a, d in dead[p["pid"]])

    times = sorted(R.uniform(150 if aram else 170, length - 20) for _ in range(n))
    for t in times:
        mins = t / 60
        if aram:
            spot = _along([(0.2, 0.2), (0.8, 0.8)], R.uniform(0.3, 0.7))
            near = [p for p in players if alive(p, t)]
        elif mins < 14:
            lane = R.choice(["top", "mid", "bot", "bot", "jungle"])
            if lane == "jungle":
                camp_team = R.choice((100, 200))
                spot = _mirror(R.choice(CAMPS), camp_team)
                near = [p for p in players if alive(p, t) and (p["role"] == "JUNGLE" or R.random() < 0.1)]
            else:
                spot = _along(LANES[lane], R.uniform(0.4, 0.6))
                near = [p for p in players if alive(p, t) and (LANE_OF[p["role"]] == lane or
                                                               (p["role"] == "JUNGLE" and R.random() < 0.4))]
        else:
            spot = R.choice([PITS["dragon"], PITS["baron"], _along(LANES["mid"], R.uniform(0.35, 0.65)),
                             _along(LANES[R.choice(("top", "bot"))], R.uniform(0.3, 0.7))])
            near = [p for p in players if alive(p, t) and R.random() < 0.7]
        sides = {tm: [p for p in near if p["team"] == tm] for tm in (100, 200)}
        if not sides[100] or not sides[200]:
            continue
        losing = R.choices((100, 200), [(0.4 if tm == win_team else 0.6) for tm in (100, 200)])[0]
        victims = R.sample(sides[losing], min(len(sides[losing]), R.choices((1, 1, 1, 2, 3), k=1)[0]
                                              if mins < 14 and not aram else R.choice((1, 2, 2, 3, 4))))
        for j, v in enumerate(victims):
            tt = round(t + j * R.uniform(1.5, 4), 1)
            killers = sides[300 - losing]
            weights = [k["skill"] * (1.6 if k["kind"] in ("mage", "crit", "lethality", "apbruiser") else 1) for k in killers]
            killer = R.choices(killers, weights)[0]
            helpers = [k["pid"] for k in killers if k is not killer and R.random() < 0.55]
            level = min(18, 1 + int(tt / 60 / 1.9))
            dur = round(min(75, 6 + 2.1 * level + max(0, tt / 60 - 15) * 0.9), 1)
            dead[v["pid"]].append((tt, dur))
            events.append({"type": "CHAMPION_KILL", "timestamp": int(tt * 1000), "killerId": killer["pid"],
                           "victimId": v["pid"], "assistingParticipantIds": helpers, "position": _units(_jit(spot, 0.025))})
    return events, dead


def _objectives(players, length, win_team, aram):
    """Monsters, towers and inhibitors: (timeline events, {team: counts})."""
    counts = {t: {"towers": 0, "inhibitors": 0, "dragons": 0, "barons": 0, "heralds": 0, "grubs": 0} for t in (100, 200)}
    events = []
    by_team = {t: [p for p in players if p["team"] == t] for t in (100, 200)}
    lean = lambda: R.choices((win_team, 300 - win_team), (0.65, 0.35))[0]

    def killer(team, role=None):
        ps = [p for p in by_team[team] if role is None or p["role"] == role] or by_team[team]
        return R.choice(ps)

    def add(t, typ, **kw):
        events.append({"type": typ, "timestamp": int(t * 1000), **kw})

    if not aram:
        t = R.uniform(300, 360)
        while t < length - 60:
            team = lean()
            add(t, "ELITE_MONSTER_KILL", monsterType="DRAGON", monsterSubType=R.choice(DRAGONS),
                killerId=killer(team, "JUNGLE")["pid"], killerTeamId=team, position=_units(PITS["dragon"]),
                assistingParticipantIds=[])
            counts[team]["dragons"] += 1
            t += R.uniform(300, 420)
        team = lean()
        for k in range(3):
            add(R.uniform(330, 420) + k * 20, "ELITE_MONSTER_KILL", monsterType="HORDE", killerId=killer(team, "JUNGLE")["pid"],
                killerTeamId=team, position=_units(PITS["baron"]), assistingParticipantIds=[])
            counts[team]["grubs"] += 1
        if length > 900:
            team = lean()
            add(R.uniform(900, 1000), "ELITE_MONSTER_KILL", monsterType="RIFTHERALD", killerId=killer(team, "JUNGLE")["pid"],
                killerTeamId=team, position=_units(PITS["baron"]), assistingParticipantIds=[])
            counts[team]["heralds"] += 1
        if length > 1560:
            team = lean()
            add(R.uniform(1500, min(length - 90, 1800)), "ELITE_MONSTER_KILL", monsterType="BARON_NASHOR",
                killerId=killer(team, "JUNGLE")["pid"], killerTeamId=team, position=_units(PITS["baron"]),
                assistingParticipantIds=[p["pid"] for p in by_team[team] if R.random() < 0.6])
            counts[team]["barons"] += 1
    # towers: the losing team loses more of theirs, and the winner breaks the base at the end
    loser = 300 - win_team
    order = {"OUTER_TURRET": (600, 1100), "INNER_TURRET": (1000, 1500), "BASE_TURRET": (1400, 1900)}
    lanes = ["TOP_LANE", "MID_LANE", "BOT_LANE"] if not aram else ["MID_LANE"]
    for owner, share in ((loser, 1.0), (win_team, 0.35)):
        for lane in lanes:
            for lane_, kind, uv in TOWERS:
                if lane_ != lane:
                    continue
                lo, hi = order[kind]
                if aram:
                    lo, hi = lo * 0.6, hi * 0.6
                if R.random() > share or lo > length - 30:
                    break
                t = R.uniform(lo, min(hi, length - 30))
                taker = 300 - owner
                add(t, "BUILDING_KILL", teamId=owner, buildingType="TOWER_BUILDING", towerType=kind, laneType=lane,
                    killerId=killer(taker)["pid"] if R.random() < 0.8 else 0, position=_units(_mirror(uv, owner)),
                    assistingParticipantIds=[])
                counts[taker]["towers"] += 1
                if kind == "BASE_TURRET" and owner == loser:
                    add(t + R.uniform(10, 40), "BUILDING_KILL", teamId=owner, buildingType="INHIBITOR_BUILDING",
                        laneType=lane, killerId=killer(taker)["pid"], position=_units(_mirror(INHIBS[lane], owner)),
                        assistingParticipantIds=[])
                    counts[taker]["inhibitors"] += 1
    if counts[win_team]["inhibitors"] or aram:
        for k, uv in enumerate(NEXUS_TOWERS):
            add(length - 40 + k * 15, "BUILDING_KILL", teamId=loser, buildingType="TOWER_BUILDING",
                towerType="NEXUS_TURRET", laneType="MID_LANE", killerId=killer(win_team)["pid"],
                position=_units(_mirror(uv, loser)), assistingParticipantIds=[])
            counts[win_team]["towers"] += 1
    return events, counts


def _economy(p, length, deaths, events, aram):
    """A player's gold, XP and CS over the match, and what they bought when: {"at": fn(t) -> (gold, xp, cs, jungle),
    "buys": [(t, [inventory])], ...final numbers}."""
    pid, role, kind = p["pid"], p["role"], p["kind"]
    kills = sorted(e["timestamp"] / 1000 for e in events if e["type"] == "CHAMPION_KILL" and e["killerId"] == pid)
    helps = sorted(e["timestamp"] / 1000 for e in events if e["type"] == "CHAMPION_KILL" and pid in e["assistingParticipantIds"])
    skill = p["skill"]
    cs_rate = 3.6 if aram else {"JUNGLE": 0.4, "UTILITY": 0.9}.get(role, 7.1) * skill
    jg_rate = 0 if aram else 5.3 * skill if role == "JUNGLE" else 0.15
    xp_rate = 760 if aram else {"JUNGLE": 470, "UTILITY": 370, "BOTTOM": 450}.get(role, 520) * skill
    t0 = 0 if aram else 90

    def at(t):
        live = max(0, t - t0) / 60
        cs, jg = int(cs_rate * live), int(jg_rate * live)
        k = sum(1 for x in kills if x <= t)
        a = sum(1 for x in helps if x <= t)
        gold = (1400 if aram else 500) + max(0, t - 65) * (2.6 if aram else 2.04) + cs * 21 + jg * 32 + k * 300 + a * 130
        if role == "UTILITY":
            gold += max(0, t - 90) * 0.9
        xp = xp_rate * t / 60 * (1 + t / 4000) + k * 150 + a * 60
        return round(gold), round(xp), cs, jg

    def level_of(xp):
        return sum(1 for x in XP if xp >= x)

    # shopping: at the start, after each death and on a back every few minutes
    core = R.choice(CORES[kind])
    steps = []
    for n, it in enumerate(core):
        comps = COMPONENTS.get(it, [])
        steps += [(c, ()) for c in comps] + [(it, tuple(comps))]
        if n == 0:
            steps += [(1001, ()), (BOOTS[kind], (1001,))]
    if role == "JUNGLE":
        start = [R.choice((1101, 1102, 1103)), 2003]
    else:
        start = START[kind]
    shops = [0.0]
    for t, d in deaths[pid]:
        shops.append(t + d)
    if not aram:
        t = R.uniform(200, 260)
        while t < length:
            shops.append(t)
            t += R.uniform(240, 330)
    shops = sorted(s for s in set(round(x) for x in shops) if s < length - 10)
    gold_of = lambda iid: _GOLD.get(iid, 0)
    inv, spent = list(start), sum(gold_of(i) for i in start)
    hist = [(0, list(inv), spent)]
    inv = [i for i in inv if i != 2003]
    hist.append((round(R.uniform(80, 140)) if not aram else 60, list(inv), spent))  # the potion, drunk
    i = 0
    for s in shops[1:]:
        budget = at(s)[0] - spent
        changed = False
        for t_up, up in SUPPORT_ITEM.get(kind, ()):  # the support item grows as its quest goes on
            old = next((x for x in inv if x in (3865, 3866, 3867, 3869, 3870)), None)
            if s >= t_up and old is not None and old != up and (3865, 3866, 3867, 3869, 3870).index(old) < (3865, 3866, 3867, 3869, 3870).index(up):
                inv[inv.index(old)] = up
                changed = True
        while i < len(steps):
            it, used = steps[i]
            cost = gold_of(it) - sum(gold_of(c) for c in used if c in inv)
            if cost > budget:
                break
            for c in used:
                if c in inv:
                    inv.remove(c)
            if len(inv) >= 6:
                sell = next((x for x in inv if x in (1054, 1055, 1056, 1101, 1102, 1103)), None)
                if sell is None:
                    break
                inv.remove(sell)
                budget += gold_of(sell) * 0.4
                spent -= gold_of(sell) * 0.4
            inv.append(it)
            budget -= cost
            spent += cost
            changed = True
            i += 1
        if changed:
            hist.append((s, list(inv), round(spent)))
    gold, xp, cs, jg = at(length)
    trinket = 3364 if role in ("JUNGLE", "UTILITY") else 3340
    finals = [x for x in inv if x not in (2003,)]
    return {"at": at, "level_of": level_of, "hist": hist, "final": finals[:6], "trinket": 0 if aram else trinket,
            "gold": gold, "spent": round(spent), "cs": cs, "jungle": jg, "level": min(18, level_of(xp))}


_GOLD = {}


def _frames(players, length, deaths, events, econ, aram):
    """The timeline's frames: everyone's position, gold, XP, CS and level once a minute, and the events between."""
    out = []
    marks = list(range(0, int(length) + 1, 60))
    if marks[-1] != int(length):
        marks.append(int(length))
    focus = {}
    for m in range(0, len(marks) + 1):
        shared = R.choice(["mid", "dragon", "baron", "bot", "top"])
        focus[m] = {t: shared if R.random() < 0.7 else R.choice(["mid", "dragon", "baron", "bot", "top"]) for t in (100, 200)}
    prev = -1
    for n, t in enumerate(marks):
        pf = {}
        for p in players:
            gold, xp, cs, jg = econ[p["pid"]]["at"](t)
            spent = max([0] + [sp for s, _, sp in econ[p["pid"]]["hist"] if s <= t])
            pf[str(p["pid"])] = {"participantId": p["pid"], "position": _units(_where(p, t, deaths, events, focus.get(t // 60), aram)),
                                 "totalGold": gold, "currentGold": max(0, gold - spent), "xp": xp,
                                 "level": min(18, econ[p["pid"]]["level_of"](xp)), "minionsKilled": cs,
                                 "jungleMinionsKilled": jg}
        evs = [e for e in events if prev < e["timestamp"] <= t * 1000]
        out.append({"timestamp": t * 1000, "participantFrames": pf, "events": evs})
        prev = t * 1000
    return out


def _where(p, t, deaths, events, focus, aram):
    """Where a player is at second t (0..1, y up)."""
    team = p["team"]
    for a, d in deaths[p["pid"]]:
        if a <= t < a + d:
            return FOUNTAIN[team]
    near = [e for e in events if e["type"] == "CHAMPION_KILL" and abs(e["timestamp"] / 1000 - t) < 25
            and p["pid"] in (e["killerId"], e["victimId"], *e["assistingParticipantIds"])]
    if near:
        pos = near[0]["position"]
        u = (pos["x"] - SR_MIN[0]) / (SR_MAX[0] - SR_MIN[0])
        v = (pos["y"] - SR_MIN[1]) / (SR_MAX[1] - SR_MIN[1])
        return _jit((u, v), 0.03)
    if t < 60:
        return _jit(FOUNTAIN[team], 0.01)
    if aram:
        s = 0.5 + (-0.08 if team == 100 else 0.08) + R.uniform(-0.1, 0.1)
        return _jit(_along([(0.18, 0.18), (0.82, 0.82)], s), 0.03)
    lean = -0.06 if team == 100 else 0.06
    if t < 840:
        if p["role"] == "JUNGLE":
            if R.random() < 0.3:
                lane = R.choice(("top", "mid", "bot"))
                return _jit(_along(LANES[lane], 0.5 + lean), 0.04)
            return _jit(_mirror(R.choice(CAMPS), team), 0.02)
        return _jit(_along(LANES[LANE_OF[p["role"]]], 0.5 + lean + R.uniform(-0.08, 0.08)), 0.02)
    f = (focus or {}).get(team, "mid")
    if p["role"] == "TOP" and R.random() < 0.45:
        f = R.choice(("top", "bot"))
    spot = PITS.get(f) or _along(LANES[f], 0.5 + lean + R.uniform(-0.15, 0.15))
    return _jit(spot, 0.04)


def _live(players, me, econ, deaths, length, aram):
    """The live log the tracker keeps while you play: everyone's items every few seconds, your skill points, your
    unspent gold, and everyone's deaths."""
    items = {p["name"]: [[round(t, 1), ids] for t, ids, _ in econ[p["pid"]]["hist"]] for p in players}
    lv_times, last = [], 1
    at, level_of = econ[me["pid"]]["at"], econ[me["pid"]]["level_of"]
    for t in range(0, int(length), 5):
        lv = min(18, level_of(at(t)[1]))
        while last < lv:
            last += 1
            lv_times.append(t)
    order = MAX.get(me["champ"], "QWE")
    skills, pts = [], {"Q": 0, "W": 0, "E": 0, "R": 0}
    for n, t in enumerate([0] + lv_times):
        lv = n + 1
        if lv in (6, 11, 16):
            key = "R"
        elif lv <= 3:
            key = order[lv - 1]  # one point in each basic ability first
        else:
            key = next((k for k in order if pts[k] < 5), order[0])
        pts[key] += 1
        skills.append([t + 0.5, key, lv])
    hist = econ[me["pid"]]["hist"]
    samples = [[t, max(0, at(t)[0] - max(sp for s, _, sp in hist if s <= t))] for t in range(0, int(length), 10)]
    dead = {p["name"]: [[a, d, None] for a, d in deaths[p["pid"]]] for p in players}
    return {"me": me["name"], "joined": 0, "items": items, "skills": skills, "samples": samples, "deaths": dead,
            "events": [], "players": [{"name": p["name"], "position": p["role"] or ""} for p in players]}


def _replay(g, tl):
    """What a downloaded replay adds: Riot's roles, everyone's ability casts, pings, wards and jungle numbers, level-up
    times and death timers (no movement: the demo has none to unscramble)."""
    out = {"patch": PATCH, "build": BUILD, "players": {}, "levels": {}, "deaths": {}, "file": f"EUW1-{g['gameId']}.rofl",
           "checked": {"packets": "level-ups and deaths line up with Riot's timeline"}}
    frames = tl["frames"]
    for p in g["participants"]:
        pid, st, role = p["participantId"], p["stats"], p["teamPosition"]
        lv_t, last = [], 1
        for f in frames:
            lv = f["participantFrames"][str(pid)]["level"]
            while last < lv:
                last += 1
                lv_t.append([last, round(f["timestamp"] / 1000 - R.uniform(0, 55), 1)])
        dead = [[e["timestamp"] / 1000, round(min(75, 6 + 2.1 * min(18, 1 + int(e["timestamp"] / 114000)) + max(0, e["timestamp"] / 60000 - 15) * 0.9), 1)]
                for f in frames for e in f["events"] if e["type"] == "CHAMPION_KILL" and e["victimId"] == pid]
        out["levels"][str(pid)] = lv_t
        out["deaths"][str(pid)] = dead
        mins = g["gameDuration"] / 60
        out["players"][str(pid)] = {
            "role": role, "level": st["champLevel"],
            "casts": {"Q": round(mins * R.uniform(5, 11)), "W": round(mins * R.uniform(2, 6)), "E": round(mins * R.uniform(2, 5)),
                      "R": round(mins * R.uniform(0.3, 0.8)), "D": R.randint(4, 10), "F": R.randint(3, 9)},
            "pings": {k: v for k, v in (("on_my_way", R.randint(0, 14)), ("enemy_missing", R.randint(0, 9)),
                                        ("assist_me", R.randint(0, 4)), ("danger", R.randint(0, 6)),
                                        ("push", R.randint(0, 3))) if v},
            "control_wards": st["visionWardsBoughtInGame"], "own_jungle": round(st["neutralMinionsKilled"] * 0.8),
            "enemy_jungle": round(st["neutralMinionsKilled"] * 0.2) + R.randint(0, 6),
            "plates": R.randint(0, 5) if role != "JUNGLE" else R.randint(0, 2),
            "time_dead": round(sum(d for _, d in dead)), "epic_damage": R.randint(500, 4000) * (4 if role == "JUNGLE" else 1),
            "shielded": R.randint(2000, 9000) if role == "UTILITY" else 0,
            "healed_allies": R.randint(1500, 7000) if role == "UTILITY" else 0,
            "cc_on_champions": R.randint(10, 80), "stolen": 0, "taken_from_champions": st["totalDamageTaken"] // 2,
            "items_bought": R.randint(14, 26), "consumables": R.randint(2, 9)}
    return out


# ---------------- OP.GG's cache ----------------

TIPS = [
    "{opp} wins short trades early: stand behind your minions and answer when {opp}'s main ability is on cooldown.",
    "The lane turns on level 6: keep your escape for {opp}'s all-in and punish the cooldown afterwards.",
    "Push the wave and look for river plays: {opp} roams well once your lane is slow-pushing.",
    "Even lane: take the cannon wave trades and keep vision in the side brush against {opp}'s jungler.",
]


def _opgg(played, now):
    """OP.GG's numbers for every champion you play on the Rift, where opgg.py keeps its cache (fresh, so it's used)."""
    from ..games.league import opgg
    from ..games.league.common import ROLE_NAMES
    from collections import Counter, defaultdict
    rift = [m for m in played if m.get("map_id") == 11 and m.get("role") in opgg.POSITIONS]
    faced = defaultdict(Counter)
    for m in rift:
        if m.get("opponent"):
            faced[(m["champion"], m["role"])][m["opponent"]["champion"]] += 1
    for (champ, role), n in Counter((m["champion"], m["role"]) for m in rift).items():
        pos = opgg.POSITIONS[role]
        kind = LUX_SUPPORT if role == "UTILITY" and KIND.get(champ) == "mage" else KIND.get(champ, "mage")
        core = CORES[kind][0]
        page = PAGES[kind][0]
        rune = lambda i: _RUNES.get(str(i), {}).get("name", "?")
        style = lambda i: _STYLES.get(str(i), {}).get("name", "?")
        item = lambda i: _ITEMS.get(str(i), {}).get("name", f"Item {i}")
        spells = SPELLS[role][0]
        games = R.randint(18_000, 95_000)
        choice = lambda ids, pick, win: {"ids": [str(i) for i in ids], "names": [item(i) for i in ids],
                                         "games": round(games * pick), "win": win, "pick": pick}
        order = MAX.get(champ, "QWE")
        c = {"v": opgg.VERSION, "champion": champ, "position": pos, "patch": PATCH, "url": opgg.page(champ, pos),
             "fetched": now - R.uniform(600, 7200), "tier_name": opgg.TIER_NAME, "games": games,
             "win": round(R.uniform(0.485, 0.535), 4), "pick": round(R.uniform(0.04, 0.14), 4),
             "ban": round(R.uniform(0.02, 0.12), 4), "tier": R.choice((1, 2, 2, 3)), "rank": R.randint(2, 14),
             "runes": {"keystone": rune(page[1][0]), "tree": style(page[0]), "primary": [rune(i) for i in page[1]],
                       "secondary_tree": style(page[2]), "secondary": [rune(i) for i in page[3]],
                       "games": round(games * 0.46), "win": round(R.uniform(0.5, 0.54), 4), "pick": 0.46},
             "spells": {"ids": [str(s) for s in spells], "names": [_SPELLS.get(str(s), {}).get("name", "?") for s in spells],
                        "games": round(games * 0.71), "win": round(R.uniform(0.5, 0.53), 4), "pick": 0.71},
             "starter": choice(START[kind], 0.83, round(R.uniform(0.5, 0.53), 4)),
             "boots": choice([BOOTS[kind]], 0.64, round(R.uniform(0.5, 0.54), 4)),
             "core": choice(core[:3], 0.21, round(R.uniform(0.51, 0.56), 4)),
             "items": [choice([i], p, round(R.uniform(0.49, 0.57), 4)) for i, p in zip(core[2:] + [3135, 3157], (0.38, 0.31, 0.24, 0.18))],
             "max": {"order": " > ".join(order), "games": round(games * 0.78), "win": round(R.uniform(0.5, 0.53), 4), "pick": 0.78},
             "levels": [{"order": " ".join(order + order[0] * 2 + "R"), "games": round(games * 0.41), "win": 0.517, "pick": 0.41},
                        {"order": " ".join(order[0] + order[2] + order[1] + order[0] * 2 + "R"), "games": round(games * 0.18), "win": 0.509, "pick": 0.18}],
             "worst": [{"champion": o, "games": R.randint(900, 4000), "win": round(R.uniform(0.44, 0.48), 4)}
                       for o in R.sample([x for x in POOL[role] if x != champ], 3)]}
        opgg._save(opgg._path("champ", champ, pos), c)
        vs = {o: {"games": R.randint(40, 150), "win": round(R.uniform(0.44, 0.56), 4)}
              for o in POOL[role] if o != champ and R.random() < 0.85}
        opgg._save(opgg._path("vs", champ, pos), vs)
        for o in faced[(champ, role)]:
            opgg._save(opgg._path("mu", champ, pos, o), {
                "opponent": o, "tip": R.choice(TIPS).format(opp=o),
                "lane_advantage": R.choice((champ, o, "EVEN")), "solo_kill_advantage": R.choice((champ, o, "EVEN")),
                "play_style": R.choice(("Farm safely and scale", "Trade aggressively", "Roam after pushing"))})


_RUNES, _STYLES, _ITEMS, _SPELLS = {}, {}, {}, {}


def _load_names():
    with open(os.path.join(DATA, "lol_content.json"), encoding="utf-8") as f:
        c = json.load(f)
    _RUNES.update(c["runes"])
    _STYLES.update(c["styles"])
    _ITEMS.update(c["items"])
    _SPELLS.update(c["spells"])
    _GOLD.update({int(k): v["gold"] for k, v in c["items"].items()})


_load_names()
