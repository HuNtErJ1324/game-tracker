"""The League client's record of a match (and its timeline, and the live log when the tracker was running) -> the
stored match, plus everyone's positions for the match page.

The match record has all ten players' totals, final items, runes and spells. The timeline adds a frame every minute
(everyone's position, gold, XP, CS and level) and the kills (where, who helped), towers, inhibitors and epic monsters
in between. Purchases and skill points come from the live log, so only matches played while the tracker ran have
them. Positions are only known at those instants. The stored match keeps what the pages and the coach read, and
the positions go into their own record (`tracks`) for the match page. A replay you downloaded adds Riot's own roles,
everyone's death timers and level-up times, and the end-of-game fields the client's record leaves out (replay.py).
"""
import itertools
from collections import Counter

from . import content
from .common import (MAPS, MATCH_VERSION, ROLE_NAMES, ROLES, SIDES, lane_of, mmss, norm, queue_name, rel, where,
                     where_uv)

FIGHT_GAP = 15      # kills this close in time ...
FIGHT_SPAN = 0.15   # ... and within this much of the map are one fight
NEAR = 0.12         # an ally "in the fight": took part in a kill this close to a death, within FIGHT_GAP seconds
BANKED_GOLD = 1500  # alive with at least this much unspent gold counts as holding a back too long
SMITE = 11
SUPPORT_ITEMS = {3865, 3866, 3867, 3869, 3870, 3871, 3876, 3877}  # World Atlas and what it upgrades into

DRAGONS = {"FIRE_DRAGON": "Infernal Drake", "WATER_DRAGON": "Ocean Drake", "AIR_DRAGON": "Cloud Drake",
           "EARTH_DRAGON": "Mountain Drake", "HEXTECH_DRAGON": "Hextech Drake", "CHEMTECH_DRAGON": "Chemtech Drake",
           "ELDER_DRAGON": "Elder Dragon"}
MONSTERS = {"BARON_NASHOR": ("baron", "Baron Nashor"), "RIFTHERALD": ("herald", "Rift Herald"),
            "HORDE": ("grubs", "Voidgrub"), "ATAKHAN": ("atakhan", "Atakhan")}
TOWERS = {"OUTER_TURRET": "Outer tower", "INNER_TURRET": "Inner tower", "BASE_TURRET": "Inhibitor tower",
          "NEXUS_TURRET": "Nexus tower"}
LANES = {"TOP_LANE": "top", "MID_LANE": "mid", "BOT_LANE": "bot"}


def _player_name(ident):
    p = ident or {}
    if p.get("gameName"):
        return f"{p['gameName']}#{p.get('tagLine') or ''}"
    return p.get("summonerName") or None


def _frames(tl):
    """[(t seconds, {participant id: frame})] from a timeline, whichever way the client keys the frames."""
    out = []
    for f in (tl or {}).get("frames") or []:
        pf = f.get("participantFrames") or {}
        rows = pf.values() if isinstance(pf, dict) else pf
        out.append((round((f.get("timestamp") or 0) / 1000), {int(r.get("participantId") or k): r for k, r in
                                                               zip(pf.keys() if isinstance(pf, dict) else itertools.count(1), rows)}))
    return out


def _events(tl):
    for f in (tl or {}).get("frames") or []:
        yield from f.get("events") or []


def _cs(fr):
    return (fr.get("minionsKilled") or 0) + (fr.get("jungleMinionsKilled") or 0)


# ---------------- roles ----------------

def _explicit_role(p):
    st = p.get("stats") or {}
    for v in (p.get("teamPosition"), st.get("teamPosition"), p.get("individualPosition"), st.get("individualPosition")):
        if v in ROLES:
            return v
    return None


def _v4_role(p):
    tl = p.get("timeline") or {}
    lane, role = tl.get("lane"), tl.get("role")
    if lane == "JUNGLE":
        return "JUNGLE"
    if lane == "TOP":
        return "TOP"
    if lane in ("MIDDLE", "MID"):
        return "MIDDLE"
    if lane in ("BOTTOM", "BOT"):
        return "UTILITY" if role == "DUO_SUPPORT" else "BOTTOM"
    return None


def infer_roles(parts, frames, hints=None):
    """{participant id: TOP | JUNGLE | MIDDLE | BOTTOM | UTILITY} for a 5v5 Summoner's Rift match. Each team gets one
    of each: the assignment that best fits where they spent minutes 2 to 10, who took Smite, who farmed, what the
    client's match record says, and `hints` ({participant id: role} from champion select, when the live log has it)."""
    roles = {}
    for team in (100, 200):
        ps = [p for p in parts if p.get("teamId") == team]
        if len(ps) != 5:
            continue
        score = {}
        minions = sorted(ps, key=lambda p: (p.get("stats") or {}).get("totalMinionsKilled") or 0)
        for p in ps:
            pid, st = p["participantId"], p.get("stats") or {}
            votes = Counter(lane_of((fr.get(pid) or {}).get("position")) for t, fr in frames if 90 <= t <= 600)
            n = max(1, sum(votes.values()))
            s = {"TOP": votes["top"] / n, "MIDDLE": votes["mid"] / n, "JUNGLE": votes["jungle"] / n,
                 "BOTTOM": votes["bot"] / n, "UTILITY": votes["bot"] / n}
            if SMITE in (p.get("spell1Id"), p.get("spell2Id")):
                s["JUNGLE"] += 3
            if (st.get("neutralMinionsKilled") or 0) > 3 * max(1, st.get("totalMinionsKilled") or 0):
                s["JUNGLE"] += 1
            items = {st.get(f"item{i}") for i in range(7)}
            if items & SUPPORT_ITEMS or p is minions[0]:
                s["UTILITY"] += 1.5 if items & SUPPORT_ITEMS else 0.5
            if p is minions[-1] or p is minions[-2]:
                s["BOTTOM"] += 0.3
            for guess, w in (((hints or {}).get(pid), 5), (_explicit_role(p), 5), (_v4_role(p), 0.5)):
                if guess:
                    s[guess] += w
            score[pid] = s
        pids = list(score)
        best = max(itertools.permutations(ROLES), key=lambda perm: sum(score[pid][r] for pid, r in zip(pids, perm)))
        roles.update(zip(pids, best))
    return roles


