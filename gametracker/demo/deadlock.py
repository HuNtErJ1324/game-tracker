"""Deadlock for the demo: matches in the shape of Valve's post-match record (every player's items, stats every three
minutes, deaths with both positions, objectives, everyone's position once a second), run through the plugin's own
summarizer (games/deadlock/summary.py), and a rank.

Hero, item and rank names and icons, and the map's objective positions, come from a slim copy of deadlock-api's asset
files (data/), copied into the cache where the plugin looks for them. Players play their lanes for the first ten
minutes, then group up, take fights and push; the match plays out to the result it was given.
"""
import json
import math
import os
import shutil

from .common import DL, ME, NAMES, R

DATA = os.path.join(os.path.dirname(__file__), "data")
ACCOUNT = 900_000_001  # the demo player's (made-up) Steam account id
RES = 16383
MINE = [("Seven", 5), ("Infernus", 3), ("Haze", 2)]
LANES = (1, 3, 4)       # the map's three lanes, by the numbers its objectives use
SPEED = 0.011           # map widths a second, on foot
ZIP = 0.03              # ... and on a zip line
BUILDS = {  # what the demo player buys on each hero, cheapest first within a tier
    "Seven": ["Extra Spirit", "Mystic Burst", "Extra Charge", "Extra Health", "Improved Spirit", "Mystic Vulnerability",
              "Duration Extender", "Enduring Speed", "Superior Duration", "Surge of Power", "Spirit Resilience",
              "Boundless Spirit", "Echo Shard", "Refresher"],
    "Infernus": ["Extra Spirit", "Monster Rounds", "Extra Health", "Mystic Burst", "Duration Extender",
                 "Enduring Speed", "Tesla Bullets", "Toxic Bullets", "Superior Duration", "Escalating Exposure",
                 "Spirit Burn", "Boundless Spirit"],
    "Haze": ["Rapid Rounds", "Headshot Booster", "Extra Stamina", "High-Velocity Rounds", "Swift Striker",
             "Intensifying Magazine", "Bullet Lifesteal", "Toxic Bullets", "Berserker", "Ricochet", "Lucky Shot",
             "Silencer"],
}


def _install():
    from ..config import CACHE_DIR
    os.makedirs(CACHE_DIR, exist_ok=True)
    shutil.copyfile(os.path.join(DATA, "deadlock_content.json"), os.path.join(CACHE_DIR, "deadlock_content.json"))
    from ..games.deadlock import content
    content._cache = None
    return content.load()


def seed(sessions, now):
    """(match rows, snapshots) for Deadlock."""
    from ..games.deadlock import common, summary
    static = _install()
    plan = []
    for g, s, e in sessions:
        if g != DL:
            continue
        t = s + R.uniform(2, 5) * 60
        while True:
            length = R.uniform(1560, 2280)
            if t + length > e and plan and plan[-1][0] >= s:
                break
            plan.append((t, length))
            t += length + R.uniform(3, 7) * 60
    rows, snaps = [], []
    others = [n.split("#")[0] for n in NAMES]
    for start, length in plan:
        meta, names = _match(start, length, static, others)
        m, tracks = summary.summarize(meta, ACCOUNT, static, names)
        mid = common.match_id(meta["match_id"])
        rows.append({"id": mid, "game_id": DL, "ts": m["start"], "data": m})
        snaps.append({"game_id": DL, "kind": f"dl_tracks:{meta['match_id']}", "ts": m["start"] + m["length_sec"],
                      "data": tracks})
    from ..games.deadlock import content
    name, icon = content.badge(static, 64)
    snaps.append({"game_id": DL, "kind": "dl_rank", "ts": now - 86400, "data": {"badge": 64, "name": name, "icon": icon}})
    return rows, snaps


def _lane_path(objs, lane):
    """A lane from team 0's Patron (bottom of the map) to team 1's (top), on the 0..1 minimap (y down). The
    Patrons stand inside the bases; the "core" spots deadlock-api lists sit on the map's rim."""
    keys = ["team0_titan", f"team0_tier2_{lane}", f"team0_tier1_{lane}", f"team1_tier1_{lane}", f"team1_tier2_{lane}",
            "team1_titan"]
    return [tuple(objs[k]) for k in keys if k in objs]


