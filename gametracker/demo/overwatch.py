"""Overwatch for the demo: the career profile OverFast reads from Blizzard (role ranks, and every stat per mode, role
and hero, as a summary and in full), synced before the first session and after each one, as the plugin syncs it.
That gives the game page its rank history and a row per session, and each hero page its accuracy over time and its
own sessions. The made-up player mains support, flexes damage, fills tank, and climbs a little over the five weeks.
The game page's tips are written from the last profile.

Hero names, roles and portraits are OverFast's own list, written into the cache where the plugin reads it. Overwatch
has its own random source and fits its sessions around the other games' evenings, so their made-up data doesn't
depend on this module.
"""
import json
import os
import random
import uuid

from .common import ME, day_start

OW = "battlenet:Overwatch"
R = random.Random(41)  # not common.R (see above)
PORTRAIT = "https://d15f34w2p8l1cc.cloudfront.net/overwatch/{}.png"
GAME = 690  # seconds of a typical game
# key: name, role, share of the player's time, win rate, weapon and critical-hit accuracy (%, None for a hero without
# such shots), per 10 minutes: eliminations, deaths, final blows, solo kills, hero damage, healing, objective time (s);
# and some of the hero's own stats, per 10 minutes.
HEROES = {
    "ana": ("Ana", "support", 0.30, 0.55, 51, None, (14.1, 5.4, 3.6, 0.5, 4300, 9700, 58),
            {"enemies_slept": 2.3, "nano_boost_assists": 1.2, "biotic_grenade_kills": 0.6, "healing_amplified": 820}),
    "kiriko": ("Kiriko", "support", 0.19, 0.52, 44, 37, (15.2, 5.1, 5.3, 1.0, 5400, 8800, 49),
               {"kitsune_rush_assists": 1.5, "negative_effects_cleansed": 3.1, "suzu_saves": 0.9}),
    "baptiste": ("Baptiste", "support", 0.11, 0.50, 40, 12, (18.0, 5.7, 6.1, 0.6, 6500, 9000, 63),
                 {"immortality_field_deaths_prevented": 1.6, "amplification_matrix_assists": 2.0}),
    "lucio": ("Lúcio", "support", 0.06, 0.49, 35, None, (15.0, 5.2, 3.8, 0.4, 5000, 7200, 71),
              {"sound_barriers_provided": 2.6, "environmental_kills": 0.3}),
    "cassidy": ("Cassidy", "damage", 0.11, 0.51, 42, 21, (18.4, 6.6, 9.1, 1.5, 8800, 0, 47),
                {"deadeye_kills": 0.8, "magnetic_grenade_kills": 0.7}),
    "soldier-76": ("Soldier: 76", "damage", 0.07, 0.48, 43, 14, (20.2, 6.9, 9.4, 1.1, 9200, 900, 52),
                   {"helix_rocket_kills": 2.1, "tactical_visor_kills": 0.9}),
    "reinhardt": ("Reinhardt", "tank", 0.10, 0.53, None, None, (19.1, 7.0, 7.2, 0.7, 9000, 0, 96),
                  {"charge_kills": 0.8, "earthshatter_kills": 0.9, "fire_strike_kills": 1.6, "damage_blocked": 14100}),
    "sigma": ("Sigma", "tank", 0.06, 0.50, 36, None, (17.3, 6.2, 6.0, 0.5, 9800, 0, 88),
              {"accretion_kills": 0.9, "graviton_surge_kills": 0.6, "damage_absorbed": 4100, "damage_blocked": 9800}),
}
PORTRAITS = {  # Blizzard's portrait files, as OverFast lists them
    "ana": "985b06beae46b7ba3ca87d1512d0fc62ca7f206ceca58ef16fc44d43a1cc84ed",
    "kiriko": "408603fe037e8576078eaac5eab2fb251489ced4003b11f5f522776d43d0b83d",
    "baptiste": "d4e6f1ca45d9f88fa89260787397f141a6f007b14e5b26698883b6a17bab9680",
    "lucio": "040bb13f5123ab93faad2f95627ba184608aef4b2469a4d3003859c7087df044",
    "cassidy": "9240cd64cc8ef58df9acbf55204ab1b5d8578f743fda5931f0dbccbd75ab841b",
    "soldier-76": "c93b5f0a528c40473188f77cc2a267aee7d5b6cf5c9e104105d634b4388674e2",
    "reinhardt": "551fbe070c16fdfcc17f7f1de63af22c53e7d2f1340fc2f3172441504527bc4e",
    "sigma": "a4c032fa466c9a6d9c6974747635d7ef910027f91cd58892af0c899db565f92d",
}
DIVISIONS = ["bronze", "silver", "gold", "platinum", "diamond", "master", "grandmaster", "ultimate"]
START_RANK = {"support": 22, "damage": 19, "tank": 17}  # Diamond 4, Platinum 2, Platinum 4 (the plugin's scale)
BASE_HOURS = {"comp": 140, "qp": 45}  # played before the tracker came along