# ---------------- the match ----------------

MORE_STATS = {  # the client's per-player stat -> its name on a scoreboard line (beyond the columns the page shows)
    "physicalDamageDealtToChampions": "physical_damage", "magicDamageDealtToChampions": "magic_damage",
    "trueDamageDealtToChampions": "true_damage", "physicalDamageTaken": "physical_taken",
    "magicalDamageTaken": "magic_taken", "trueDamageTaken": "true_taken", "damageDealtToTurrets": "turret_damage",
    "turretKills": "turrets", "inhibitorKills": "inhibitors", "goldSpent": "gold_spent",
    "largestCriticalStrike": "largest_crit", "longestTimeSpentLiving": "longest_life",
    "largestKillingSpree": "spree", "largestMultiKill": "largest_multikill", "totalUnitsHealed": "units_healed",
    "totalTimeCrowdControlDealt": "cc_total",
}  # (the client's own/enemy jungle split is always 0: a replay has the real one)


def _more_stats(s):
    """Everything else the client's record has about one player: damage by type, towers, gold spent, streaks, firsts."""
    out = {name: s[key] for key, name in MORE_STATS.items() if isinstance(s.get(key), (int, float))}
    out["multikills"] = {k: s[f] for k, f in (("double", "doubleKills"), ("triple", "tripleKills"), ("quadra", "quadraKills"),
                                              ("penta", "pentaKills")) if s.get(f)}
    out["firsts"] = [k for k, f in (("first blood", "firstBloodKill"), ("first blood assist", "firstBloodAssist"),
                                    ("first tower", "firstTowerKill"), ("first tower assist", "firstTowerAssist"),
                                    ("first inhibitor", "firstInhibitorKill"), ("first inhibitor assist", "firstInhibitorAssist"))
                     if s.get(f)]
    return out


