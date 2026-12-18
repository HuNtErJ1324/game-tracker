"""Where everyone was in each round, for the match page's round replay and for the coach (gaming PC side).

Riot's match details record every living player's position and view direction at each kill, at the spike plant and
at the defuse. That is several fixes a round, closest together in the fights. This keeps all of them per round, with
what is drawn around them: each kill, the spike, everyone's weapon, shields and credits, and the damage they did.

Kept as its own record (snapshot `val_tracks:<match id>`, 20-40 KB a match). The match page routes players along the
map's corridors between fixes. A saved replay adds everyone's utility on top (replay.py) and, on builds whose
scramble is known, everyone's exact movement (paths.py), which replaces the routing.
"""
import json
import math
import os

from ...config import DATA_DIR
from .content import NON_ROUND_QUEUES
from .rounds import _area, _facing_convention, _project, _weapon

VERSION = 1      # bump when the record changes: matches still in Riot's history are sent again
ROUND_S = 100    # the round timer once the barriers drop
SPIKE_S = 45     # the spike's fuse
STATE = os.path.join(DATA_DIR, "val_tracks.json")
PER_SYNC = 5     # older matches whose tracks are fetched per sync, on top of the new ones


def order(d, puuid):
    """The match's players in the order the record lists them: your team first (you first), then by score."""
    players = d.get("players") or []
    my_team = next((p.get("teamId") for p in players if p["subject"] == puuid), None)
    return sorted(players, key=lambda p: (p.get("teamId") != my_team, p["subject"] != puuid, -(p.get("stats") or {}).get("score", 0)))


def facing_fn(d, mapinfo):
    """f(view radians in Riot's convention) -> degrees on the minimap (0 = right, clockwise, as SVG draws) or None.
    Riot doesn't say which way viewRadians points; every killer faces their victim, so the match's kills settle it.
    (On all four maps checked it comes out as (1, 0): the same angle as a replay's yaw, which paths.py uses as is.)"""
    aim = []
    for k in d.get("kills") or []:
        pl = next((x for x in k.get("playerLocations") or [] if x.get("subject") == k.get("killer")), {})
        if pl.get("viewRadians") is not None and pl.get("location") and k.get("victimLocation"):
            aim.append((pl["viewRadians"], k["victimLocation"]["x"] - pl["location"]["x"], k["victimLocation"]["y"] - pl["location"]["y"]))
    conv = _facing_convention(aim)
    xm, ym = mapinfo["xMultiplier"], mapinfo["yMultiplier"]

    def facing(v):
        if conv is None or v is None:
            return None
        a = conv[0] * v + conv[1]  # the direction in game coordinates; the minimap swaps x and y (see rounds._project)
        return round(math.degrees(math.atan2(math.cos(a) * ym, math.sin(a) * xm))) % 360
    facing.known = conv is not None
    return facing