def seed(sessions, now):
    """Write the hero list, Overwatch sessions (around the other games' sessions), the career snapshots and the
    tips."""
    from .. import config, db
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    with open(os.path.join(config.CACHE_DIR, "ow_heroes.json"), "w", encoding="utf-8") as f:
        json.dump([{"key": k, "name": h[0], "role": h[1], "portrait": PORTRAIT.format(PORTRAITS[k])}
                   for k, h in HEROES.items()], f)
    config.update({"overwatch_battletag": ME})
    db.update_game(OW, notes="Support main, mostly Ana and Kiriko; Cassidy when someone else wants support. Working on "
                             "staying alive in the backline.")
    plan = _plan(sessions, now)
    db.upsert_sessions([{"uid": uuid.UUID(int=R.getrandbits(128)).hex, "game_id": OW, "start_ts": s, "end_ts": e,
                         "exe": None} for s, e, _, _ in plan])
    snaps = _snapshots(plan)
    db.ingest(snaps)
    from .coach import store_tips
    store_tips({OW: ("after your session", _tips(snaps))}, now, R)  # last: the tips are stamped with the data above


def _tips(snaps):
    """The game page's tips, from the first and last synced profile (competitive)."""
    first, last = (next(s["data"] for s in seq if s["kind"] == "ow") for seq in (snaps, snaps[::-1]))
    career = next(s["data"] for s in snaps[::-1] if s["kind"] == "ow_career")["comp"]
    heroes = last["comp"]["heroes"]
    support = sorted((k for k in heroes if HEROES[k][1] == "support"), key=lambda k: -heroes[k]["time_played"])
    rank = lambda p, role: f"{p['ranks'][role]['division'].title()} {p['ranks'][role]['tier']}"
    deaths = {k: heroes[k]["average"]["deaths"] for k in support if heroes[k]["games_played"] >= 20}
    risky = max(deaths, key=deaths.get)
    slept = career["ana"]["hero_specific"]["enemies_slept_avg_per_10_min"]
    best = max((k for k in support if heroes[k]["games_played"] >= 20), key=lambda k: heroes[k]["winrate"])
    level = lambda p: DIVISIONS.index(p["ranks"]["support"]["division"]) * 5 + 5 - p["ranks"]["support"]["tier"]
    climbed = level(last) > level(first)
    return {
        "headline": f"{rank(last, 'support')} on support, mostly {HEROES[support[0]][0]} and {HEROES[support[1]][0]}; "
                    "staying alive in the backline is the next step.",
        "tips": [
            {"title": f"Keep your tank between you and the dive on {HEROES[risky][0]}", "area": "Positioning",
             "why": f"You die {deaths[risky]:.1f} times per 10 minutes on {HEROES[risky][0]} in competitive, the most "
                    "of your support heroes.",
             "how": "Stand where a wall or your tank covers you, and move as the divers jump, not once they land.",
             "status": "ongoing", "link": ""},
            {"title": "Save Sleep Dart for whoever dives you", "area": "Abilities",
             "why": f"You sleep {slept:.1f} enemies per 10 minutes on Ana; spent on a diver, one sleep saves you or "
                    "your other support.",
             "how": "Hold it while a Winston, Tracer or Genji could reach you, and sleep the tank only when nobody can.",
             "status": "new", "link": ""},
        ],
        "strengths": [f"{HEROES[best][0]} is your best support: {heroes[best]['winrate']:.0f}% wins over "
                      f"{heroes[best]['games_played']} competitive games."]
                     + ([f"Support went from {rank(first, 'support')} to {rank(last, 'support')} over these weeks."]
                        if climbed else []),
        "cleared": [],
    }


