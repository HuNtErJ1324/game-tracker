"""The demo's VALORANT: matches round by round, the round replay's positions, rank and every act.

Each round is played out from a plan: attackers leave their spawn for the site they hit (one through mid, one
lurking), defenders spread over the sites and rotate once the attack shows. Kills pair players who are near each
other then, and Riot's record of where all ten stood at each kill, plant and defuse (snapshot `val_tracks:<match>`)
is read off the same plans, so the round replay, the death map and the reviews agree.
"""
import math
import statistics
import time

from .common import ME, NAMES, PARTNER, R, VAL, angle, rate, some, uid

MEDIA = "https://media.valorant-api.com"
TIER_SET = "03621f52-342b-cf4e-4f86-9350a49c6d04"
TIERS = {3 + 3 * i + j: f"{d} {j + 1}" for i, d in enumerate(("Iron", "Bronze", "Silver", "Gold", "Platinum", "Diamond",
                                                               "Ascendant", "Immortal")) for j in range(3)} | {27: "Radiant"}
AGENTS = {  # valorant-api.com ids, so icons load like the real tracker's
    "Sova": "320b2a48-4d9b-a075-30f1-1f93a9b638fa", "Omen": "8e253930-4c05-31dd-1b6c-968525494517",
    "KAY/O": "601dbbe7-43ce-be57-2a40-4abd24953621", "Killjoy": "1e58de9c-4950-5125-93e9-a0aee9f98746",
    "Jett": "add6443a-41bd-e414-f6ad-e58d267f4e95", "Reyna": "a3bfb853-43b2-7238-a4f1-ad90e9e46bcc",
    "Raze": "f94c3b30-42be-e959-889c-5aa313dba261", "Sage": "569fdd95-4d10-43ab-ca70-79becc718b46",
    "Cypher": "117ed9e3-49f3-6512-3ccf-0cada7e3823b", "Brimstone": "9f0d8ba9-4140-b941-57d3-a7ad57c6b417",
    "Viper": "707eab51-4836-f488-046a-cda6bf494859", "Skye": "6f2a04ca-43e0-be17-7f36-b3908627744d",
    "Fade": "dade69b4-4f5a-8528-247b-219e5a1facd6", "Breach": "5f8d3a7f-467b-97f3-062c-13acf203c006",
    "Phoenix": "eb93336a-449b-9c1b-0a54-a891f7921d69", "Gekko": "e370fa57-4757-3604-3648-499e1f642d3f",
    "Clove": "1dbf2edd-4729-0984-3115-daa5eed44993", "Neon": "bb2a4828-46eb-8cd1-e765-15848195d751",
    "Chamber": "22697a3d-45bf-8dd7-4fec-84a9e28c69d7", "Astra": "41fb69c1-4189-7b37-f117-bcaf1e96f1bf",
    "Harbor": "95b78ed7-4637-86d9-7e41-71ba8c293152", "Iso": "0e38b510-41a8-5780-5e8f-568b2a4f2d6c",
}
MAINS = {  # the demo player's agents: how often picked, their C / Q / E / X abilities, and what they set up in buy phase
    "Sova": (45, {"c": "Owl Drone", "q": "Shock Bolt", "e": "Recon Bolt", "x": "Hunter's Fury"}, ""),
    "Omen": (25, {"c": "Shrouded Step", "q": "Paranoia", "e": "Dark Cover", "x": "From the Shadows"}, ""),
    "KAY/O": (18, {"c": "FRAG/ment", "q": "FLASH/drive", "e": "ZERO/point", "x": "NULL/cmd"}, ""),
    "Killjoy": (12, {"c": "Nanoswarm", "q": "ALARMBOT", "e": "TURRET", "x": "Lockdown"}, "cqe"),
}
# Each map: valorant-api's id, minimap units (of 1000) per metre, both spawns, and callouts, all projected onto the
# minimap with valorant-api's transform so marks land in real places (and on the floor the round replay routes over).
MAPS = {
    "Ascent": ("7eaecc1b-4337-bbf6-6ab9-04b8f06b3319", 7.0, {"attack": (0.817, 0.569), "defense": (0.132, 0.434)}, {
        "A Site": (0.35, 0.142), "A Main": (0.484, 0.201), "A Tree": (0.398, 0.295), "A Garden": (0.285, 0.309),
        "A Lobby": (0.603, 0.259), "Mid Courtyard": (0.493, 0.488), "Mid Market": (0.298, 0.497), "Mid Catwalk": (0.525, 0.411),
        "Mid Bottom": (0.397, 0.495), "Mid Link": (0.514, 0.617), "B Site": (0.285, 0.737), "B Main": (0.405, 0.712),
        "B Lobby": (0.717, 0.678), "B Boat House": (0.27, 0.887)}),
    "Bind": ("2c9d57ec-4431-9c5e-2939-8f9ef6dd5cba", 5.9, {"attack": (0.582, 0.958), "defense": (0.517, 0.104)}, {
        "A Site": (0.734, 0.333), "A Short": (0.624, 0.497), "A Bath": (0.839, 0.43), "A Lamps": (0.582, 0.339),
        "A Lobby": (0.763, 0.607), "A Tower": (0.728, 0.208), "B Site": (0.292, 0.312), "B Long": (0.193, 0.515),
        "B Window": (0.323, 0.447), "B Garden": (0.247, 0.428), "B Hall": (0.285, 0.202), "B Short": (0.397, 0.53),
        "B Elbow": (0.158, 0.306)}),
    "Haven": ("2bee0dc9-4ffe-519b-1cbd-7fbe763a6047", 7.5, {"attack": (0.895, 0.512), "defense": (0.14, 0.422)}, {
        "A Site": (0.402, 0.17), "A Long": (0.576, 0.177), "A Sewer": (0.5, 0.384), "A Lobby": (0.624, 0.385),
        "A Link": (0.29, 0.324), "B Site": (0.401, 0.501), "Mid Courtyard": (0.59, 0.506), "Mid Window": (0.676, 0.496),
        "C Site": (0.418, 0.821), "C Long": (0.644, 0.894), "C Garage": (0.493, 0.629), "C Link": (0.343, 0.649),
        "C Lobby": (0.664, 0.766)}),
    "Lotus": ("2fe4ed3a-450a-948b-6d6b-e89a78e680a9", 7.2, {"attack": (0.511, 0.817), "defense": (0.577, 0.22)}, {
        "A Site": (0.855, 0.361), "A Main": (0.754, 0.537), "A Root": (0.692, 0.601), "A Link": (0.605, 0.485),
        "A Stairs": (0.733, 0.323), "B Site": (0.503, 0.459), "B Main": (0.451, 0.567), "B Upper": (0.564, 0.365),
        "C Site": (0.148, 0.437), "C Main": (0.228, 0.535), "C Mound": (0.341, 0.64), "C Hall": (0.148, 0.349),
        "C Waterfall": (0.311, 0.434)}),
    "Split": ("d960549e-485c-e861-8d71-aa9d1aed12a2", 7.8, {"attack": (0.847, 0.549), "defense": (0.143, 0.531)}, {
        "A Site": (0.315, 0.184), "A Main": (0.492, 0.208), "A Ramps": (0.472, 0.36), "A Rafters": (0.354, 0.274),
        "A Screens": (0.15, 0.257), "A Tower": (0.316, 0.336), "Mid Top": (0.484, 0.54), "Mid Mail": (0.467, 0.607),
        "Mid Vent": (0.426, 0.451), "B Site": (0.354, 0.867), "B Garage": (0.542, 0.868), "B Tower": (0.43, 0.684),
        "B Rafters": (0.369, 0.747), "B Alley": (0.213, 0.788)}),
}
SPAWN_NAMES = {"attack": "Attacker Side Spawn", "defense": "Defender Side Spawn"}
GUNS = {  # (weapon, your loadout value) for each kind of buy
    "pistol": [("Ghost", 900), ("Classic", 800), ("Sheriff", 950), ("Frenzy", 850)],
    "eco": [("Sheriff", 800), ("Classic", 400), ("Ghost", 900), ("Stinger", 1500)],
    "half": [("Spectre", 2400), ("Bulldog", 2900), ("Marshal", 2350), ("Spectre", 2800), ("Judge", 2850)],
    "full": [("Vandal", 4300), ("Phantom", 4300), ("Vandal", 4700), ("Phantom", 4600), ("Operator", 5300)],
}
SHIELDS = {"pistol": ("", "Light"), "eco": ("", "", "Light"), "half": ("Light", "Heavy"), "full": ("Heavy", "Heavy", "Regen")}
TEAM_VALUE = {"pistol": (650, 950), "eco": (600, 1700), "half": (2200, 3200), "full": (3700, 4700)}
EDGE = {("full", "eco"): 0.3, ("full", "half"): 0.15, ("half", "eco"): 0.12}
JOG = 5.4  # metres a second: how fast the plans move players between spots
# Valorant acts for the career page (Riot's record of every act).
ACTS = [("E8 A1", "2024-01-09"), ("E8 A2", "2024-03-05"), ("E8 A3", "2024-04-30"), ("E9 A1", "2024-06-26"),
        ("E9 A2", "2024-08-28"), ("E9 A3", "2024-10-23"), ("V25 A1", "2025-01-08"), ("V25 A2", "2025-03-05"),
        ("V25 A3", "2025-04-30"), ("V25 A4", "2025-06-25"), ("V25 A5", "2025-08-20"), ("V25 A6", "2025-10-15"),
        ("V26 A1", "2026-01-07"), ("V26 A2", "2026-03-18"), ("V26 A3", "2026-04-29"), ("V26 A4", "2026-06-24"),
        ("V26 A5", "2026-08-19"), ("V26 A6", "2026-10-14")]
