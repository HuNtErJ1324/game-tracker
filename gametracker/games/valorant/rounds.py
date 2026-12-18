"""Round by round: what the player did each round of a match, from Riot's match details."""
import math
import statistics
from collections import defaultdict

BUY_PHASE_MS = 30000


def round_starts(d):
    """Round number -> game time (ms) its barriers dropped. Every kill carries both clocks, so this is exact for any
    round with a kill; a round without one has its abilities counted in the round before."""
    by = defaultdict(list)
    for k in d.get("kills") or []:
        if None not in (k.get("gameTime"), k.get("roundTime"), k.get("round")):
            by[k["round"]].append(k["gameTime"] - k["roundTime"])
    return {n: statistics.median(v) for n, v in by.items()}


def _buy(values):
    """Classify a buy from the average loadout value: rifle + light shields (3300) counts as a full buy."""
    if not values:
        return None
    avg = sum(values) / len(values)
    return "eco" if avg < 2000 else "half" if avg < 3300 else "full"


def _project(mapinfo, loc):
    """Game coordinates -> 0..1 minimap coordinates (valorant-api's transform; note the x/y swap)."""
    if not loc or not mapinfo.get("xMultiplier"):
        return None, None
    return (round(loc["y"] * mapinfo["xMultiplier"] + mapinfo["xScalarToAdd"], 4),
            round(loc["x"] * mapinfo["yMultiplier"] + mapinfo["yScalarToAdd"], 4))


def _area(mapinfo, loc):
    """Nearest named callout, e.g. 'B Main'."""
    best = None
    for c in mapinfo.get("callouts") or []:
        cl = c.get("location") or {}
        dist = (cl.get("x", 0) - loc["x"]) ** 2 + (cl.get("y", 0) - loc["y"]) ** 2
        if best is None or dist < best[0]:
            best = (dist, f"{c.get('superRegionName', '')} {c.get('regionName', '')}".strip())
    return best[1] if best else None


def _weapon(kill, weapons):
    fd = kill.get("finishingDamage") or {}
    kind = fd.get("damageType")
    if kind == "Weapon":
        return weapons.get((fd.get("damageItem") or "").lower(), "Weapon")
    return {"Melee": "Knife", "Bomb": "Spike"}.get(kind, kind or "?")


def _assisted(kill, puuid):
    for a in kill.get("assistants") or []:
        if (a.get("assistantPuuid") if isinstance(a, dict) else a) == puuid:
            return True
    return False


def spot(mapinfo, loc):
    x, y = _project(mapinfo, loc)
    return {"x": x, "y": y, "area": _area(mapinfo, loc) if loc else None}


def _dist(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) / 100  # map units are centimetres


def _death_facts(death, puuid, team_of, my_team, killer_at, kills_before, last_view=None):
    """Who was alive and how close at the moment you died. Returns (facts, (your view, dx, dy) to the killer).

    Riot lists only living players at a kill, so you never appear at your own death: your view comes from the last
    kill earlier in the round where you were still listed (last_view), when that was within 1.5 seconds."""
    locs = {pl.get("subject"): pl for pl in death.get("playerLocations") or []}
    me_at = death.get("victimLocation") or (locs.get(puuid) or {}).get("location")
    allies = [pl for sid, pl in locs.items() if sid != puuid and team_of.get(sid) == my_team and pl.get("location")]
    enemies = [pl for sid, pl in locs.items() if team_of.get(sid) not in (None, my_team) and pl.get("location")]
    facts = {"allies_alive": len(allies), "enemies_alive": len(enemies), "ally_m": None}
    if me_at and allies:
        facts["ally_m"] = round(min(_dist(me_at, pl["location"]) for pl in allies), 1)
    view = None
    if me_at and killer_at and death.get("killer") != puuid:
        facts["killer_m"] = round(_dist(me_at, killer_at), 1)
        mine = (locs.get(puuid) or {}).get("viewRadians")
        if mine is None:
            mine = last_view
        if mine is not None:
            view = (mine, killer_at["x"] - me_at["x"], killer_at["y"] - me_at["y"])
    if kills_before:
        facts["after_kill_s"] = round((death.get("roundTime", 0) - max(k.get("roundTime", 0) for k in kills_before)) / 1000, 1)
    return facts, view