def _plan(sessions, now):
    """[(start, end, mode, games)]: an evening now and then, after whatever else was played that day."""
    out = []
    for d in range(32, 2, -1):
        if R.random() > 0.38:
            continue
        base = day_start(d)
        busy = max((e for _, s, e in sessions if base <= s < base + 86400), default=None)
        start = busy + R.uniform(10, 30) * 60 if busy else base + R.uniform(18.5, 20) * 3600
        games = R.randint(4, 9)
        end = start + games * (GAME + 110) + R.uniform(2, 6) * 60
        if end < base + 23.75 * 3600 and end < now - 86400:
            out.append((start, end, "comp" if R.random() < 0.8 else "qp", games))
    return out


# ---------------- the career profile ----------------

def _new():
    return {"time": 0, "games": 0, "won": 0, "lost": 0, "elims": 0, "deaths": 0, "fb": 0, "solo": 0, "damage": 0,
            "healing": 0, "obj": 0, "obj_kills": 0, "fire": 0, "off": 0, "def": 0, "acc": 0, "crit": 0, "own": {},
            "best": {}}


def _play(c, key, secs, won, lost, skill):
    """Add time on a hero to its counters. `skill` above 1 is a better stretch than usual."""
    _, role, _, _, acc, crit, (e, d, fb, solo, dmg, heal, obj), own = HEROES[key]
    k, n = secs / 600, lambda: R.uniform(0.9, 1.1)
    add = {"elims": e * k * n() * skill, "deaths": d * k * n() / skill, "fb": fb * k * n() * skill,
           "solo": solo * k * n(), "damage": dmg * k * n() * skill, "healing": heal * k * n(), "obj": obj * k * n(),
           "obj_kills": e * 0.3 * k * n(), "fire": 40 * k * n() * skill,
           "off": (1.4 if role == "support" else 0.6) * k * n(), "def": (8.5 if role == "support" else 2.2) * k * n()}
    for f, v in add.items():
        c[f] += v
    c["time"] += secs
    c["games"] += won + lost
    c["won"] += won
    c["lost"] += lost
    if acc:  # accuracy is kept as a time-weighted sum; it creeps up as the player gets better
        c["acc"] += (acc + 30 * (skill - 1) + R.gauss(0, 1)) * secs
    if crit:
        c["crit"] += (crit + 20 * (skill - 1) + R.gauss(0, 1)) * secs
    for f, v in own.items():
        c["own"][f] = c["own"].get(f, 0) + v * k * n()
    game = GAME / 600 * R.uniform(1.4, 2.5)  # the best game of this stretch, as per-10 rates scaled up
    for f, v in (("eliminations", e), ("final_blows", fb), ("hero_damage_done", dmg), ("healing_done", heal),
                 ("solo_kills", solo + 1), ("objective_time", obj), ("kill_streak", e * 0.35), ("multikill", 0.25)):
        if v:
            c["best"][f] = max(c["best"].get(f, 0), round(v * game) if f != "multikill" else R.randint(2, 4))
    for f, v in own.items():
        c["best"]["own:" + f] = max(c["best"].get("own:" + f, 0), round(v * game))


def _sum(cs):
    out = _new()
    for c in cs:
        for f, v in c.items():
            if f in ("own", "best"):
                continue
            out[f] += v
        for f, v in c["best"].items():
            if not f.startswith("own:"):
                out["best"][f] = max(out["best"].get(f, 0), v)
    return out


def _summary(c):
    """A stats summary as OverFast gives it, for a hero, a role or everything."""
    t = c["time"] or 1
    total = {"eliminations": round(c["elims"]), "assists": round(c["off"] + c["def"]), "deaths": round(c["deaths"]),
             "damage": round(c["damage"]), "healing": round(c["healing"])}
    return {"games_played": c["games"], "games_won": c["won"], "games_lost": c["lost"], "time_played": round(c["time"]),
            "winrate": round(100 * c["won"] / max(1, c["games"]), 2),
            "kda": round((c["elims"] + c["off"] + c["def"]) / max(1, c["deaths"]), 2),
            "total": total, "average": {f: round(600 * v / t, 2) for f, v in total.items()}}