def build(d, puuid, content, names=None):
    """The record for one match from Riot's match details, or None (no rounds, or a map without a minimap)."""
    names = names or {}
    info = d.get("matchInfo") or {}
    mapinfo = content["maps"].get(info.get("mapId")) or {}
    queue = info.get("queueID") or info.get("queueId") or ""
    players = d.get("players") or []
    me = next((p for p in players if p["subject"] == puuid), None)
    if not me or queue in NON_ROUND_QUEUES or not mapinfo.get("xMultiplier") or not d.get("roundResults"):
        return None
    my_team = me.get("teamId")
    order_ = order(d, puuid)
    idx = {p["subject"]: i for i, p in enumerate(order_)}
    agents, weapons, gear = content["agents"], content["weapons"], content.get("gear") or {}
    roster = []
    for p in order_:
        a = agents.get((p.get("characterId") or "").lower(), {})
        name = names.get(p["subject"]) or (f"{p['gameName']}#{p.get('tagLine') or ''}" if p.get("gameName") else None)
        roster.append({"name": name or a.get("name", "?"), "agent": a.get("name", "?"), "icon": a.get("icon"),
                       "team": "ally" if p.get("teamId") == my_team else "enemy", **({"me": True} if p["subject"] == puuid else {})})

    facing = facing_fn(d, mapinfo)
    xm = mapinfo["xMultiplier"]

    def at(loc):
        x, y = _project(mapinfo, loc)
        return None if x is None else [round(x * 1000, 1), round(y * 1000, 1)]

    areas, area_ids = [], {}

    def area(loc):
        """Index of the nearest callout in `areas` (e.g. "B Main"), or None."""
        a = _area(mapinfo, loc) if loc else None
        if a is not None and a not in area_ids:
            area_ids[a] = len(areas)
            areas.append(a)
        return area_ids.get(a)

    spawn = {}
    for c in mapinfo.get("callouts") or []:
        if c.get("regionName") == "Spawn" and at(c.get("location")):
            side = "attack" if "Attacker" in (c.get("superRegionName") or "") else "defense" if "Defender" in (c.get("superRegionName") or "") else None
            if side:
                spawn[side] = at(c["location"])

    teams = {p.get("teamId") for p in players}
    rounds = []
    for r in d["roundResults"]:
        kills = sorted((k for ps in r.get("playerStats") or [] for k in ps.get("kills") or []), key=lambda k: k.get("roundTime", 0))
        role, winner = r.get("winningTeamRole"), r.get("winningTeam")
        attackers = winner if role == "Attacker" else next((t for t in teams if t != winner), None) if role == "Defender" else None
        pos = {}

        def fix(t, locs):
            for pl in locs or []:
                i, xy = idx.get(pl.get("subject")), at(pl.get("location"))
                if i is not None and xy:
                    pos[(t, i)] = [t, i, *xy, facing(pl.get("viewRadians")), area(pl["location"])]

        feed = []
        for k in kills:
            t = round(k.get("roundTime", 0) / 1000, 2)
            fix(t, k.get("playerLocations"))
            v, vxy = idx.get(k.get("victim")), at(k.get("victimLocation"))
            if v is not None and vxy:
                pos[(t, v)] = [t, v, *vxy, None, area(k["victimLocation"])]  # Riot lists only the living: the victim is where they fell
            feed.append([t, idx.get(k.get("killer"), -1), v, _weapon(k, weapons), *(vxy or [None, None])])
        plant = defuse = None
        if r.get("plantSite") and r.get("plantRoundTime") is not None:
            t = round(r["plantRoundTime"] / 1000, 2)
            fix(t, r.get("plantPlayerLocations"))
            plant = {"t": t, "p": idx.get(r.get("bombPlanter")), "site": r["plantSite"], "at": at(r.get("plantLocation"))}
        if r.get("bombDefuser") and r.get("defuseRoundTime"):
            t = round(r["defuseRoundTime"] / 1000, 2)
            fix(t, r.get("defusePlayerLocations"))
            defuse = {"t": t, "p": idx.get(r.get("bombDefuser")), "at": at(r.get("defuseLocation"))}

        last = max([f[0] for f in feed] + [x["t"] for x in (plant, defuse) if x] + [0])
        result = r.get("roundResult") or ""
        if "elim" in result.lower() and feed:
            last = max(f[0] for f in feed)  # the last kill ended it; Riot also records a plant made after the win
        # When the round was decided. Riot also records what happened in the seconds after it (a kill after the
        # defuse, a plant after the win), which doesn't move the end.
        end = (defuse["t"] if defuse and "defused" in result.lower()
               else plant["t"] + SPIKE_S if plant and "detonated" in result.lower()
               else ROUND_S if "expired" in result.lower() else last)
        eco, dmg = [None] * len(order_), [0] * len(order_)
        for ps in r.get("playerStats") or []:
            i = idx.get(ps.get("subject"))
            if i is None:
                continue
            e = ps.get("economy") or {}
            shield = gear.get((e.get("armor") or "").lower(), "")
            eco[i] = [weapons.get((e.get("weapon") or "").lower(), ""), shield.split()[0] if shield else "",
                      e.get("loadoutValue"), e.get("remaining")]
            dmg[i] = sum(x.get("damage", 0) for x in ps.get("damage") or [])
        rounds.append({"n": r.get("roundNum", len(rounds)), "won": winner == my_team, "result": result,
                       "side": None if attackers is None else "attack" if attackers == my_team else "defense",
                       "end": round(end, 2), "pos": sorted(pos.values()), "kills": feed,
                       "plant": plant, "defuse": defuse, "eco": eco, "dmg": dmg})
    return {"v": VERSION, "map": mapinfo.get("uuid"), "m": round(abs(xm) * 100 * 1000, 3),  # minimap units per metre
            "facing": facing.known, "spawn": spawn, "areas": areas, "players": roster, "rounds": rounds}


def _load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


def sync(c, content, sink, game_id, history, have, fresh):
    """Send the tracks of matches in Riot's history that the server has and hasn't had tracks for (this version).
    `fresh` holds match details fetched this sync already: {match id: (details, names)}. Returns a status line or None."""
    state = _load_state()
    sent, budget = 0, PER_SYNC
    for h in history:
        mid = h["MatchID"]
        if f"val:{mid}" not in have or state.get(mid) == VERSION:
            continue
        if mid in fresh:
            d, names = fresh[mid]
        elif budget > 0:
            budget -= 1
            d = c.get(f"/match-details/v1/matches/{mid}")
            names = None
        else:
            continue  # the rest come next sync
        sent += send(c, content, sink, game_id, mid, d, names, state)
    if sent or budget < PER_SYNC:
        _save_state(state)
    return f"{sent} round replay{'s' if sent != 1 else ''}" if sent else None


def send(c, content, sink, game_id, mid, d, names=None, state=None):
    """Send one match's tracks from its details unless this version already went out; True when a record was sent.
    Also used for a match whose saved replay is read after it left Riot's recent history (replay.sync_saved).
    With `state` given the caller saves it; otherwise this does."""
    own = state is None
    state = _load_state() if own else state
    if state.get(mid) == VERSION:
        return False
    if names is None:
        names = c.names(p["subject"] for p in d.get("players") or [])
    rec = build(d, c.puuid, content, names)
    if rec:
        sink.snapshot(game_id, f"val_tracks:{mid}", rec)
    state[mid] = VERSION
    if own:
        _save_state(state)
    return bool(rec)