def _facing_convention(samples):
    """Riot doesn't document which way viewRadians points. A killer is looking at their victim, so try the possible
    conventions on the match's kills and keep the one that fits. Returns (sign, offset) or None."""
    if len(samples) < 3:
        return None
    best = None
    for sign in (1, -1):
        for off in (0, math.pi / 2, math.pi, -math.pi / 2):
            errs = sorted(abs((sign * v + off - math.atan2(dy, dx) + math.pi) % (2 * math.pi) - math.pi) for v, dx, dy in samples)
            med = errs[len(errs) // 2]
            if best is None or med < best[0]:
                best = (med, sign, off)
    return (best[1], best[2]) if best[0] < math.radians(30) else None


def extract_rounds(d, puuid, mapinfo, content):
    """Compact per-round record for the player: side, buys, opening duels, kills/death with positions."""
    agents, weapons = content["agents"], content["weapons"]
    players = {p["subject"]: p for p in d.get("players") or []}
    my_team = players[puuid]["teamId"]
    team_of = {sid: p.get("teamId") for sid, p in players.items()}

    def agent_of(sid):
        return agents.get((players.get(sid, {}).get("characterId") or "").lower(), {}).get("name", "?")

    out, aim, facing_todo = [], [], []
    for r in d.get("roundResults") or []:
        won = r.get("winningTeam") == my_team
        role = r.get("winningTeamRole")
        side = None
        if role in ("Attacker", "Defender"):
            side = "attack" if (role == "Attacker") == won else "defense"
        kills = sorted((k for ps in r.get("playerStats") or [] for k in ps.get("kills") or []),
                       key=lambda k: k.get("roundTime", 0))
        eco = {ps.get("subject"): (ps.get("economy") or {}) for ps in r.get("playerStats") or []}
        mine = eco.get(puuid, {})
        my_kills = [k for k in kills if k.get("killer") == puuid]
        death = next((k for k in kills if k.get("victim") == puuid), None)
        traded = bool(death) and any(
            k.get("victim") == death.get("killer") and team_of.get(k.get("killer")) == my_team
            and 0 <= k.get("roundTime", 0) - death.get("roundTime", 0) <= 5000 for k in kills)
        assists = sum(1 for k in kills if _assisted(k, puuid))
        team_vals = [e.get("loadoutValue", 0) for sid, e in eco.items() if team_of.get(sid) == my_team]
        enemy_vals = [e.get("loadoutValue", 0) for sid, e in eco.items() if team_of.get(sid) not in (None, my_team)]

        def who(sid):
            return "me" if sid == puuid else "ally" if team_of.get(sid) == my_team else "enemy"

        rec = {
            "n": r.get("roundNum", len(out)), "side": side, "won": won, "end": r.get("roundResult"),
            "team_loadout": round(sum(team_vals) / len(team_vals)) if team_vals else None,
            "enemy_loadout": round(sum(enemy_vals) / len(enemy_vals)) if enemy_vals else None,
            "feed": [{"t": round(k.get("roundTime", 0) / 1000, 1), "killer": agent_of(k.get("killer")), "ks": who(k.get("killer")),
                      "victim": agent_of(k.get("victim")), "vs": who(k.get("victim")), "weapon": _weapon(k, weapons)}
                     for k in kills],
            "loadout": mine.get("loadoutValue"), "spent": mine.get("spent"),
            "weapon": weapons.get((mine.get("weapon") or "").lower()), "armor": bool(mine.get("armor")),
            "buy": _buy(team_vals), "enemy_buy": _buy(enemy_vals),
            "kills": [], "death": None, "assists": assists, "traded": traded,
            "fk": bool(kills) and kills[0].get("killer") == puuid,
            "fd": bool(kills) and kills[0].get("victim") == puuid,
            "plant": {"site": r["plantSite"], "t": round(r.get("plantRoundTime", 0) / 1000, 1),
                      **spot(mapinfo, r.get("plantLocation"))} if r.get("plantSite") else None,
            "defuse_t": round(r["defuseRoundTime"] / 1000, 1) if r.get("defuseRoundTime") else None,
        }
        for k in my_kills:
            me_pl = next((pl for pl in k.get("playerLocations") or [] if pl.get("subject") == puuid), {})
            me_at = me_pl.get("location")
            vx, vy = _project(mapinfo, k.get("victimLocation"))
            rec["kills"].append({"t": round(k.get("roundTime", 0) / 1000, 1), "gt": k.get("gameTime"), "weapon": _weapon(k, weapons),
                                 "victim": agent_of(k.get("victim")), "vx": vx, "vy": vy, **spot(mapinfo, me_at)})
        for k in kills:  # every killer faces their victim: calibrates which way viewRadians points
            pl = next((p for p in k.get("playerLocations") or [] if p.get("subject") == k.get("killer")), {})
            if pl.get("viewRadians") is not None and pl.get("location") and k.get("victimLocation"):
                aim.append((pl["viewRadians"], k["victimLocation"]["x"] - pl["location"]["x"],
                            k["victimLocation"]["y"] - pl["location"]["y"]))
        if death:
            killer_at = next((pl.get("location") for pl in death.get("playerLocations") or []
                              if pl.get("subject") == death.get("killer")), None)
            kx, ky = _project(mapinfo, killer_at)
            rec["death"] = {"t": round(death.get("roundTime", 0) / 1000, 1), "gt": death.get("gameTime"),
                            "weapon": _weapon(death, weapons), "by": agent_of(death.get("killer")), "kx": kx, "ky": ky,
                            **spot(mapinfo, death.get("victimLocation"))}
            seen = [(k.get("roundTime", 0), pl.get("viewRadians")) for k in kills if k.get("roundTime", 0) <= death.get("roundTime", 0)
                    for pl in k.get("playerLocations") or [] if pl.get("subject") == puuid and pl.get("viewRadians") is not None]
            last_view = seen[-1][1] if seen and death.get("roundTime", 0) - seen[-1][0] <= 1500 else None
            rec["death"]["facts"], view = _death_facts(death, puuid, team_of, my_team, killer_at,
                                                       [k for k in my_kills if k.get("roundTime", 0) <= death.get("roundTime", 0)],
                                                       last_view)
            if view:
                facing_todo.append((rec["death"], view))
        rec["kast"] = bool(rec["kills"]) or assists > 0 or death is None or traded
        out.append(rec)
    conv = _facing_convention(aim)
    for dth, (view, dx, dy) in facing_todo:
        if conv:
            dth["facts"]["facing"] = round(math.degrees(abs((conv[0] * view + conv[1] - math.atan2(dy, dx) + math.pi) % (2 * math.pi) - math.pi)))
    # Pistol rounds: the first round of each half (the first side switch), not overtime.
    half = next((i for i in range(1, len(out)) if out[i]["side"] and out[i]["side"] != out[0]["side"]), None)
    for rec in out:
        if rec["n"] == 0 or (half and rec["n"] == half):
            rec["buy"] = rec["enemy_buy"] = "pistol"
    return out