def _career(c, has_acc):
    """One hero's (or all heroes') career stats in OverFast's categories."""
    t = c["time"] or 1
    per10 = lambda v: round(600 * v / t, 2)
    combat = {"eliminations": c["elims"], "deaths": c["deaths"], "final_blows": c["fb"], "solo_kills": c["solo"],
              "hero_damage_done": c["damage"], "all_damage_done": c["damage"] * 1.3, "objective_time": c["obj"],
              "objective_kills": c["obj_kills"], "time_spent_on_fire": c["fire"]}
    assists = {"healing_done": c["healing"], "offensive_assists": c["off"], "defensive_assists": c["def"]}
    out = {
        "game": {"time_played": round(t), "games_played": c["games"], "games_won": c["won"], "games_lost": c["lost"],
                 "win_percentage": round(100 * c["won"] / max(1, c["games"]))},
        "combat": {f: round(v) for f, v in combat.items() if v},
        "assists": {f: round(v) for f, v in assists.items() if v},
        "average": {f"{f}_avg_per_10_min": per10(v) for f, v in {**combat, **assists}.items() if v},
        "best": {f"{f}_best" if f in ("kill_streak", "multikill") else f"{f}_most_in_game": v
                 for f, v in c["best"].items() if not f.startswith("own:")},
    }
    out["combat"]["eliminations_per_life"] = round(c["elims"] / max(1, c["deaths"]), 2)
    if has_acc[0]:
        out["combat"]["weapon_accuracy"] = round(c["acc"] / t)
    if has_acc[1]:
        out["combat"]["critical_hit_accuracy"] = round(c["crit"] / t)
    if c["own"]:
        out["hero_specific"] = {}
        for f, v in c["own"].items():
            out["hero_specific"].update({f: round(v), f"{f}_avg_per_10_min": per10(v),
                                         f"{f}_most_in_game": c["best"].get("own:" + f, 0)})
    return out


def _profile(counters, ranks):
    """(the `ow` snapshot, the `ow_career` snapshot) from {mode: {hero: counters}}."""
    summary = {"username": ME.split("#")[0], "avatar": None, "endorsement": 3, "season": None,
               "ranks": {role: _rank(v) for role, v in ranks.items()}, "profile_updated": None}
    career = {}
    for mode, heroes in counters.items():
        played = {k: c for k, c in heroes.items() if c["time"]}
        roles = {role: _sum(c for k, c in played.items() if HEROES[k][1] == role) for role in START_RANK}
        summary[mode] = {"general": _summary(_sum(played.values())),
                         "roles": {role: _summary(c) for role, c in roles.items() if c["time"]},
                         "heroes": {k: _summary(c) for k, c in played.items()}}
        everyone = _sum(played.values())
        for f, i in (("acc", 4), ("crit", 5)):  # averaged over the heroes that have such shots only
            some = _sum(c for k, c in played.items() if HEROES[k][i])
            everyone[f] = some[f] * everyone["time"] / max(1, some["time"])
        career[mode] = {"all-heroes": _career(everyone, (True, True)),
                        **{k: _career(c, HEROES[k][4:6]) for k, c in played.items()}}
    return summary, career


def _rank(v):
    v = max(1, min(40, round(v)))
    return {"division": DIVISIONS[(v - 1) // 5], "tier": 5 - (v - 1) % 5, "role_icon": None, "rank_icon": None,
            "tier_icon": None}


def _snapshots(plan):
    """The profile before the first session and after each one (once Blizzard has updated it)."""
    counters = {mode: {k: _new() for k in HEROES} for mode in BASE_HOURS}
    for mode, hours in BASE_HOURS.items():
        for k, h in HEROES.items():
            secs = hours * 3600 * h[2] * R.uniform(0.8, 1.2) * (1.4 if mode == "qp" and h[1] == "damage" else 1)
            games = round(secs / GAME)
            won = round(games * h[3] * R.uniform(0.97, 1.03))
            _play(counters[mode][k], k, secs, won, games - won, 1)
    ranks = dict(START_RANK)
    snaps = []

    def snap(ts):
        summary, career = _profile(counters, ranks)
        snaps.extend([{"game_id": OW, "kind": "ow", "ts": ts, "data": summary},
                      {"game_id": OW, "kind": "ow_career", "ts": ts, "data": career}])

    snap(plan[0][0] + 60 if plan else day_start(30))  # the sync as the first session started
    for i, (start, end, mode, games) in enumerate(plan):
        skill = 1 + 0.05 * i / max(1, len(plan) - 1)  # a little better each week
        heroes = R.choices(list(HEROES), [h[2] ** 2 for h in HEROES.values()], k=R.randint(1, 3))  # mains most
        for g in range(games):
            k = heroes[g % len(heroes)]
            won = R.random() < HEROES[k][3] + 0.8 * (skill - 1)
            _play(counters[mode][k], k, GAME * R.uniform(0.75, 1.3), int(won), int(not won), skill)
            if mode == "comp":
                ranks[HEROES[k][1]] += 0.45 if won else -0.38
        snap(end + 2700)
    return snaps