ACT_TIERS = [9, 10, 10, 11, 12, 11, 12, 12, 13, 13, 14, 15, 14, 13, 14, 14, 13]  # final rank of each act but the last
RECENT = 25  # Riot keeps a player's last 25 matches in full: those have the round replay's positions


def icon(kind, uid_, name="displayicon.png"):
    return f"{MEDIA}/{kind}/{uid_}/{name}"


def tier_icon(t):
    return f"{MEDIA}/competitivetiers/{TIER_SET}/{t}/smallicon.png"


def minimap(map_uuid):
    """/valmap/<map uuid>.png in the demo: valorant-api.com's own copy (the server redirects the browser there; it
    lets pages read its pixels), since the demo keeps no copies and fetches nothing itself."""
    from ..games.valorant.content import UUID
    return f"{MEDIA}/maps/{map_uuid}/displayicon.png" if UUID.fullmatch(map_uuid or "") else None


# ---------------- matches ----------------

def matches(sessions):
    """Matches inside each VALORANT session, oldest first, with rank and RR walked forward from five weeks ago.
    Returns (matches, their round replays {match id: record}, tier, rr)."""
    tier, rr = 13, 41
    out, tracks = [], {}
    for sess in [s for s in sessions if s[0] == VAL]:
        t = sess[1] + R.uniform(2, 6) * 60
        first = True
        while True:
            queue = "Deathmatch" if first and R.random() < 0.35 else R.choices(
                ("Competitive", "Unrated", "Swiftplay"), (78, 11, 11))[0]
            m, tr = _match(t, queue, tier)
            if m["start"] + m["length_sec"] > sess[2] and not first:
                break
            if queue == "Competitive":
                gain = R.randint(17, 25) if m["won"] else -R.randint(13, 21) if m["won"] is False else R.randint(-2, 3)
                rr += gain
                if rr >= 100 and tier < 27:
                    tier, rr = tier + 1, rr - 100
                elif rr < 0:
                    tier, rr = tier - 1, rr + 100
                m.update(rr_change=gain, rank=TIERS[tier])
            out.append(m)
            if tr:
                tracks[m["match_id"]] = tr
            first = False
            t = m["start"] + m["length_sec"] + R.uniform(3, 7) * 60
        sess[2] = out[-1]["start"] + out[-1]["length_sec"] + R.uniform(1, 5) * 60  # ends a few minutes after the last match
    recent = {m["match_id"] for m in out[-RECENT:]}
    return out, {k: v for k, v in tracks.items() if k in recent}, tier, rr