def summarize(g, tl, puuid, static, live=None, lp_change=None, replay=None):
    """(match, tracks) for the player with this puuid, or None when they aren't in the match. tracks is None for
    matches without a timeline. replay: what a downloaded replay adds (replay.read), or None."""
    parts = g.get("participants") or []
    idents = {i.get("participantId"): i.get("player") or {} for i in g.get("participantIdentities") or []}
    me_pid = next((pid for pid, pl in idents.items() if pl.get("puuid") == puuid), None)
    by_pid = {p["participantId"]: p for p in parts if p.get("participantId") is not None}
    if me_pid not in by_pid:
        return None
    me = by_pid[me_pid]
    st = me.get("stats") or {}
    mode, map_id = (g.get("gameMode") or "").upper(), g.get("mapId")
    arena = mode == "CHERRY"
    my_team = me.get("teamId")
    length = g.get("gameDuration") or 0
    if length > 20000:  # milliseconds (some records)
        length //= 1000
    minutes = max(1, length) / 60
    if arena:
        tl = None  # Arena's rounds are fought on small maps of their own: the Rift's geometry doesn't apply
    frames = _frames(tl)
    sr = map_id == 11 and len(parts) == 10
    roles = infer_roles(parts, frames, _live_roles(live, idents, by_pid)) if sr else {}
    riot_roles = _replay_roles(replay, parts) if sr else {}
    roles.update(riot_roles)
    side = lambda p: "ally" if p.get("teamId") == my_team else "enemy"
    if arena:
        side = lambda p: "ally" if (p.get("stats") or {}).get("playerSubteamId") == st.get("playerSubteamId") else "enemy"
    champ = lambda p: content.champion(static, p.get("championId"))
    cname = lambda pid: champ(by_pid[pid])["name"] if pid in by_pid else None
    team_kills = sum((p.get("stats") or {}).get("kills") or 0 for p in parts if side(p) == "ally")
    opp = next((pid for pid, r in roles.items() if r == roles.get(me_pid) and by_pid[pid].get("teamId") != my_team), None)

    def item_list(s, slots=range(6)):
        out = []
        for i in slots:
            iid = s.get(f"item{i}")
            if iid:
                it = content.item(static, iid)
                out.append({"id": iid, "name": it["name"], "icon": it["icon"], "kind": it["kind"]})
        return out

    def keystone(s):
        r = content.rune(static, s.get("perk0"))
        sub = content.rune(static, s.get("perkSubStyle"))
        return ({"name": r["name"], "icon": r["icon"]} if r else None), ({"name": sub["name"], "icon": sub["icon"]} if sub else None)

    def line(p):
        s, pid = p.get("stats") or {}, p["participantId"]
        c = champ(p)
        ks, sec = keystone(s)
        tk = sum((q.get("stats") or {}).get("kills") or 0 for q in parts if side(q) == side(p))
        td = sum((q.get("stats") or {}).get("totalDamageDealtToChampions") or 0 for q in parts if side(q) == side(p))
        out = {"pid": pid, "me": pid == me_pid, "team": side(p), "side": SIDES.get(p.get("teamId")),
               "name": _player_name(idents.get(pid)), "champion": c["name"], "champion_icon": c["icon"],
               "role": roles.get(pid), "level": s.get("champLevel"),
               "kills": s.get("kills") or 0, "deaths": s.get("deaths") or 0, "assists": s.get("assists") or 0,
               "cs": (s.get("totalMinionsKilled") or 0) + (s.get("neutralMinionsKilled") or 0),
               "gold": s.get("goldEarned") or 0, "damage": s.get("totalDamageDealtToChampions") or 0,
               "taken": s.get("totalDamageTaken") or 0, "mitigated": s.get("damageSelfMitigated") or 0,
               "healing": s.get("totalHeal") or 0, "obj_damage": s.get("damageDealtToObjectives") or 0,
               "vision": s.get("visionScore") or 0, "wards": s.get("wardsPlaced") or 0,
               "wards_killed": s.get("wardsKilled") or 0, "control_wards": s.get("visionWardsBoughtInGame") or 0,
               "cc": s.get("timeCCingOthers") or 0,
               "kp": round(100 * ((s.get("kills") or 0) + (s.get("assists") or 0)) / tk) if tk else None,
               "dmg_share": round(100 * (s.get("totalDamageDealtToChampions") or 0) / td) if td else None,
               "items": item_list(s), "trinket": (item_list(s, (6,)) or [None])[0],
               "spells": [{"name": x["name"], "icon": x["icon"]} for x in
                          (content.spell(static, p.get("spell1Id")), content.spell(static, p.get("spell2Id")))],
               "keystone": ks, "secondary": sec,
               "runes": [r["name"] for r in (content.rune(static, s.get(f"perk{i}")) for i in range(6)) if r]}
        out.update(_more_stats(s))
        if arena:
            out["subteam"], out["placement"] = s.get("playerSubteamId"), s.get("subteamPlacement")
        return out

    scoreboard = sorted((line(p) for p in parts),
                        key=lambda l: (l["team"] != "ally", l.get("placement") or 0,
                                       ROLES.index(l["role"]) if l["role"] in ROLES else 9, -l["gold"]))
    mine = next(l for l in scoreboard if l["me"])

    # ---------------- minute by minute ----------------
    team_of = {pid: p.get("teamId") for pid, p in by_pid.items()}
    timeline, at = {}, {}
    if frames:
        tsum = lambda fr, team: sum((r.get("totalGold") or 0) for pid, r in fr.items() if team_of.get(pid) == team)
        mf = [fr.get(me_pid) or {} for _, fr in frames]
        timeline = {"t": [t for t, _ in frames], "gold": [r.get("totalGold") or 0 for r in mf],
                    "cs": [_cs(r) for r in mf], "xp": [r.get("xp") or 0 for r in mf], "level": [r.get("level") for r in mf],
                    "jungle": [r.get("jungleMinionsKilled") or 0 for r in mf],
                    "ally": [tsum(fr, my_team) for _, fr in frames],
                    "enemy": [tsum(fr, 300 - my_team if my_team in (100, 200) else 0) for _, fr in frames]}
        if opp:
            of = [fr.get(opp) or {} for _, fr in frames]
            timeline.update(opp_gold=[r.get("totalGold") or 0 for r in of], opp_cs=[_cs(r) for r in of],
                            opp_xp=[r.get("xp") or 0 for r in of])
        for minute in (5, 10, 15, 20):
            i = next((i for i, (t, _) in enumerate(frames) if abs(t - minute * 60) <= 20), None)
            if i is None:
                continue
            r = {"cs": timeline["cs"][i], "gold": timeline["gold"][i], "xp": timeline["xp"][i], "level": timeline["level"][i],
                 "jungle": timeline["jungle"][i], "team_gd": timeline["ally"][i] - timeline["enemy"][i]}
            if opp:
                r.update(opp_cs=timeline["opp_cs"][i], opp_gold=timeline["opp_gold"][i], opp_xp=timeline["opp_xp"][i])
                r.update(csd=r["cs"] - r["opp_cs"], gd=r["gold"] - r["opp_gold"], xpd=r["xp"] - r["opp_xp"])
            at[str(minute)] = r

    # ---------------- events ----------------
    # The client's timeline has three kinds of event: champion kills, buildings and epic monsters.
    kills_all, objectives = [], []
    for e in sorted(_events(tl), key=lambda e: e.get("timestamp") or 0):
        typ, t = e.get("type"), round((e.get("timestamp") or 0) / 1000)
        killer = e.get("killerId") or 0
        helpers = [killer] + [a for a in e.get("assistingParticipantIds") or [] if a in by_pid]
        if typ == "CHAMPION_KILL":
            kills_all.append({"t": t, "killer": killer, "victim": e.get("victimId"), "assists": helpers[1:],
                              "pos": e.get("position") or {}})
        elif typ == "ELITE_MONSTER_KILL":
            mt = e.get("monsterType")
            kind, name = ("dragon", DRAGONS.get(e.get("monsterSubType"), "Dragon")) if mt == "DRAGON" else \
                MONSTERS.get(mt, ("monster", (mt or "Monster").replace("_", " ").title()))
            team = team_of.get(killer) or e.get("killerTeamId")
            objectives.append({"t": t, "kind": kind, "name": name, "you": me_pid in helpers, "by": cname(killer),
                               "team": None if team not in (100, 200) else "ally" if team == my_team else "enemy",
                               "pos": e.get("position") or {}})
        elif typ == "BUILDING_KILL":
            owner = e.get("teamId")  # the team that lost it
            took = (300 - owner) if owner in (100, 200) else team_of.get(killer)
            lane = LANES.get(e.get("laneType"))
            name = TOWERS.get(e.get("towerType"), "Tower") if e.get("buildingType") == "TOWER_BUILDING" else "Inhibitor"
            objectives.append({"t": t, "kind": "inhibitor" if name == "Inhibitor" else "tower",
                               "name": f"{name}, {lane}" if lane and "Nexus" not in name else name,
                               "team": "ally" if took == my_team else "enemy", "you": me_pid in helpers,
                               "by": cname(killer), "pos": e.get("position") or {}})
    for o in objectives:
        o["x"], o["y"] = (rel(o.pop("pos")) or [None, None])

    # Purchases and skill points only exist in the live log and the replay (the client's timeline leaves them out).
    # Both have everyone's purchases; a replay's are exact, so they win when it has them.
    pid_of = _live_pids(live, idents, by_pid)
    builds, first_item = _builds(live, pid_of, static)
    builds_from = "live" if any(builds.values()) else None
    bought = _replay_builds(replay, static)
    if bought:
        first_item = {pid: next((b["t"] for b in rows if b["kind"] == "completed"), None) for pid, rows in bought.items()}
        builds, builds_from = bought, "replay"
    build = builds.get(me_pid) or []
    build_from = builds_from if build else None
    opp_build = builds.get(opp) if opp else None
    skills = [{"t": round(t), "key": key, "level": i + 1} for i, (t, key, _) in enumerate((live or {}).get("skills") or [])]

    # fights: kills close together in time and place
    fights, fight_of = [], {}
    groups = []
    for k in kills_all:
        uv = norm(k["pos"])
        k["uv"] = uv
        placed = False
        for grp in reversed(groups):
            if k["t"] - grp[-1]["t"] > FIGHT_GAP:
                continue
            pts = [x["uv"] for x in grp if x["uv"]]
            if uv and pts:
                cu, cv = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
                if abs(uv[0] - cu) > FIGHT_SPAN or abs(uv[1] - cv) > FIGHT_SPAN:
                    continue
            grp.append(k)
            placed = True
            break
        if not placed:
            groups.append([k])
    for grp in groups:
        if len(grp) < 3:
            continue
        pts = [x["uv"] for x in grp if x["uv"]]
        cu, cv = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else (None, None)
        involved = {x["killer"] for x in grp} | {x["victim"] for x in grp} | {a for x in grp for a in x["assists"]}
        ally_deaths = sum(1 for x in grp if team_of.get(x["victim"]) == my_team)
        t1 = grp[-1]["t"]
        after = next((o for o in objectives if t1 <= o["t"] <= t1 + 60 and o["kind"] in ("dragon", "baron", "herald", "atakhan", "tower", "inhibitor", "grubs")), None)
        for x in grp:
            fight_of[id(x)] = len(fights)
        fights.append({"t0": grp[0]["t"], "t1": t1,
                       "x": round(cu, 4) if cu is not None else None, "y": round(1 - cv, 4) if cv is not None else None,
                       "where": where_uv(cu, cv, my_team) if cu is not None else None,
                       "ally_deaths": ally_deaths, "enemy_deaths": len(grp) - ally_deaths,
                       "you": {"kills": sum(1 for x in grp if x["killer"] == me_pid),
                               "assists": sum(1 for x in grp if me_pid in x["assists"]),
                               "died": any(x["victim"] == me_pid for x in grp), "there": me_pid in involved},
                       "then": {"name": after["name"], "team": after["team"]} if after else None})

    def allies_near(k):
        """Allies of the victim who took part in a kill near this one (time and place), not counting the victim."""
        team = team_of.get(k["victim"])
        out = set()
        for x in kills_all:
            if abs(x["t"] - k["t"]) > FIGHT_GAP or not (x["uv"] and k["uv"]):
                continue
            if abs(x["uv"][0] - k["uv"][0]) > NEAR or abs(x["uv"][1] - k["uv"][1]) > NEAR:
                continue
            out |= {p for p in [x["killer"], x["victim"], *x["assists"]] if team_of.get(p) == team}
        out.discard(k["victim"])
        return len(out)

    gold_at = _gold_at(live)
    dead_for = _dead_for(live, idents.get(me_pid), mine)
    deaths, kills = [], []
    for k in kills_all:
        xy = rel(k["pos"]) or [None, None]
        if k["victim"] == me_pid:
            killer = by_pid.get(k["killer"])
            d = {"t": k["t"], "by": champ(killer)["name"] if killer else "Execution",
                 "by_icon": champ(killer)["icon"] if killer else None,
                 "helpers": [cname(a) for a in k["assists"]], "x": xy[0], "y": xy[1], "where": where(k["pos"], my_team),
                 "enemies": (1 if killer else 0) + len(k["assists"]), "allies": allies_near(k),
                 "fight": fight_of.get(id(k)), "level": _level_at(frames, me_pid, k["t"])}
            if gold_at:
                d["gold"] = gold_at(k["t"])
            if dead_for:
                d["dead"] = dead_for(k["t"])
            if d.get("dead") is None and replay:
                d["dead"] = _replay_dead(replay, me_pid, k["t"])
            deaths.append(d)
        elif k["killer"] == me_pid:
            v = by_pid.get(k["victim"])
            kills.append({"t": k["t"], "victim": champ(v)["name"] if v else "?", "victim_icon": champ(v)["icon"] if v else None,
                          "x": xy[0], "y": xy[1], "where": where(k["pos"], my_team), "solo": not k["assists"],
                          "fight": fight_of.get(id(k))})
    assists = [{"t": k["t"], "where": where(k["pos"], my_team), "fight": fight_of.get(id(k))}
               for k in kills_all if me_pid in k["assists"]]

    for line_ in scoreboard:  # everyone's purchases, numbers each minute and whereabouts, for the coach and the page
        pid = line_["pid"]
        if pid in first_item:
            line_["first_item"] = first_item[pid]
        if builds.get(pid):
            line_["build"] = builds[pid]
        if frames:
            rows = [fr.get(pid) or {} for _, fr in frames]
            line_["minutes"] = {"gold": [r.get("totalGold") or 0 for r in rows], "cs": [_cs(r) for r in rows],
                                "xp": [r.get("xp") or 0 for r in rows], "level": [r.get("level") for r in rows]}
            line_["path"] = _minute_path(frames, pid, my_team)

    # where you were each minute (the jungle path, roams), from the timeline frames
    path = _minute_path(frames, me_pid, my_team)

    # every champion kill in the match, not only yours: who, whom, who helped, where
    kill_feed = [{"t": k["t"], "killer": k["killer"] if k["killer"] in by_pid else 0, "victim": k["victim"],
                  "assists": k["assists"], "where": where(k["pos"], my_team), "fight": fight_of.get(id(k))}
                 for k in kills_all]

    teams = {}
    for t in g.get("teams") or []:
        key = "ally" if t.get("teamId") == my_team else "enemy"
        teams[key] = {"kills": sum((p.get("stats") or {}).get("kills") or 0 for p in parts if p.get("teamId") == t.get("teamId")),
                      "gold": sum((p.get("stats") or {}).get("goldEarned") or 0 for p in parts if p.get("teamId") == t.get("teamId")),
                      "towers": t.get("towerKills"), "inhibitors": t.get("inhibitorKills"), "dragons": t.get("dragonKills"),
                      "barons": t.get("baronKills"), "heralds": t.get("riftHeraldKills"), "grubs": t.get("hordeKills"),
                      "bans": [{"champion": content.champion(static, b.get("championId"))["name"],
                                "icon": content.champion(static, b.get("championId"))["icon"]}
                               for b in t.get("bans") or [] if b.get("championId") and b["championId"] > 0]}
    if arena:
        teams = {}

    remake = bool(st.get("gameEndedInEarlySurrender")) and length < 600
    k_, d_, a_ = st.get("kills") or 0, st.get("deaths") or 0, st.get("assists") or 0
    cs = mine["cs"]
    match = {
        "v": MATCH_VERSION, "match_id": g.get("gameId"), "start": (g.get("gameCreation") or 0) / 1000, "length_sec": length,
        "patch": ".".join(str(g.get("gameVersion") or "").split(".")[:2]) or None,
        "queue": queue_name(g.get("queueId"), mode), "queue_id": g.get("queueId"), "mode": mode,
        "map": MAPS.get(map_id, "Summoner's Rift" if mode == "CLASSIC" else None), "map_id": map_id,
        "map_icon": (static.get("maps") or {}).get(str(map_id)),
        "won": bool(st.get("win")), "remake": remake, "surrender": bool(st.get("gameEndedInSurrender")),
        "side": SIDES.get(my_team), "champion": mine["champion"], "champion_icon": mine["champion_icon"],
        "champion_id": me.get("championId"), "role": roles.get(me_pid), "role_name": ROLE_NAMES.get(roles.get(me_pid)),
        "level": st.get("champLevel"), "kills": k_, "deaths": d_, "assists": a_,
        "cs": cs, "cs_min": round(cs / minutes, 1), "jungle_cs": st.get("neutralMinionsKilled") or 0,
        "gold": st.get("goldEarned") or 0, "gpm": round((st.get("goldEarned") or 0) / minutes),
        "damage": mine["damage"], "dpm": round(mine["damage"] / minutes), "dmg_share": mine["dmg_share"],
        "taken": mine["taken"], "mitigated": mine["mitigated"], "healing": mine["healing"],
        "obj_damage": mine["obj_damage"], "turret_damage": st.get("damageDealtToTurrets") or 0,
        "vision": mine["vision"], "vision_min": round(mine["vision"] / minutes, 2), "wards": mine["wards"],
        "wards_killed": mine["wards_killed"], "control_wards": mine["control_wards"], "cc": mine["cc"],
        "kp": round(100 * (k_ + a_) / team_kills) if team_kills else None,
        "first_blood": bool(st.get("firstBloodKill") or st.get("firstBloodAssist")),
        "multikills": {k: st.get(f) for k, f in (("double", "doubleKills"), ("triple", "tripleKills"),
                                                  ("quadra", "quadraKills"), ("penta", "pentaKills")) if st.get(f)},
        "spree": st.get("largestKillingSpree") or 0,
        "spells": mine["spells"], "keystone": mine["keystone"], "secondary": mine["secondary"],
        "runes": [r["name"] for r in (content.rune(static, st.get(f"perk{i}")) for i in range(6)) if r],
        "items": mine["items"], "trinket": mine["trinket"],
        "opponent": next(({"champion": l["champion"], "icon": l["champion_icon"], "name": l["name"]}
                          for l in scoreboard if l["pid"] == opp), None),
        "lp_change": lp_change, "teams": teams, "scoreboard": scoreboard,
        "build": build, "build_from": build_from, "opp_build": opp_build or None, "builds_from": builds_from, "skills": skills,
        "timeline": timeline, "at": at, "path": path,
        "deaths_at": deaths, "kills_at": kills, "assists_at": assists, "fights": fights, "objectives": objectives,
        "kill_feed": kill_feed, "first_item": first_item.get(me_pid),
    }
    if arena:
        match.update(round_based=False, placement=st.get("subteamPlacement"),
                     players=len({l.get("subteam") for l in scoreboard}) or None)
        match["won"] = bool(st.get("win")) if "win" in st else (st.get("subteamPlacement") or 9) <= 4
    if live:
        match["live"] = _live_summary(live, deaths, length)
    if replay:
        match["replay"] = _replay_summary(replay, me_pid, opp, scoreboard, riot_roles, my_team)
        you = match["replay"]["you"]
        if "enemy_jungle" in you:
            match["enemy_jungle_cs"] = you["enemy_jungle"]
        if riot_roles.get(me_pid):
            match["role_from"] = "riot"
    tracks = _tracks(frames, kills_all, live, idents, by_pid, replay, my_team) if frames else None
    return match, tracks


