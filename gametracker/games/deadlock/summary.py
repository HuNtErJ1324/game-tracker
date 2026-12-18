"""Valve's post-match record -> the stored Deadlock match, plus everyone's movement for the match replay.

The record (CMsgMatchMetaDataContents) has all twelve players' totals, items with purchase times, a stats snapshot
every three minutes, every death with both positions, objectives, and each player's position and health once a
second. The stored match keeps what the pages and the coach read; the movement goes into its own record
(`tracks`) because it is large and only the match page plays it.
"""
import base64
import statistics
import struct

from . import content
from .common import MATCH_VERSION, TEAMS, queue_name, rel

OBJECTIVES = {0: "Patron, final phase", 9: "Patron", 10: "Shrine", 11: "Shrine",
              **{i: "Guardian" for i in range(1, 5)}, **{i: "Walker" for i in range(5, 9)},
              **{i: "Base Guardians" for i in range(12, 16)}}
TRACK_STEP = 2      # seconds between stored positions
FIGHT_GAP = 15      # deaths this close in time (and place) are one fight
FIGHT_SPAN = 0.2    # ... and within this much of the map
NEAR = 0.1          # "nearby": within a tenth of the map (about 2,000 units)


def _positions(path, res, radius):
    """One player's track as [(x, y, health)] per second, x and y 0..1 on the minimap."""
    sx, sy = (path["x_max"] - path["x_min"]) / res, (path["y_max"] - path["y_min"]) / res
    return [(*rel(path["x_min"] + x * sx, path["y_min"] + y * sy, radius), h)
            for x, y, h in zip(path["x_pos"], path["y_pos"], path["health"])]


def _near(a, b, limit=NEAR):
    return abs(a[0] - b[0]) <= limit and abs(a[1] - b[1]) <= limit


def _fights(deaths):
    """Group deaths (dicts with t, x, y) that happen close together in time and place."""
    groups = []
    for d in sorted(deaths, key=lambda d: d["t"]):
        for g in reversed(groups):
            if d["t"] - g[-1]["t"] > FIGHT_GAP:
                continue
            cx, cy = sum(k["x"] for k in g) / len(g), sum(k["y"] for k in g) / len(g)
            if _near((d["x"], d["y"]), (cx, cy), FIGHT_SPAN):
                g.append(d)
                break
        else:
            groups.append([d])
    return groups