def _buy(lost_last, lost_two, pistol, after_pistol):
    if pistol:
        return "pistol"
    if after_pistol:
        return "eco" if lost_last and R.random() < 0.75 else "full" if not lost_last else "half"
    if lost_last and lost_two:
        return R.choices(("eco", "half", "full"), (35, 25, 40))[0]
    if lost_last:
        return R.choices(("eco", "half", "full"), (12, 28, 60))[0]
    return "full" if R.random() < 0.88 else "half"


def _match(start, queue, tier):
    """One match in the shape the VALORANT plugin stores (rounds, scoreboard and input summaries included), and its
    round replay record (None for Deathmatch)."""
    from ..games.valorant.summary import MATCH_VERSION
    agent = R.choices(list(MAINS), [m[0] for m in MAINS.values()])[0]
    _, abilities, setup = MAINS[agent]
    mp = R.choice(list(MAPS))
    map_id, scale, spawns, callouts = MAPS[mp]
    sites = sorted({a.split()[0] for a in callouts if a.endswith("Site")})
    others = [a for a in AGENTS if a != agent]
    team = [agent] + R.sample(others, 4)
    enemy = R.sample(list(AGENTS), 5)
    players = [("a", i) for i in range(5)] + [("e", i) for i in range(5)]
    me = ("a", 0)
    agent_of = {("a", i): a for i, a in enumerate(team)} | {("e", i): a for i, a in enumerate(enemy)}
    party = R.random() < 0.35
    names = dict(zip(players, [ME, PARTNER if party else None] + R.sample(NAMES, 8)))
    names[("a", 1)] = names[("a", 1)] or R.choice([n for n in NAMES if n not in names.values()])
    base = {"match_id": str(uid()), "start": start, "queue": queue,
            "ranked": queue == "Competitive", "v": MATCH_VERSION, "map": mp, "map_icon": icon("maps", map_id),
            "map_splash": icon("maps", map_id, "splash.png"), "agent": agent, "agent_icon": icon("agents", AGENTS[agent]),
            "name": ME, "rank": TIERS[tier]}
    ranks = {p: max(3, min(26, tier + R.choice((-2, -1, -1, 0, 0, 0, 1, 1, 2)))) for p in players}
    ranks[me] = tier
    if queue == "Deathmatch":
        return _deathmatch(base), None

    world = {"map": mp, "scale": scale, "spawns": spawns, "callouts": callouts, "sites": sites, "agent_of": agent_of}
    skill = R.uniform(0.85, 1.3)  # how well the demo player is playing today
    edge = R.uniform(-0.07, 0.09)
    inputs_on = R.random() < 0.85
    p_move = rate("moving_shots", start)
    half_at, win_at = (4, 5) if queue == "Swiftplay" else (12, 13)
    first_side = R.choice(("attack", "defense"))
    ult_rounds = set(range(R.randint(4, 7), 30, R.randint(5, 7)))
    tally = {p: {"k": 0, "d": 0, "a": 0, "fk": 0, "dmg": 0} for p in players}
    rounds, results, moves = [], [], []
    won_n = lost_n = n = 0
    gt = 60000  # game time (ms) when the barriers drop in the first round
    while True:
        side = first_side if n < half_at else ("defense" if first_side == "attack" else "attack")
        if n >= 2 * half_at:  # overtime: sides swap every round
            side = first_side if n % 2 == 0 else ("defense" if first_side == "attack" else "attack")
        pistol = n in (0, half_at)
        lost = [not r for r in results]
        mine = _buy(lost and lost[-1], len(lost) > 1 and lost[-1] and lost[-2], pistol, n in (1, half_at + 1))
        theirs = _buy(results and results[-1], len(results) > 1 and results[-1] and results[-2], pistol,
                      n in (1, half_at + 1))
        p = 0.5 + edge + EDGE.get((mine, theirs), 0) - EDGE.get((theirs, mine), 0)
        won = R.random() < p
        rec, mv = _round(n, side, won, mine, theirs, me, players, world, tally, skill, p_move, inputs_on, setup,
                         n in ult_rounds, gt)
        rounds.append(rec)
        moves.append(mv)
        results.append(won)
        won_n, lost_n, n = won_n + won, lost_n + (not won), n + 1
        gt += R.uniform(95, 135) * 1000
        if max(won_n, lost_n) >= win_at and (queue == "Swiftplay" or abs(won_n - lost_n) >= 2) or n >= 30:
            break
    nr = len(rounds)
    hs = {p: R.uniform(13, 31) for p in players} | {me: R.uniform(18, 28)}
    board, line_of = [], {}
    for p in players:
        t = tally[p]
        dmg = t["dmg"] + nr * R.uniform(28, 45)
        score = dmg * 1.15 + t["k"] * 55 + t["a"] * 25
        line_of[p] = {"name": names[p], "me": p == me, "team": "ally" if p[0] == "a" else "enemy",
                      "party": party and p == ("a", 1), "agent": agent_of[p], "agent_icon": icon("agents", AGENTS[agent_of[p]]),
                      "rank": TIERS[ranks[p]], "rank_icon": tier_icon(ranks[p]), "kills": t["k"], "deaths": t["d"],
                      "assists": t["a"], "score": round(score), "acs": round(score / nr), "adr": round(dmg / nr),
                      "hs_pct": round(hs[p], 1), "fk": t["fk"]}
        board.append(line_of[p])
    board.sort(key=lambda x: -x["score"])
    you = next(x for x in board if x["me"])
    m = dict(base, length_sec=round(gt / 1000 - 60 + R.uniform(40, 90)), kills=you["kills"], deaths=you["deaths"],
             assists=you["assists"], round_based=True, acs=you["acs"], adr=you["adr"], hs_pct=you["hs_pct"],
             first_kills=you["fk"], won=won_n > lost_n if won_n != lost_n else None, rounds_won=won_n, rounds_lost=lost_n,
             placement=board.index(you) + 1, players=10, rr_change=None, rounds=rounds, scoreboard=board)
    alone = [r["death"]["facts"] for r in rounds if r["death"] and r["death"]["facts"]["ally_m"] is not None]
    for f in R.sample(alone, some(len(alone), rate("isolated", start))):
        f["ally_m"] = round(R.uniform(16, 38), 1)
    if inputs_on:
        fights = m["kills"] + m["deaths"]
        m["inputs"] = {"aligned": True, "share": round(R.uniform(0.75, 0.97), 2), "offset": round(R.uniform(-2, 2), 2)}
        m["shots"] = {"engagements": fights, "moving_first": some(fights, p_move),
                      "bursts": fights, "long_bursts": sum(R.random() < 0.16 for _ in range(fights)), "source": "inputs"}
        m["abilities"] = _ability_summary(rounds, abilities)
    return m, _tracks(world, map_id, players, line_of, rounds, moves)