def _live_pids(live, idents, by_pid):
    """{name in the live log: participant id}: players are named by Riot ID there."""
    out = {}
    if not live:
        return out
    for pid, ident in idents.items():
        if pid in by_pid:
            for n in (_player_name(ident), (ident or {}).get("gameName"), (ident or {}).get("summonerName")):
                if n:
                    out[n] = pid
    return out


def _live_roles(live, idents, by_pid):
    """{participant id: role} from champion select (by puuid), or the game's own position for each player."""
    if not live:
        return {}
    by_puuid = {(ident or {}).get("puuid"): pid for pid, ident in idents.items()}
    out = {by_puuid[u]: r for u, r in (live.get("roles") or {}).items() if u in by_puuid and r in ROLES}
    if len(out) < 10:
        names = _live_pids(live, idents, by_pid)
        for p in live.get("players") or []:
            pid = names.get(p.get("name")) or names.get((p.get("name") or "").split("#")[0])
            if pid and pid not in out and p.get("position") in ROLES:
                out[pid] = p["position"]
    return out


def _minute_path(frames, pid, my_team):
    """[[minute, place]]: where a player was at each of the timeline's minute frames (from my_team's side)."""
    path = []
    for t, fr in frames:
        w = where((fr.get(pid) or {}).get("position"), my_team)
        if w and t > 0 and not (path and path[-1][0] == t // 60):  # the last frame (the end) can share a minute
            path.append([t // 60, w])
    return path


def _builds(live, pid_of, static):
    """({participant id: purchases in order}, {participant id: seconds to their first completed item}) from the item
    lists the live log noted for every player every 2 s. An item that appears is a purchase (or an upgrade); a finished
    item that disappears later was sold. Potions, wards and other consumables are left out. When the log joined the
    match late, what each player already had is a baseline: bought at an unknown time, so left out."""
    builds, first = {}, {}
    known = static.get("items") or {}  # champions' hidden items aren't in it and are left out, as in _replay_builds
    late = (live or {}).get("joined", 0) > 90
    for name, hist in ((live or {}).get("items") or {}).items():
        pid = pid_of.get(name) or pid_of.get(name.split("#")[0])
        if not pid:
            continue
        build = builds.setdefault(pid, [])
        prev = Counter(hist[0][1]) if late and hist else Counter()
        if late and any(content.item(static, i)["kind"] == "completed" for i in prev):
            first[pid] = None
        for t, ids in hist[1:] if late else hist:
            now = Counter(ids)
            for iid in (now - prev).elements():
                it = content.item(static, iid)
                if it["kind"] == "completed" and pid not in first:
                    first[pid] = round(t)
                if it["kind"] != "consumable" and str(iid) in known:
                    build.append({"t": round(t), "id": iid, "name": it["name"], "icon": it["icon"], "gold": it["gold"],
                                  "kind": it["kind"]})
            for iid in (prev - now).elements():
                hit = next((b for b in reversed(build) if b["id"] == iid and not b.get("sold")), None)
                if hit and hit["kind"] in ("completed", "boots", "starter"):
                    hit["sold"] = round(t)
            prev = now
    return builds, first


def _replay_builds(replay, static):
    """{participant id: purchases in order} from a replay's item packets (inventory.py), in _builds' format: exact
    times, every player. Consumables and items Riot's item list doesn't have (champions' hidden ones) are left out;
    an item sold (taken out on its own in the fountain or while dead, not built into another or used up) carries
    sold: t."""
    known = static.get("items") or {}
    out = {}
    for pid, rows in ((replay or {}).get("items") or {}).items():
        build = []
        for t, iid, gone, *how in rows:
            it = known.get(str(iid))
            if not it or it.get("kind") == "consumable":
                continue
            b = {"t": round(t), "id": iid, "name": it["name"], "icon": it["icon"], "gold": it["gold"], "kind": it["kind"]}
            if gone is not None and how[:1] != ["used"]:
                b["sold"] = round(gone)
            build.append(b)
        out[int(pid)] = build
    return out


def _level_at(frames, pid, t):
    lv = None
    for ft, fr in frames:
        if ft > t:
            break
        lv = (fr.get(pid) or {}).get("level") or lv
    return lv


def _gold_at(live):
    """fn(t) -> your unspent gold just before second t, from the live log; None without one."""
    samples = (live or {}).get("samples") or []
    if not samples:
        return None

    def at(t):
        before = [s for s in samples if s[0] <= t - 0.5]
        return before[-1][1] if before else None
    return at


def _dead_for(live, ident, mine):
    """fn(t) -> how long you stayed dead after dying at second t, from the live log."""
    if not live:
        return None
    names = {_player_name(ident), (ident or {}).get("gameName"), (ident or {}).get("summonerName"), live.get("me")} - {None}
    rows = next((v for k, v in (live.get("deaths") or {}).items() if k in names), None) or []

    def dead(t):
        row = min(rows, key=lambda r: abs(r[0] - t), default=None)
        if not row or abs(row[0] - t) > 6:
            return None
        if row[2] is not None:
            return round(row[2] - t)
        return round(row[0] + row[1] - t)
    return dead


def _live_summary(live, deaths, length):
    """What the live log adds for the whole match: how long you sat on gold, time dead, steals, multikills."""
    samples = live.get("samples") or []
    banked = peak = 0
    dead_windows = [(d["t"], d["t"] + (d.get("dead") or 0)) for d in deaths]
    for a, b in zip(samples, samples[1:]):
        alive = not any(s <= a[0] < e for s, e in dead_windows)
        if alive and a[1] >= BANKED_GOLD:
            banked += b[0] - a[0]
        peak = max(peak, a[1])
    events = live.get("events") or []
    steals = [{"t": round(e.get("EventTime") or 0), "what": (e.get("DragonType") or "") + " " + e.get("EventName", "").replace("Kill", ""),
               "by": e.get("KillerName")} for e in events if str(e.get("Stolen")).lower() == "true"]
    multi = [{"t": round(e.get("EventTime") or 0), "by": e.get("KillerName"), "n": e.get("KillStreak")}
             for e in events if e.get("EventName") == "Multikill"]
    me = live.get("me")
    return {"samples": len(samples), "banked_sec": round(banked), "peak_gold": peak,
            "dead_sec": sum(d.get("dead") or 0 for d in deaths),
            "steals": [dict(s, what=s["what"].strip()) for s in steals],
            "aces": sum(1 for e in events if e.get("EventName") == "Ace"),
            "your_multikills": [m for m in multi if m["by"] == me or (me and m["by"] and m["by"].split("#")[0] == me.split("#")[0])]}


CAMP_NAMES = {"blue": "blue buff", "red": "red buff", "gromp": "gromp", "wolves": "wolves", "raptors": "raptors",
              "krugs": "krugs"}
ROUTE_STEP = 10          # seconds between looks at where you were, for the coach's route
OPP_ROUTE_UNTIL = 900    # your lane opponent's route is kept for the first fifteen minutes


def _tracks(frames, kills_all, live, idents, by_pid, replay=None, my_team=None):
    """Everyone's position each minute and every kill, for the match page's map: {"t": [seconds], "players":
    {pid: [[x, y] or None per frame]}, "kills": [[t, killer, victim, x, y]], "dead": {pid: [[from, to]]}}.
    x, y are 0..1 on the minimap image. "dead" comes from the live log or a replay when there is one. A replay whose
    movement was read adds "paths": {"step": seconds, "players": {pid: [x, y, ...] every step, 0..1000, -1 dead}}, and
    "mobs" (minions and monsters): [[kind, born, life, dt, x, y, dt, x, y, ...]] with kind 0 your team's minion,
    1 the enemy's, 2 a jungle monster, 3 an epic one (dragon or Baron pit); times in tenths of a second (life -1:
    alive at the end), each dt from the point before, x, y 0..1000 between which it moved in a straight line."""
    players = {str(pid): [rel((fr.get(pid) or {}).get("position")) for _, fr in frames] for pid in by_pid}
    kills = [[k["t"], k["killer"], k["victim"], *(rel(k["pos"]) or [None, None])] for k in kills_all]
    dead, names = {}, _live_pids(live, idents, by_pid)
    for n, rows in ((live or {}).get("deaths") or {}).items():
        pid = names.get(n) or names.get(n.split("#")[0])
        if pid:
            dead[str(pid)] = [[r[0], r[2] if r[2] is not None else round(r[0] + r[1], 1)] for r in rows]
    for pid, rows in ((replay or {}).get("deaths") or {}).items():
        if pid not in dead and rows:
            dead[pid] = [[t, round(t + s, 1)] for t, s in rows if s]
    out = {"t": [t for t, _ in frames], "players": players, "kills": kills, "dead": dead}
    paths = (replay or {}).get("paths")
    if paths:
        out["paths"] = {"step": paths["step"], "players": {pid: _pack(rows) for pid, rows in paths["players"].items()}}
    if (replay or {}).get("mobs"):
        out["mobs"] = [_pack_mob(m, my_team) for m in replay["mobs"]]
    return out


def _pack_mob(m, my_team):
    kind, side, born, died, pts = m
    code = (0 if side == my_team else 1) if kind == "minion" else 3 if side in ("dragon", "baron") else 2
    last = round(born * 10)
    out = [code, last, round(died * 10) - last if died is not None else -1]
    for t, x, y in pts:
        r = rel({"x": x, "y": y}) or [0, 0]
        out += [round(t * 10) - last, round(r[0] * 1000), round(r[1] * 1000)]
        last = round(t * 10)
    return out


def _pack(rows):
    """[[x, y] in map units or None, ...] -> [x, y, x, y, ...] in 0..1000 on the minimap image (y from the top), -1 for
    unknown (dead)."""
    out = []
    for p in rows:
        r = rel({"x": p[0], "y": p[1]}) if p else None
        out += [round(r[0] * 1000), round(r[1] * 1000)] if r else [-1, -1]
    return out


# ---------------- a replay you downloaded (replay.py) ----------------

def _replay_roles(replay, parts):
    """{participant id: role} as Riot assigned them (TEAM_POSITION), for each team whose five fill the five roles."""
    got = {int(pid): p.get("role") for pid, p in ((replay or {}).get("players") or {}).items() if p.get("role") in ROLES}
    out = {}
    for team in (100, 200):
        pids = [p["participantId"] for p in parts if p.get("teamId") == team]
        if len(pids) == 5 and sorted(got.get(pid) or "" for pid in pids) == sorted(ROLES):
            out.update({pid: got[pid] for pid in pids})
    return out


def _replay_dead(replay, pid, t):
    """Seconds dead after the death at second t, from the replay (None when unknown)."""
    rows = ((replay or {}).get("deaths") or {}).get(str(pid)) or []
    row = min(rows, key=lambda r: abs(r[0] - t), default=None)
    return round(row[1]) if row and row[1] and abs(row[0] - t) <= 3 else None


def _route(rows, step, team, until=None):
    """[[t, place]] each time the place changes, looking every ROUTE_STEP seconds ("dead" while dead)."""
    out, every = [], max(1, round(ROUTE_STEP / step))
    for k in range(0, len(rows), every):
        t = round(k * step)
        if until is not None and t > until:
            break
        w = where({"x": rows[k][0], "y": rows[k][1]}, team) if rows[k] else "dead"
        if w and (not out or out[-1][1] != w):
            out.append([t, w])
    return out


def _replay_summary(replay, me_pid, opp, scoreboard, riot_roles, my_team=None):
    """match["replay"]: your end-of-game extras, the level race against your lane opponent, everyone's line, and
    (when its movement was read) the way you went through the match and your lane opponent's first minutes."""
    players, levels, deaths = replay.get("players") or {}, replay.get("levels") or {}, replay.get("deaths") or {}
    at = lambda pid, lv: next((t for l, t in levels.get(str(pid)) or [] if l == lv), None)
    you = dict(players.get(str(me_pid)) or {})
    you.pop("role", None)
    out = {"patch": replay.get("patch"), "file": replay.get("file"), "checked": replay.get("checked") or {},
           "riot_roles": bool(riot_roles), "you": you}
    if levels.get(str(me_pid)):
        out["levels"] = levels[str(me_pid)]
        if opp and levels.get(str(opp)):
            out["opp_levels"] = levels[str(opp)]
        out["level_race"] = [{"level": lv, "you": at(me_pid, lv), "opp": at(opp, lv) if opp else None}
                             for lv in (2, 3, 6, 11, 16) if at(me_pid, lv) is not None or (opp and at(opp, lv) is not None)]
    if deaths.get(str(me_pid)):
        out["death_timers"] = deaths[str(me_pid)]
    rows = []
    for line in scoreboard:
        pid = str(line["pid"])
        p = players.get(pid) or {}
        extra = {k: v for k, v in p.items() if k not in ("role", "level", "pings")}  # casts, shields, heals, cc, ...
        rows.append({**extra, "pid": line["pid"], "champion": line["champion"], "team": line["team"],
                     "lv6": at(line["pid"], 6), "time_dead": p.get("time_dead"), "pings": sum((p.get("pings") or {}).values()),
                     "ping_kinds": p.get("pings") or {}, "control_wards": p.get("control_wards"),
                     "enemy_jungle": p.get("enemy_jungle"), "plates": p.get("plates"), "epic_damage": p.get("epic_damage"),
                     "longest_death": max((s for _, s in deaths.get(pid) or [] if s), default=None),
                     "levels": levels.get(pid) or [], "death_timers": deaths.get(pid) or []})
    out["players"] = rows
    paths = (replay.get("paths") or {}).get("players") or {}
    if paths.get(str(me_pid)):
        step = replay["paths"]["step"]
        out["movement"] = True
        out["route"] = _route(paths[str(me_pid)], step, my_team)
        if opp and paths.get(str(opp)):
            out["opp_route"] = _route(paths[str(opp)], step, my_team, OPP_ROUTE_UNTIL)
        out["routes"] = {str(line["pid"]): _route(paths[str(line["pid"])], step, my_team)  # everyone, the whole match
                         for line in scoreboard if paths.get(str(line["pid"]))}
    if replay.get("camps"):
        champ = {line["pid"]: line for line in scoreboard}
        out["camps"] = [[t, _camp_name(where, my_team), (champ.get(pid) or {}).get("champion"), (champ.get(pid) or {}).get("team")]
                        for t, where, pid in replay["camps"]]
    return out


def _camp_name(where, my_team):
    """"blue:100" -> "your blue buff" (from my_team's side), "scuttle:bot" -> "bot-side scuttle crab"."""
    name, _, side = where.partition(":")
    if name == "scuttle":
        return f"{side}-side scuttle crab"
    whose = "your" if str(my_team) == side else "enemy" if my_team else {"100": "blue side's", "200": "red side's"}.get(side, "")
    return f"{whose} {CAMP_NAMES.get(name, name)}".strip()


def short_line(m):
    """One line about a match for the coach and the panels' sync messages."""
    return (f"{m.get('queue')} {m['champion']}" + (f" ({m['role_name']})" if m.get("role_name") else "")
            + f": {'W' if m['won'] else 'L'} {m['kills']}/{m['deaths']}/{m['assists']} in {mmss(m['length_sec'])}")