def summarize(m, account_id, static, names=None):
    """(match, tracks) for the account's player, or None when the account didn't play in this match."""
    players = m.get("players") or []
    me = next((p for p in players if p.get("account_id") == account_id), None)
    if not me:
        return None
    names = names or {}
    heroes, items, mp = static["heroes"], static["items"], static["map"]
    radius = mp["radius"]
    by_slot = {p["player_slot"]: p for p in players}
    my_team = me.get("team")
    side = lambda p: "ally" if p.get("team") == my_team else "enemy"
    hero = lambda p: heroes.get(str(p.get("hero_id")), {})
    hero_name = lambda p: hero(p).get("name") or f"Hero {p.get('hero_id')}"
    length = m.get("duration_s") or 0

    paths = m.get("match_paths") or {}
    res = paths.get("x_resolution") or 16383
    pos = {p["player_slot"]: _positions(p, res, radius) for p in paths.get("paths") or []}

    def at(slot, t):
        """(x, y) of a living player at second t, or None."""
        track = pos.get(slot) or []
        if 0 <= t < len(track) and track[t][2] > 0:
            return track[t][:2]
        return None

    # A side's progress up the map: 0 at its own Patron, 1 at the enemy's.
    base_y = {t: (mp["objectives"].get(f"team{t}_core") or [None, 0.92 if t == 0 else 0.0])[1] for t in (0, 1)}

    def zone(y, team=my_team):
        own, other = base_y.get(team, 0.5), base_y.get(1 - team if team in (0, 1) else 0, 0.5)
        p = (y - own) / ((other - own) or 1)
        return "your side" if p < 0.4 else "their side" if p > 0.6 else "the middle"

    def where(x, y):
        lane = content.lane_at(static, x)
        return f"{lane} lane, {zone(y)}" if lane else zone(y)

    def lane_of(p):
        xs = [xy[0] for t in range(60, 240, 5) if (xy := at(p["player_slot"], t))]
        return content.lane_at(static, statistics.median(xs)) if xs else None

    # ---------------- every death in the match ----------------
    all_deaths = []
    for p in players:
        for d in p.get("death_details") or []:
            dp, kp = d.get("death_pos") or {}, d.get("killer_pos") or {}
            x, y = rel(dp.get("x", 0), dp.get("y", 0), radius)
            killer = by_slot.get(d.get("killer_player_slot"))
            e = {"t": d.get("game_time_s", 0), "victim": p["player_slot"], "killer": killer["player_slot"] if killer else None,
                 "x": x, "y": y, "dur": d.get("death_duration_s")}
            if kp:
                e["kx"], e["ky"] = rel(kp.get("x", 0), kp.get("y", 0), radius)
            all_deaths.append(e)
    all_deaths.sort(key=lambda d: d["t"])

    fights = []
    fight_of = {}  # id(death) -> index in fights
    for g in _fights(all_deaths):
        if len(g) < 3:
            continue
        cx, cy = sum(d["x"] for d in g) / len(g), sum(d["y"] for d in g) / len(g)
        ally = sum(1 for d in g if by_slot[d["victim"]].get("team") == my_team)
        t0, t1 = g[0]["t"], g[-1]["t"]
        my_slot = me["player_slot"]
        there = any(_near(xy, (cx, cy), 0.15) for t in range(max(0, t0 - 5), t1 + 1) if (xy := at(my_slot, t)))
        for d in g:
            fight_of[id(d)] = len(fights)
        fights.append({"t0": t0, "t1": t1, "x": round(cx, 4), "y": round(cy, 4), "where": where(cx, cy),
                       "ally_deaths": ally, "enemy_deaths": len(g) - ally,
                       "you": {"kills": sum(1 for d in g if d["killer"] == my_slot),
                               "died": any(d["victim"] == my_slot for d in g),
                               "there": there or any(my_slot in (d["victim"], d["killer"]) for d in g)}})

    def crowd(d, slot):
        """Living allies and enemies near a death, two seconds before it (not counting the player who died)."""
        spot, t = (d["x"], d["y"]), max(0, d["t"] - 2)
        team = by_slot[slot].get("team")
        near = [q for q in players if q["player_slot"] != slot and (xy := at(q["player_slot"], t)) and _near(xy, spot)]
        return sum(1 for q in near if q.get("team") == team), sum(1 for q in near if q.get("team") != team)

    deaths, kills = [], []
    for d in all_deaths:
        if d["victim"] == me["player_slot"]:
            killer = by_slot.get(d["killer"])
            allies, enemies = crowd(d, me["player_slot"])
            deaths.append({"t": d["t"], "by": hero_name(killer) if killer else "the environment",
                           "by_icon": hero(killer).get("icon") if killer else None,
                           "x": d["x"], "y": d["y"], "kx": d.get("kx"), "ky": d.get("ky"), "respawn": d.get("dur"),
                           "where": where(d["x"], d["y"]), "allies": allies, "enemies": enemies,
                           "fight": fight_of.get(id(d))})
        elif d["killer"] == me["player_slot"]:
            v = by_slot[d["victim"]]
            kills.append({"t": d["t"], "victim": hero_name(v), "victim_icon": hero(v).get("icon"),
                          "x": d.get("kx", d["x"]), "y": d.get("ky", d["y"]), "vx": d["x"], "vy": d["y"],
                          "where": where(d["x"], d["y"]), "fight": fight_of.get(id(d))})

    # ---------------- your build ----------------
    build, abilities, ability_n = [], [], {}
    for it in sorted(me.get("items") or [], key=lambda i: i.get("game_time_s", 0)):
        info = items.get(str(it.get("item_id")))
        if not info:
            continue
        if info.get("type") == "upgrade":
            build.append({"t": it.get("game_time_s", 0), "name": info["name"], "icon": info.get("icon"),
                          "tier": info.get("tier"), "slot": info.get("slot"), "cost": info.get("cost"),
                          "sold": it.get("sold_time_s") or None})
        elif info.get("type") == "ability":
            ability_n[info["name"]] = ability_n.get(info["name"], 0) + 1
            abilities.append({"t": it.get("game_time_s", 0), "name": info["name"], "icon": info.get("icon"),
                              "n": ability_n[info["name"]]})  # n = 1 unlocks it, 2-4 are its upgrades

    def final_items(p):
        out = []
        for it in sorted(p.get("items") or [], key=lambda i: i.get("game_time_s", 0)):
            info = items.get(str(it.get("item_id")))
            if info and info.get("type") == "upgrade" and not it.get("sold_time_s"):
                out.append({"name": info["name"], "icon": info.get("icon"), "tier": info.get("tier"), "slot": info.get("slot")})
        return out

    # ---------------- totals ----------------
    def last(p):
        return (p.get("stats") or [{}])[-1]

    def line(p):
        s = last(p)
        return {"slot": p["player_slot"], "me": p is me, "team": side(p), "name": names.get(p.get("account_id")),
                "hero": hero_name(p), "hero_id": p.get("hero_id"), "hero_icon": hero(p).get("icon"), "mm_icon": hero(p).get("mm"),
                "kills": p.get("kills", 0), "deaths": p.get("deaths", 0), "assists": p.get("assists", 0),
                "souls": p.get("net_worth", 0), "last_hits": p.get("last_hits", 0), "denies": p.get("denies", 0),
                "level": p.get("level"), "player_damage": s.get("player_damage", 0), "obj_damage": s.get("boss_damage", 0),
                "healing": s.get("player_healing", 0), "taken": s.get("player_damage_taken", 0),
                "lane": lane_of(p), "items": final_items(p)}

    scoreboard = sorted((line(p) for p in players), key=lambda l: (l["team"] != "ally", -l["souls"]))
    mine = next(l for l in scoreboard if l["me"])
    s = last(me)
    shots = s.get("shots_hit", 0) + s.get("shots_missed", 0)
    minutes = max(1, length) / 60

    ticks = [x.get("time_stamp_s", 0) for x in me.get("stats") or []]
    team_souls = lambda t, i: sum((q.get("stats") or [])[i].get("net_worth", 0) for q in players
                                  if side(q) == t and i < len(q.get("stats") or []))
    timeline = {"t": ticks,
                "souls": [x.get("net_worth", 0) for x in me.get("stats") or []],
                "kills": [x.get("kills", 0) for x in me.get("stats") or []],
                "deaths": [x.get("deaths", 0) for x in me.get("stats") or []],
                "damage": [x.get("player_damage", 0) for x in me.get("stats") or []],
                "ally": [team_souls("ally", i) for i in range(len(ticks))],
                "enemy": [team_souls("enemy", i) for i in range(len(ticks))]}

    objectives = []
    for o in m.get("objectives") or []:
        t = o.get("destroyed_time_s") or 0
        if not t:
            continue
        oid, team = o.get("team_objective_id"), o.get("team")
        lane_n = oid if 1 <= oid <= 4 else oid - 4 if 5 <= oid <= 8 else oid - 11 if 12 <= oid <= 15 else None
        tier = "tier1" if 1 <= oid <= 4 else "tier2" if lane_n else None
        # Both of the Patron's phases (9, then 0) are marked where the Patron stands: deadlock-api's "core" spots are
        # off the minimap's drawn area (one on its top edge).
        key = f"team{team}_{tier}_{lane_n}" if tier else f"team{team}_titan" if oid in (0, 9) else None
        xy = mp["objectives"].get(key) or [None, None]
        lane = content.lane_at(static, xy[0]) if xy[0] is not None and lane_n else None
        if 12 <= oid <= 15:
            xy = [None, None]  # the map data has no spot for Base Guardians: the Walker's only named their lane
        objectives.append({"t": t, "lost": team == my_team,  # lost = it was your team's
                           "name": OBJECTIVES.get(oid, f"Objective {oid}"), "lane": lane, "x": xy[0], "y": xy[1]})
    objectives.sort(key=lambda o: o["t"])
    mid_boss = [{"t": b.get("destroyed_time_s", 0), "yours": b.get("team_claimed") == my_team} for b in m.get("mid_boss") or []]

    badges = {t: content.badge(static, m.get(f"average_badge_team{n}")) for n, t in
              ((my_team, "ally"), (1 - my_team if my_team in (0, 1) else 0, "enemy"))}
    won = m.get("winning_team") == my_team
    match = {
        "v": MATCH_VERSION, "match_id": m.get("match_id"), "start": m.get("start_time"), "length_sec": length,
        "queue": queue_name(m.get("game_mode"), m.get("match_mode")), "won": won,
        "side": TEAMS.get(my_team, "?"), "hero": mine["hero"], "hero_icon": mine["hero_icon"], "lane": mine["lane"],
        "kills": mine["kills"], "deaths": mine["deaths"], "assists": mine["assists"],
        "souls": mine["souls"], "spm": round(mine["souls"] / minutes), "last_hits": mine["last_hits"], "denies": mine["denies"],
        "level": mine["level"], "player_damage": mine["player_damage"], "obj_damage": mine["obj_damage"],
        "healing": mine["healing"], "taken": mine["taken"],
        "accuracy": round(100 * s.get("shots_hit", 0) / shots) if shots else None,
        "crit_pct": round(100 * s.get("hero_bullets_hit_crit", 0) / s["hero_bullets_hit"]) if s.get("hero_bullets_hit") else None,
        "ally_souls": sum(l["souls"] for l in scoreboard if l["team"] == "ally"),
        "enemy_souls": sum(l["souls"] for l in scoreboard if l["team"] == "enemy"),
        "ally_rank": badges["ally"][0], "enemy_rank": badges["enemy"][0],
        "ally_rank_icon": badges["ally"][1], "enemy_rank_icon": badges["enemy"][1],
        "map_icon": mp.get("image"), "build": build, "abilities": abilities, "timeline": timeline,
        "deaths_at": deaths, "kills_at": kills, "fights": fights, "objectives": objectives, "mid_boss": mid_boss,
        "scoreboard": scoreboard,
    }
    return match, _tracks(pos, all_deaths, length)


def _tracks(pos, all_deaths, length):
    """Everyone's movement, packed: per player a base64 string of (x, y, health) every TRACK_STEP seconds, x and y
    as 16-bit fractions of the map and health 0..100 (0 = dead)."""
    n = min((len(v) for v in pos.values()), default=0)
    n = min(n, length + 1) if length else n
    packed = {}
    for slot, track in pos.items():
        buf = bytearray()
        for x, y, h in track[:n:TRACK_STEP]:
            buf += struct.pack("<HHB", min(65535, max(0, round(x * 65535))), min(65535, max(0, round(y * 65535))),
                               min(100, max(0, h)))
        packed[str(slot)] = base64.b64encode(bytes(buf)).decode()
    return {"step": TRACK_STEP, "players": packed,
            "kills": [[d["t"], d["killer"], d["victim"]] for d in all_deaths]}