# ---------------- one round ----------------

class _Plan:
    """Where each player goes in a round: per player [(arrive, leave, (x, y), area)], seconds after the barriers drop."""

    def __init__(self, world, side, site, players):
        self.w = world
        self.speed = JOG * world["scale"] / 1000  # minimap (0..1) per second
        self.route = {}
        callouts, spawns = world["callouts"], world["spawns"]
        attack = "a" if side == "attack" else "e"
        att = [p for p in players if p[0] == attack]
        dfn = [p for p in players if p[0] != attack]
        at_spawn, df_spawn = spawns["attack"], spawns["defense"]
        near = lambda pt, names: sorted(names, key=lambda a: math.dist(callouts[a], pt))
        own = [a for a in callouts if a.startswith(site + " ") and not a.endswith("Site")]
        mids = [a for a in callouts if a.startswith("Mid")]
        other = R.choice([s for s in self.w["sites"] if s != site])
        lanes = R.sample(att, len(att))
        for i, p in enumerate(lanes):
            if i == 3 and mids:  # one goes through mid
                way = [near(at_spawn, mids)[0], near(callouts[f"{site} Site"], mids)[0], f"{site} Site"]
            elif i == 4:  # and one lurks on the other site
                way = near(at_spawn, [a for a in callouts if a.startswith(other + " ")])[:2]
            else:
                way = near(at_spawn, own)[:2] + [f"{site} Site"]
            self._walk(p, ("attack", at_spawn), way, linger=(3, 14))
        holds = {s: near(df_spawn, [a for a in callouts if a.startswith(s + " ")]) for s in self.w["sites"]}
        spots = [x for s in self.w["sites"] for x in (f"{s} Site", holds[s][len(holds[s]) // 2])]
        if mids:
            spots.insert(2, near(df_spawn, mids)[-1])
        R.shuffle(spots)
        spots += holds[site][1:] * 2  # maps with two sites and no mid callouts: the rest stack on the site
        self.rotate_at = R.uniform(24, 42)
        for p, spot in zip(R.sample(dfn, len(dfn)), spots):
            way = [spot] if spot.startswith(site + " ") else [spot, f"{site} Site"]
            self._walk(p, ("defense", df_spawn), way, linger=(self.rotate_at, self.rotate_at + 6))

    def _walk(self, p, spawn, way, linger):
        side, at = spawn
        jitter = lambda xy: (xy[0] + R.uniform(-0.012, 0.012), xy[1] + R.uniform(-0.012, 0.012))
        stops, t, here = [(0.0, R.uniform(0, 2), at, SPAWN_NAMES[side])], 0.0, at
        t = stops[0][1]
        for i, area in enumerate(way):
            xy = jitter(self.w["callouts"][area])
            arrive = t + math.dist(here, xy) / self.speed
            leave = 999 if i == len(way) - 1 else max(arrive + 1, R.uniform(*linger) if side == "defense" else arrive + R.uniform(*linger))
            stops.append((arrive, leave, xy, area))
            t, here = leave, xy
        self.route[p] = stops

    def at(self, p, t):
        """(x, y, area) of a player at second t: the stop they're at, or the nearer of the two they're between."""
        stops = self.route[p]
        for a, b in zip(stops, stops[1:]):
            if t < a[1]:
                return (*a[2], a[3])
            if t < b[0]:
                s = a if t - a[1] < (b[0] - a[1]) / 2 else b
                return (*s[2], s[3])
        return (*stops[-1][2], stops[-1][3])


def _near(cands, xy_of, target, t):
    """A player from `cands`, more likely the nearer they are to `target` at second t."""
    cands = sorted(cands)
    tx = xy_of(target, t)
    w = [1 / (math.dist(xy_of(c, t)[:2], tx[:2]) + 0.04) ** 2 for c in cands]
    return R.choices(cands, w)[0]


def _round(n, side, won, mine, theirs, me, players, world, tally, skill, p_move, inputs_on, setup, ult, gt):
    """One round: who killed whom, when and where, and the demo player's buy, kills, death and abilities. Returns the
    stored round and its movement (for the round replay)."""
    callouts, sites, agent_of = world["callouts"], world["sites"], world["agent_of"]
    attackers_won = (side == "attack") == won
    if attackers_won:
        end = R.choices(("Eliminated", "Bomb detonated"), (60, 40))[0]
    else:
        end = R.choices(("Eliminated", "Bomb defused", "Round timer expired"), (58, 27, 15))[0]
    planted = end in ("Bomb detonated", "Bomb defused") or (end == "Eliminated" and attackers_won and R.random() < 0.45)
    site = R.choice(sites)
    plan = _Plan(world, side, site, players)
    at = plan.at
    loser, winner = ("a", "e") if not won else ("e", "a")
    need = {winner: R.choices(range(5), (12, 25, 30, 22, 11))[0]}
    if end == "Eliminated" or (end == "Bomb defused" and R.random() < 0.5):
        need[loser] = 5
    else:
        need[loser] = R.randint(1 if end != "Round timer expired" else 0, 4)
    alive = {"a": {p for p in players if p[0] == "a"}, "e": {p for p in players if p[0] == "e"}}
    other = {"a": "e", "e": "a"}
    events, t, forced = [], R.uniform(6, 26), None
    while need["a"] or need["e"]:
        if forced:
            victim, killer, team = forced[0], forced[1], forced[0][0]
            forced = None
        else:
            opts = [x for x in ("a", "e") if need[x] and (len(alive[x]) > 1 or not need[other[x]])]
            team = R.choices(opts, [need[x] for x in opts])[0]
            if team == "a":
                victim = me if me in alive["a"] and (R.random() < (0.26 if not events else 0.2) / skill
                                                     or alive["a"] == {me}) else R.choice(sorted(alive["a"] - {me}))
                killer = _near(alive["e"], at, victim, t)
            elif me in alive["a"] and (R.random() < 0.26 * skill or alive["a"] == {me}):
                killer, victim = me, _near(alive["e"], at, me, t)
            else:
                victim = R.choice(sorted(alive["e"]))
                killer = _near(alive["a"] - {me}, at, victim, t)
        events.append({"t": round(t, 1), "killer": killer, "victim": victim})
        alive[team].discard(victim)
        need[team] -= 1
        tally[killer]["k"] += 1
        tally[killer]["dmg"] += R.uniform(120, 165)
        tally[victim]["d"] += 1
        helpers = sorted(alive[killer[0]] - {killer})
        if helpers and R.random() < 0.5:
            events[-1]["assist"] = R.choice(helpers)
            tally[events[-1]["assist"]]["a"] += 1
        avenger = sorted(alive[victim[0]] - {victim})
        if (avenger and need[killer[0]] and killer in alive[killer[0]] and (len(alive[killer[0]]) > 1 or not need[victim[0]])
                and R.random() < (0.38 if victim == me else 0.3)):
            forced = (killer, _near(avenger, at, killer, t))  # traded a moment later
        t += R.uniform(0.8, 3.6) if forced else R.uniform(2.5, 15)
    if events:
        tally[events[0]["killer"]]["fk"] += 1

    def who(p):
        return "me" if p == me else "ally" if p[0] == "a" else "enemy"

    gear = {}
    for p in players:  # everyone's gun and shields this round
        buy = mine if p[0] == "a" else theirs
        gun, value = R.choice(GUNS[buy])
        gear[p] = [gun, R.choice(SHIELDS[buy]), value + R.choice((-100, -50, 0, 50, 100)), R.randrange(0, 2400, 50)]
    weapon, loadout = gear[me][0], gear[me][2]
    rec = {"n": n, "side": side, "won": won, "end": end,
           "team_loadout": int(round(R.uniform(*TEAM_VALUE[mine]), -1)),
           "enemy_loadout": int(round(R.uniform(*TEAM_VALUE[theirs]), -1)), "feed": [], "loadout": loadout,
           "spent": loadout if n == 0 or R.random() < 0.6 else int(round(loadout * R.uniform(0.2, 0.6), -2)),
           "weapon": weapon, "armor": bool(gear[me][1]), "buy": mine, "enemy_buy": theirs,
           "kills": [], "death": None, "assists": sum(1 for e in events if e.get("assist") == me), "traded": False,
           "fk": bool(events) and events[0]["killer"] == me, "fd": bool(events) and events[0]["victim"] == me,
           "plant": None, "defuse_t": None}
    spot = lambda p, t_: dict(zip(("x", "y", "area"), (round(at(p, t_)[0], 4), round(at(p, t_)[1], 4), at(p, t_)[2])))
    for e in events:
        e["weapon"] = gear[e["killer"]][0]
        rec["feed"].append({"t": e["t"], "killer": agent_of[e["killer"]], "ks": who(e["killer"]), "victim": agent_of[e["victim"]],
                            "vs": who(e["victim"]), "weapon": e["weapon"]})
        if e["killer"] == me:
            vic = spot(e["victim"], e["t"])
            rec["kills"].append({"t": e["t"], "gt": round(gt + e["t"] * 1000), "weapon": e["weapon"], "victim": agent_of[e["victim"]],
                                 "vx": vic["x"], "vy": vic["y"], **spot(me, e["t"])})
    plant = defuse = None
    if planted:
        last = events[-1]["t"] if events else 40
        p_t = round(min(85, max(30, statistics.median(e["t"] for e in events) + R.uniform(2, 9) if events else 45)), 1)
        att = "a" if side == "attack" else "e"
        dead_by = {e["victim"] for e in events if e["t"] <= p_t}
        planter = next((p for p in sorted(players) if p[0] == att and p not in dead_by), None)
        xy = callouts[f"{site} Site"]
        rec["plant"] = {"site": site, "t": p_t, "x": round(xy[0] + R.uniform(-0.01, 0.01), 4),
                        "y": round(xy[1] + R.uniform(-0.01, 0.01), 4), "area": f"{site} Site"}
        plant = {"t": p_t, "p": planter, "site": site, "xy": (rec["plant"]["x"], rec["plant"]["y"])}
        if end == "Bomb defused":
            rec["defuse_t"] = round(min(p_t + 44, max(last + R.uniform(3, 7), p_t + 25)), 1)
            dead_by = {e["victim"] for e in events}
            defuser = next((p for p in sorted(players) if p[0] != att and p not in dead_by), None)
            defuse = {"t": rec["defuse_t"], "p": defuser, "xy": (rec["plant"]["x"] + 0.008, rec["plant"]["y"] - 0.006)}
    casts = []
    if inputs_on:
        for k, p_use in (("c", 0.55), ("q", 0.5), ("e", 0.7)):
            if R.random() < p_use:
                early = R.random() < (0.45 if k in setup else 0.03)  # set-up utility goes down in the buy phase
                casts.append({"k": k, "t": round(R.uniform(-22, -2) if early else R.uniform(2, 48), 1)})
        if ult:
            casts.append({"k": "x", "t": round(R.uniform(15, 60), 1)})
    death = next((e for e in events if e["victim"] == me), None)
    if death:
        casts = [c for c in casts if c["t"] <= death["t"]]
        here, kpos = spot(me, death["t"]), spot(death["killer"], death["t"])
        before = events[:events.index(death)]
        allies = 4 - sum(1 for e in before if e["victim"][0] == "a")
        facts = {"allies_alive": allies, "enemies_alive": 5 - sum(1 for e in before if e["victim"][0] == "e"),
                 "ally_m": round(R.uniform(3, 14.5), 1) if allies else None,  # _match isolates some
                 "killer_m": round(max(2.5, math.dist((here["x"], here["y"]), (kpos["x"], kpos["y"])) * 1000 / world["scale"]), 1)}
        if R.random() < 0.85:
            facts["facing"] = round(R.uniform(62, 150) if R.random() < 0.33 else R.uniform(3, 57))
        mine_before = [k for k in rec["kills"] if k["t"] <= death["t"]]
        if mine_before:
            facts["after_kill_s"] = round(death["t"] - mine_before[-1]["t"], 1)
        if inputs_on:
            facts["shot_2s"] = R.random() < 0.77
            if facts["shot_2s"]:
                facts["moving_last_shot"] = R.random() < p_move
            used = sorted(casts, key=lambda c: c["t"])
            facts.update(util_before=len(used), util_used="".join(sorted({c["k"] for c in used}, key="cqex".index)),
                         last_util_s=round(death["t"] - used[-1]["t"], 1) if used else None)
        rec["death"] = {"t": death["t"], "gt": round(gt + death["t"] * 1000), "weapon": death["weapon"], "by": agent_of[death["killer"]],
                        "kx": kpos["x"], "ky": kpos["y"], **here, "facts": facts}
        rec["traded"] = any(e["victim"] == death["killer"] and e["killer"][0] == "a" and 0 <= e["t"] - death["t"] <= 5
                            for e in events)
    if inputs_on:
        rec["abilities"] = sorted(casts, key=lambda c: c["t"])
    rec["kast"] = bool(rec["kills"]) or rec["assists"] > 0 or death is None or rec["traded"]
    dmg = {p: 0 for p in players}
    for e in events:
        dmg[e["killer"]] += R.randint(140, 190)
        if e.get("assist"):
            dmg[e["assist"]] += R.randint(40, 110)
    for p in players:
        dmg[p] += R.choice((0, 0, R.randint(10, 80)))
    return rec, {"plan": plan, "events": events, "plant": plant, "defuse": defuse, "gear": gear, "dmg": dmg,
                 "end": _round_end(end, events, plant, defuse)}


def _round_end(result, events, plant, defuse):
    """When the round was decided, as the round replay reads it (see games/valorant/tracks.py)."""
    if defuse and "defused" in result.lower():
        return defuse["t"]
    if plant and "detonated" in result.lower():
        return plant["t"] + 45
    if "expired" in result.lower():
        return 100
    return max([e["t"] for e in events] + [plant["t"] if plant else 0])


def _tracks(world, map_id, players, line_of, rounds, moves):
    """The round replay record (snapshot val_tracks:<match id>) in the shape games/valorant/tracks.py builds from Riot's
    match details: everyone's position and view at every kill, plant and defuse, the kill feed, gear and damage."""
    order = sorted(players, key=lambda p: (p[0] != "a", p != ("a", 0), -line_of[p]["score"]))
    idx = {p: i for i, p in enumerate(order)}
    areas, area_ids = [], {}

    def area(name):
        if name not in area_ids:
            area_ids[name] = len(areas)
            areas.append(name)
        return area_ids[name]

    xy1000 = lambda xy: [round(xy[0] * 1000, 1), round(xy[1] * 1000, 1)]
    out = []
    for rec, mv in zip(rounds, moves):
        plan, events = mv["plan"], mv["events"]
        pos = {}

        def fix(t, dead):
            living = [p for p in players if p not in dead]
            for p in living:
                x, y, a = plan.at(p, t)
                foes = [q for q in living if q[0] != p[0]]
                look = min(foes, key=lambda q: math.dist(plan.at(q, t)[:2], (x, y)), default=None)
                face = (angle((x, y), plan.at(look, t)[:2]) + R.randint(-25, 25)) % 360 if look else R.randrange(360)
                pos[(t, idx[p])] = [t, idx[p], *xy1000((x, y)), face, area(a)]

        feed, dead = [], set()
        for e in events:
            t = e["t"]
            fix(t, dead)
            k, v = plan.at(e["killer"], t), plan.at(e["victim"], t)
            pos[(t, idx[e["killer"]])][4] = angle(k[:2], v[:2])  # the killer faces the one they shot
            pos[(t, idx[e["victim"]])] = [t, idx[e["victim"]], *xy1000(v[:2]), None, area(v[2])]
            dead.add(e["victim"])
            feed.append([t, idx[e["killer"]], idx[e["victim"]], e["weapon"], *xy1000(v[:2])])
        plant = defuse = None
        if mv["plant"]:
            p_ = mv["plant"]
            fix(p_["t"], {e["victim"] for e in events if e["t"] <= p_["t"]})
            plant = {"t": p_["t"], "p": idx.get(p_["p"]), "site": p_["site"], "at": xy1000(p_["xy"])}
        if mv["defuse"]:
            d_ = mv["defuse"]
            fix(d_["t"], {e["victim"] for e in events if e["t"] <= d_["t"]})
            defuse = {"t": d_["t"], "p": idx.get(d_["p"]), "at": xy1000(d_["xy"])}
        eco = [None] * len(order)
        dmg = [0] * len(order)
        for p in players:
            eco[idx[p]] = mv["gear"][p]
            dmg[idx[p]] = mv["dmg"][p]
        out.append({"n": rec["n"], "won": rec["won"], "result": rec["end"], "side": rec["side"], "end": round(mv["end"], 2),
                    "pos": sorted(pos.values(), key=lambda q: (q[0], q[1])), "kills": feed, "plant": plant,
                    "defuse": defuse, "eco": eco, "dmg": dmg})
    roster = []
    for p in order:
        line = line_of[p]
        roster.append({"name": line["name"], "agent": line["agent"], "icon": line["agent_icon"], "team": line["team"],
                       **({"me": True} if line["me"] else {})})
    return {"v": 1, "map": map_id, "m": world["scale"], "facing": True,
            "spawn": {s: xy1000(xy) for s, xy in world["spawns"].items()}, "areas": areas, "players": roster, "rounds": out}


def _ability_summary(rounds, names):
    """The match's ability summary, as the VALORANT plugin builds it from your key presses (here they match Riot's
    counts)."""
    casts = [(r, a) for r in rounds for a in r.get("abilities") or []]
    check = {}
    for k in "cqex":
        n = sum(1 for _, a in casts if a["k"] == k)
        if n:
            off = R.random() < 0.15
            check[k] = {"riot": n, "timed": n + (1 if off else 0), "status": "close" if off else "exact"}
    firsts = [next((a["t"] for a in r["abilities"] if a["t"] >= 0), None) for r in rounds]
    firsts = [t for t in firsts if t is not None]
    deaths = [r for r in rounds if r["death"]]
    return {
        "names": names, "check": check, "status": "close" if any(c["status"] == "close" for c in check.values()) else "exact",
        "first_s": round(statistics.median(firsts), 1) if firsts else None,
        "buy_phase": sum(1 for _, a in casts if a["t"] < 0),
        "deaths": len(deaths), "deaths_no_util": sum(1 for r in deaths if not r["death"]["facts"].get("util_before")),
        "ult_rounds": [r["n"] + 1 for r in rounds if any(a["k"] == "x" for a in r["abilities"])],
        "per_slot": {k: {"rounds": sum(1 for r in rounds if any(a["k"] == k for a in r["abilities"])),
                         "median_t": round(statistics.median(ts), 1) if (ts := [a["t"] for _, a in casts if a["k"] == k and a["t"] >= 0])
                         else None} for k in check},
    }


def _deathmatch(base):
    """Free-for-all: no rounds, so no ACS, ADR or round data; placement is the result."""
    kills = {n: R.randint(14, 37) for n in [ME] + R.sample(NAMES, 13)}
    kills[max(kills, key=kills.get)] = 40  # first to 40 wins
    order = sorted(kills, key=lambda n: -kills[n])
    agents = R.sample(list(AGENTS), 14)
    board = [{"name": n, "me": n == ME, "team": "ally" if n == ME else "enemy", "party": False,
              "agent": base["agent"] if n == ME else agents[i], "agent_icon": base["agent_icon"] if n == ME
              else icon("agents", AGENTS[agents[i]]), "rank": None, "rank_icon": None, "kills": kills[n],
              "deaths": R.randint(18, 33), "assists": R.randint(0, 4), "score": kills[n] * 100, "acs": None, "adr": None,
              "hs_pct": None, "fk": 0} for i, n in enumerate(order)]
    me = board[order.index(ME)]
    return dict(base, length_sec=R.uniform(470, 600), kills=me["kills"], deaths=me["deaths"], assists=me["assists"],
                round_based=False, acs=None, adr=None, hs_pct=None, first_kills=0, won=None, rounds_won=None,
                rounds_lost=None, placement=order.index(ME) + 1, players=14, rr_change=None, rounds=[], scoreboard=board)


# ---------------- rank and career ----------------

def snapshots(val_matches, tracks, tier, rr, now):
    """Rank, Riot's record of every act, and each recent match's round replay."""
    comp = [m for m in val_matches if m["queue"] == "Competitive"]
    season_games, season_wins = len(comp[-24:]) + 17, sum(1 for m in comp[-24:] if m["won"]) + 9
    acts = []
    for i, (label, day) in enumerate(ACTS):
        last = i == len(ACTS) - 1
        games = season_games if last else R.randint(18, 72)
        t = tier if last else ACT_TIERS[i]
        peak = t if last else t + R.choice((0, 0, 1, 1, 2))
        acts.append({"act": label, "start": time.mktime(time.strptime(day, "%Y-%m-%d")), "games": games,
                     "wins": season_wins if last else round(games * R.uniform(0.46, 0.56)), "tier": t, "rank": TIERS[t],
                     "icon": tier_icon(t), "peak_tier": peak, "peak_rank": TIERS[peak], "rr": rr if last else R.randint(0, 99),
                     "leaderboard": None})

    def casual(most):
        out = []
        for a in acts[-9:]:
            games = R.randint(4, most)
            out.append({"act": a["act"], "start": a["start"], "games": games, "wins": round(games * R.uniform(0.44, 0.58))})
        return out

    starts = {m["match_id"]: m["start"] + m["length_sec"] + 300 for m in val_matches}
    return [
        {"game_id": VAL, "kind": "val_rank", "ts": now - 3600, "data": {
            "tier": tier, "rank": TIERS[tier], "icon": tier_icon(tier), "rr": rr, "season_wins": season_wins,
            "season_games": season_games, "leaderboard": None}},
        {"game_id": VAL, "kind": "val_career", "ts": now - 3600, "data": {"queues": {
            "competitive": acts, "unrated": casual(30), "swiftplay": casual(18)}}},
        *({"game_id": VAL, "kind": f"val_tracks:{mid}", "ts": starts[mid], "data": tr} for mid, tr in tracks.items()),
    ]