def _along(path, s):
    segs = [math.dist(a, b) for a, b in zip(path, path[1:])]
    d = max(0.0, min(1.0, s)) * sum(segs)
    for (a, b), L in zip(zip(path, path[1:]), segs):
        if d <= L:
            w = d / L if L else 0
            return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w)
        d -= L
    return path[-1]


def _match(start, length, static, others):
    """(Valve's post-match record, {account id: name}) for one made-up match."""
    heroes = {h["name"]: int(k) for k, h in static["heroes"].items()}
    items = {i["name"]: int(k) for k, i in static["items"].items() if i.get("type") == "upgrade"}
    by_tier = {}
    for name, iid in items.items():
        by_tier.setdefault(static["items"][str(iid)]["tier"], []).append(name)
    objs = static["map"]["objectives"]
    paths = {lane: _lane_path(objs, lane) for lane in LANES}
    mine = R.choices([h for h, _ in MINE], [w for _, w in MINE])[0]
    pool = [h for h in heroes if h != mine]
    picks = [mine] + R.sample(pool, 11)
    my_team = R.choice((0, 1))
    won = R.random() < 0.55
    win_team = my_team if won else 1 - my_team
    names = R.sample(others, 11)
    players = []
    for k in range(12):
        team = my_team if k < 6 else 1 - my_team
        players.append({"slot": k + 1, "team": team, "hero": picks[k], "account": ACCOUNT if k == 0 else 900_000_100 + R.randint(0, 99_999),
                        "name": ME.split("#")[0] if k == 0 else names[k - 1], "lane": LANES[(k % 6) // 2],
                        "spm": R.uniform(950, 1300) * (1.06 if team == win_team else 0.95)})
    # move everyone second by second; deaths happen where two enemies are closest at the scheduled moments
    T = int(length)
    kill_times = sorted(R.uniform(150, T - 15) for _ in range(int(length / 60 * R.uniform(1.4, 1.9))))
    pos = {p["slot"]: [] for p in players}
    hp = {p["slot"]: [] for p in players}
    here = {}
    goal = {}
    dead_until = {p["slot"]: 0 for p in players}
    deaths = {p["slot"]: [] for p in players}
    counts = {p["slot"]: {"k": 0, "d": 0, "a": 0} for p in players}
    k_i = 0
    base = {0: tuple(objs["team0_titan"]), 1: tuple(objs["team1_titan"])}

    def lane_front(p, t):
        s = 0.5 + (-0.03 if p["team"] == 0 else 0.03) + 0.04 * math.sin(t / 37 + p["slot"])  # each side's half
        s += 0.06 * (1 if win_team == 0 else -1) * min(1, t / 1500)  # the winners push the front forward
        return _along(paths[p["lane"]], s)

    group = {0: None, 1: None}
    for t in range(T + 1):
        if t % 90 == 0 and t >= 600:
            spots = [_along(paths[R.choice(LANES)], R.uniform(0.35, 0.65)), (0.47, 0.46),
                     (R.uniform(0.25, 0.7), R.uniform(0.3, 0.6))]
            shared = R.choice(spots)
            for team in (0, 1):
                group[team] = shared if R.random() < 0.6 else R.choice(spots)
        for p in players:
            sl = p["slot"]
            if t < dead_until[sl]:
                pos[sl].append(here.get(sl, base[p["team"]]))
                hp[sl].append(0)
                continue
            if sl not in here or (deaths[sl] and t == dead_until[sl]):
                here[sl] = base[p["team"]]
            if t < 600 or group[p["team"]] is None:
                want = lane_front(p, t)
            else:
                g = group[p["team"]]
                want = (g[0] + 0.03 * math.sin(sl * 1.7 + t / 23), g[1] + 0.03 * math.cos(sl * 2.3 + t / 29))
            x, y = here[sl]
            d = math.dist((x, y), want)
            step = ZIP if d > 0.15 else SPEED
            if d > step:
                x, y = x + (want[0] - x) / d * step, y + (want[1] - y) / d * step
            else:
                x, y = want
            here[sl] = (min(0.999, max(0.001, x)), min(0.999, max(0.001, y)))
            pos[sl].append(here[sl])
            hp[sl].append(R.randint(55, 100) if t > 60 else 100)
        while k_i < len(kill_times) and kill_times[k_i] <= t:
            k_i += 1
            alive = [p for p in players if dead_until[p["slot"]] <= t]
            pairs = [(math.dist(here[a["slot"]], here[b["slot"]]), a, b) for a in alive for b in alive
                     if a["team"] != b["team"]]
            if not pairs:
                continue
            pairs.sort(key=lambda x: x[0])
            dist, a, b = R.choice(pairs[:3])
            if dist > 0.2:
                continue  # nobody close enough to fight
            loser_team = R.choices((a["team"], b["team"]), [0.6 if a["team"] != win_team else 0.4,
                                                            0.6 if b["team"] != win_team else 0.4])[0]
            victim, killer = (a, b) if a["team"] == loser_team else (b, a)
            vs, ks = victim["slot"], killer["slot"]
            dur = round(min(60, 8 + t / 60 * 1.3))
            deaths[vs].append({"game_time_s": t, "killer_player_slot": ks, "death_duration_s": dur,
                               "death_pos": _world(here[vs]), "killer_pos": _world(here[ks])})
            dead_until[vs] = t + dur
            counts[vs]["d"] += 1
            counts[ks]["k"] += 1
            for q in alive:
                if q["team"] == killer["team"] and q is not killer and math.dist(here[q["slot"]], here[ks]) < 0.12:
                    counts[q["slot"]]["a"] += 1
    # what everyone bought, and their numbers every three minutes
    out_players = []
    radius = static["map"]["radius"]
    for p in players:
        sl = p["slot"]
        souls = lambda t: round(p["spm"] * t / 60 * (0.55 + 0.45 * min(1, t / 1200)) + counts[sl]["k"] * 180 * t / T)
        build = BUILDS.get(p["hero"]) if sl == 1 else None
        if build:  # the same first four every match, then most of the rest, depending on the game
            build = build[:4] + [name for name in build[4:] if R.random() < 0.7]
        else:
            build = [R.choice(by_tier[1]) for _ in range(4)] + [R.choice(by_tier[2]) for _ in range(4)] + \
                    [R.choice(by_tier[3]) for _ in range(3)] + [R.choice(by_tier[4]) for _ in range(2)]
            build = list(dict.fromkeys(build))
        bought, spent = [], 0
        t = 30
        for name in build:
            cost = static["items"][str(items[name])]["cost"] or 800
            while t < T and souls(t) - spent < cost:
                t += 15
            if t >= T:
                break
            bought.append({"item_id": items[name], "game_time_s": t, "sold_time_s": 0})
            spent += cost
            t += R.randint(20, 90)
        if len(bought) > 12:
            for b in bought[:len(bought) - 12]:
                b["sold_time_s"] = min(T - 30, bought[-1]["game_time_s"])
        if sl == 1:  # your abilities: each unlocked, then upgraded
            names_ = ABILITIES.get(p["hero"], [])
            abil = sorted((int(k) for k, i in static["items"].items() if i.get("type") == "ability" and i["name"] in names_),
                          key=lambda k: names_.index(static["items"][str(k)]["name"]))
            times = [0, 70, 150, 330] + sorted(R.uniform(400, T - 60) for _ in range(8))
            order = [0, 1, 2, 3] + [R.choice([0, 1, 2, 3]) for _ in range(8)]
            for at, k in zip(times, order):
                if k < len(abil):
                    bought.append({"item_id": abil[k], "game_time_s": int(at), "sold_time_s": 0})
        stats = []
        dmg_rate = R.uniform(700, 1100) * (1.1 if sl == 1 else 1)
        for ts in list(range(180, T, 180)) + [T]:
            kills_so_far = sum(1 for q in players for d in deaths[q["slot"]] if d["killer_player_slot"] == sl and d["game_time_s"] <= ts)
            deaths_so_far = sum(1 for d in deaths[sl] if d["game_time_s"] <= ts)
            hit = round(ts * R.uniform(1.2, 2.0))
            stats.append({"time_stamp_s": ts, "net_worth": souls(ts), "kills": kills_so_far, "deaths": deaths_so_far,
                          "player_damage": round(dmg_rate * ts / 60), "boss_damage": round(ts * R.uniform(5, 15)),
                          "player_healing": round(ts * R.uniform(1, 6)), "player_damage_taken": round(dmg_rate * 0.9 * ts / 60),
                          "shots_hit": hit, "shots_missed": round(hit * R.uniform(1.2, 2.2)),
                          "hero_bullets_hit": round(hit * 0.4), "hero_bullets_hit_crit": round(hit * 0.4 * R.uniform(0.1, 0.25))})
        xs = [round(x * RES) for x, _ in pos[sl]]
        ys = [round((1 - y) * RES) for _, y in pos[sl]]
        out_players.append({
            "account_id": p["account"], "player_slot": sl, "team": p["team"], "hero_id": heroes[p["hero"]],
            "kills": counts[sl]["k"], "deaths": counts[sl]["d"], "assists": counts[sl]["a"], "net_worth": souls(T),
            "last_hits": round(T / 60 * R.uniform(6, 10)), "denies": R.randint(3, 25), "level": min(32, 10 + int(T / 120)),
            "items": bought, "stats": stats, "death_details": deaths[sl],
            "_path": {"player_slot": sl, "x_min": -radius, "x_max": radius, "y_min": -radius, "y_max": radius,
                      "x_pos": xs, "y_pos": ys, "health": hp[sl]}})
    objectives = []
    loser = 1 - win_team
    for team in (0, 1):
        share = 1.0 if team == loser else 0.45
        for lane in LANES:
            if R.random() < share:
                t1 = R.uniform(600, 1100)
                objectives.append({"team_objective_id": lane, "team": team, "destroyed_time_s": round(t1)})
                if team == loser and R.random() < 0.85:
                    objectives.append({"team_objective_id": lane + 4, "team": team,
                                       "destroyed_time_s": round(min(T - 200, t1 + R.uniform(400, 800)))})
    for oid in (lane + 11 for lane in LANES[:2]):
        objectives.append({"team_objective_id": oid, "team": loser, "destroyed_time_s": T - R.randint(120, 200)})
    objectives += [{"team_objective_id": 10, "team": loser, "destroyed_time_s": T - 90},
                   {"team_objective_id": 11, "team": loser, "destroyed_time_s": T - 70},
                   {"team_objective_id": 9, "team": loser, "destroyed_time_s": T - 30},
                   {"team_objective_id": 0, "team": loser, "destroyed_time_s": T}]
    meta = {
        "match_id": R.randint(41_000_000, 44_000_000), "start_time": int(start), "duration_s": T,
        "game_mode": 1, "match_mode": R.choice((4, 4, 1)), "winning_team": win_team,
        "average_badge_team0": R.choice((62, 63, 64, 65)), "average_badge_team1": R.choice((62, 63, 64, 65)),
        "players": [{k: v for k, v in p.items() if k != "_path"} for p in out_players],
        "match_paths": {"x_resolution": RES, "y_resolution": RES, "paths": [p["_path"] for p in out_players]},
        "objectives": objectives,
        "mid_boss": [{"destroyed_time_s": round(T * R.uniform(0.6, 0.8)), "team_claimed": win_team if R.random() < 0.7 else loser}]
                    if T > 1500 else [],
    }
    return meta, {p["account"]: p["name"] for p in players}


def _world(xy, radius=10752):
    """0..1 on the minimap (y down) -> world units, as the match record has them."""
    return {"x": round(xy[0] * 2 * radius - radius), "y": round(radius - xy[1] * 2 * radius)}


# The demo player's heroes' abilities in slot order (the slim content has only theirs).
ABILITIES = {"Seven": ["Lightning Ball", "Static Charge", "Power Surge", "Storm Cloud"],
             "Infernus": ["Napalm", "Flame Dash", "Afterburn", "Concussive Combustion"],
             "Haze": ["Sleep Dagger", "Smoke Bomb", "Fixation", "Bullet Dance"]}
