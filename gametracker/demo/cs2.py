"""Counter-Strike 2 for the demo: matches live tracking (Game State Integration) would have recorded, the newest few as
downloaded demos would read (positions, utility, the full scoreboard and a round replay), and Steam's lifetime stats.

The demo matches are played on Saltmarsh, a made-up map: its radar is drawn here (a few corridors between two bomb
sites and the spawns) and saved where the CS2 plugin keeps its radars, so the page has a map without downloading one.
Players move along the map's corridors on a plan for each round: the Ts gather and hit one site, the CTs hold both
and rotate, and the round plays out to the result it was given.
"""
import base64
import heapq
import math
import os
import struct
import zlib

from .common import CS2, ME, NAMES, R, uid

MAP_RAW, MAP_NAME = "de_saltmarsh", "Saltmarsh"
SCALE = 4.4                         # game units per radar pixel (of 1024), like Valve's overview files
METRES = SCALE * 1024 * 0.0254      # the radar's width in metres
RUN = 215 / (SCALE * 1024)          # rifle running speed, radar widths a second
HZ = 4
SAMPLE = struct.Struct("<HHBBBB")
LOWER, FLASHED, BOMB = 1, 2, 4
DEMOS = 3                           # the newest matches come from downloaded demos

NODES = {"T Spawn": (0.50, 0.86), "Outside Long": (0.22, 0.72), "Long A": (0.16, 0.47), "Bombsite A": (0.22, 0.22),
         "Top of Mid": (0.50, 0.66), "Middle": (0.50, 0.50), "Short": (0.33, 0.35), "CT Mid": (0.50, 0.31),
         "CT Spawn": (0.50, 0.11), "Window": (0.65, 0.31), "Bombsite B": (0.78, 0.22), "Upper Tunnels": (0.80, 0.46),
         "Lower Tunnels": (0.80, 0.70)}
EDGES = [("T Spawn", "Outside Long"), ("Outside Long", "Long A"), ("Long A", "Bombsite A"), ("T Spawn", "Top of Mid"),
         ("Top of Mid", "Middle"), ("Middle", "Short"), ("Short", "Bombsite A"), ("Middle", "CT Mid"),
         ("CT Mid", "CT Spawn"), ("CT Spawn", "Bombsite A"), ("CT Spawn", "Bombsite B"), ("CT Mid", "Window"),
         ("Window", "Bombsite B"), ("T Spawn", "Lower Tunnels"), ("Lower Tunnels", "Upper Tunnels"),
         ("Upper Tunnels", "Bombsite B")]
BOXES = {"Bombsite A": (0.13, 0.14, 0.31, 0.30), "Bombsite B": (0.69, 0.14, 0.87, 0.30),
         "T Spawn": (0.41, 0.81, 0.59, 0.91), "CT Spawn": (0.42, 0.06, 0.58, 0.16)}
CORRIDOR = 0.032                    # half a corridor's width
# How the Ts hit each site: three on the main way in, one from the other side, and a lurker who joins late.
WAYS = {"A": {"main": ["Outside Long", "Long A"], "split": ["Top of Mid", "Middle", "Short"], "lurk": "Upper Tunnels"},
        "B": {"main": ["Lower Tunnels", "Upper Tunnels"], "split": ["Top of Mid", "Middle", "CT Mid", "Window"], "lurk": "Long A"}}
HOLDS = {"A": ["Bombsite A", "Bombsite A"], "mid": ["CT Mid"], "B": ["Bombsite B", "Bombsite B"]}
GUNS = {("t", "full"): ["AK-47", "AK-47", "AK-47", "AK-47", "AWP"], ("ct", "full"): ["M4A1-S", "M4A4", "M4A1-S", "AWP", "M4A4"],
        ("t", "half"): ["Galil AR", "MAC-10", "Galil AR", "Tec-9", "MAC-10"], ("ct", "half"): ["FAMAS", "MP9", "FAMAS", "MP9", "Five-SeveN"],
        ("t", "eco"): ["Glock-18", "P250", "Glock-18", "Tec-9", "Glock-18"], ("ct", "eco"): ["USP-S", "P250", "P2000", "USP-S", "Desert Eagle"],
        ("t", "pistol"): ["Glock-18"] * 4 + ["P250"], ("ct", "pistol"): ["USP-S"] * 3 + ["P2000", "P250"]}
EQUIP = {"pistol": (700, 1000), "eco": (200, 1400), "half": (1600, 3500), "full": (4200, 5800)}


def seed(sessions, now):
    """(match rows, snapshots) for CS2."""
    from ..games.cs2 import radar
    os.makedirs(radar.RADAR_DIR, exist_ok=True)
    with open(os.path.join(radar.RADAR_DIR, MAP_RAW + ".png"), "wb") as f:
        f.write(_radar_png())
    plan = []
    for g, s, e in sessions:
        if g != CS2:
            continue
        t = s + R.uniform(3, 8) * 60
        while t + 2400 < e:
            length = R.uniform(2100, 2700)
            plan.append(t)
            t += length + R.uniform(4, 9) * 60
    rows, snaps = [], []
    for i, t in enumerate(plan):
        if i >= len(plan) - DEMOS:
            m, tracks = _demo_match(t)
            mid = "cs2demo:" + uid().hex[:16]
            rows.append({"id": mid, "game_id": CS2, "ts": t, "data": m})
            snaps.append({"game_id": CS2, "kind": f"cs2_tracks:{mid}", "ts": t + m["length_sec"] + 600, "data": tracks})
        else:
            rows.append({"id": f"cs2:{int(t)}", "game_id": CS2, "ts": t, "data": _gsi_match(t)})
    snaps.append({"game_id": CS2, "kind": "cs2_lifetime", "ts": now - 86400 * 2, "data": _lifetime()})
    return rows, snaps


# ---------------- live tracking ----------------

def _gsi_match(t):
    """A match as CS2's Game State Integration records it: money, gear and kills per round, no positions."""
    from ..games.cs2.common import map_name
    raw = R.choice(("de_mirage", "de_inferno", "de_ancient", "de_nuke", "de_dust2", "de_anubis"))
    queue = R.choice(("Premier", "Premier", "Competitive"))
    side0, edge = R.choice(("ct", "t")), R.uniform(-0.08, 0.08)
    rounds, w, l, n, ot = [], 0, 0, 0, False
    while True:
        flip = "t" if side0 == "ct" else "ct"
        side = side0 if n < 12 else flip if n < 24 else side0 if (n - 24) // 3 % 2 == 0 else flip  # MR12, MR3 overtime
        won = R.random() < 0.5 + edge
        pistol = n in (0, 12)
        equip = R.randint(700, 1000) if pistol else R.choice((R.randint(200, 1400), R.randint(1600, 3500),
                                                              R.randint(4200, 5800), R.randint(4200, 5800)))
        kills = R.choices((0, 1, 2, 3, 4), (34, 36, 19, 8, 3))[0]
        end = R.choices(("eliminated", "bomb exploded", "bomb defused", "time ran out"), (62, 16, 14, 8))[0]
        t_won = (side == "t") == won
        if (end == "bomb exploded" and not t_won) or (end in ("bomb defused", "time ran out") and t_won):
            end = "eliminated"
        rounds.append({"n": n, "side": side, "won": won, "end": end,
                       "bomb": {"bomb exploded": "exploded", "bomb defused": "defused"}.get(end),
                       "money": 800 if pistol else R.randint(1400, 9000), "loadout": equip,
                       "buy": "pistol" if pistol else "eco" if equip < 1500 else "half" if equip < 3700 else "full",
                       "kills": kills, "hs": sum(R.random() < 0.45 for _ in range(kills)),
                       "damage": min(500, kills * R.randint(85, 110) + R.randint(0, 60)),
                       "survived": R.random() < (0.55 if won else 0.2)})
        w, l, n = w + won, l + (not won), n + 1
        if w == l == 12:
            ot = True
        if (not ot and max(w, l) == 13) or (ot and max(w, l) == 16) or (ot and w == l == 15):
            break
    k = sum(r["kills"] for r in rounds)
    mvps = sum(1 for r in rounds if r["won"] and r["kills"] >= 2)
    assists = R.randint(2, 7)
    return {"v": 1, "source": "gsi", "partial": False, "start": t, "length_sec": len(rounds) * R.uniform(100, 115),
            "map": map_name(raw), "map_raw": raw, "queue": queue, "rounds_won": w, "rounds_lost": l,
            "won": None if w == l else w > l, "kills": k, "deaths": sum(not r["survived"] for r in rounds),
            "assists": assists, "mvps": mvps, "score": 2 * k + assists + 2 * mvps,
            "adr": round(sum(r["damage"] for r in rounds) / len(rounds)),
            "hs_pct": round(100 * sum(r["hs"] for r in rounds) / k, 1) if k else None, "rounds": rounds}


def _lifetime():
    s = {"total_kills": 18450, "total_deaths": 17120, "total_kills_headshot": 8320, "total_damage_done": 2310500,
         "total_rounds_played": 21640, "total_shots_fired": 412300, "total_shots_hit": 76100, "total_wins": 10870,
         "total_mvps": 2290, "total_time_played": 642 * 3600, "last_match_kills": 21, "last_match_deaths": 17,
         "last_match_wins": 13, "last_match_damage": 2310, "last_match_mvps": 4}
    for w, k in (("ak47", 6240), ("m4a1", 2380), ("awp", 1460), ("deagle", 1210), ("glock", 980), ("hkp2000", 640),
                 ("famas", 520), ("galilar", 610), ("mp9", 470), ("mac10", 430), ("ump45", 290), ("p250", 310)):
        s[f"total_kills_{w}"] = k
        s[f"total_shots_{w}"] = k * R.randint(14, 22)
        s[f"total_hits_{w}"] = round(s[f"total_shots_{w}"] * R.uniform(0.16, 0.24))
    for mp, r in (("de_mirage", 5210), ("de_inferno", 4380), ("de_dust2", 3920), ("de_nuke", 2210), ("de_ancient", 2460),
                  ("de_anubis", 1870), ("de_vertigo", 1590)):
        s[f"total_rounds_map_{mp}"] = r
        s[f"total_wins_map_{mp}"] = round(r * R.uniform(0.46, 0.55))
    return s


# ---------------- the map ----------------

def _graph():
    g = {n: [] for n in NODES}
    for a, b in EDGES:
        d = math.dist(NODES[a], NODES[b])
        g[a].append((b, d))
        g[b].append((a, d))
    return g


GRAPH = _graph()


def _route(a, b):
    """The shortest way from node a to node b: the nodes after a, ending with b."""
    dist, prev, todo = {a: 0}, {}, [(0, a)]
    while todo:
        d, n = heapq.heappop(todo)
        if n == b:
            break
        for m, w in GRAPH[n]:
            if d + w < dist.get(m, 9):
                dist[m], prev[m] = d + w, n
                heapq.heappush(todo, (d + w, m))
    out = [b]
    while out[-1] != a:
        out.append(prev[out[-1]])
    return out[::-1][1:]


def area(xy):
    """The callout at a point: the box it's in, or the nearest node."""
    for name, (x0, y0, x1, y1) in BOXES.items():
        if x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1:
            return name
    return min(NODES, key=lambda n: math.dist(NODES[n], xy))


def _in_box(name, margin=0.025):
    x0, y0, x1, y1 = BOXES[name]
    return (R.uniform(x0 + margin, x1 - margin), R.uniform(y0 + margin, y1 - margin))


def _radar_png(size=512):
    """The made-up map's radar: corridors, two bomb sites with their letters, and both spawns, on transparency."""
    px = bytearray(size * size * 4)

    def fill(x0, y0, x1, y1, rgba):
        a, b = max(0, int(x0 * size)), min(size, int(x1 * size) + 1)
        row = bytes(rgba) * (b - a)
        for y in range(max(0, int(y0 * size)), min(size, int(y1 * size) + 1)):
            px[(y * size + a) * 4:(y * size + b) * 4] = row

    def corridor(p, q, w, rgba):
        x0, x1 = sorted((p[0], q[0]))
        y0, y1 = sorted((p[1], q[1]))
        dx, dy = q[0] - p[0], q[1] - p[1]
        ll = dx * dx + dy * dy
        for yi in range(max(0, int((y0 - w) * size)), min(size, int((y1 + w) * size) + 1)):
            for xi in range(max(0, int((x0 - w) * size)), min(size, int((x1 + w) * size) + 1)):
                x, y = (xi + 0.5) / size, (yi + 0.5) / size
                t = max(0.0, min(1.0, ((x - p[0]) * dx + (y - p[1]) * dy) / ll))
                if (x - p[0] - t * dx) ** 2 + (y - p[1] - t * dy) ** 2 <= w * w:
                    px[(yi * size + xi) * 4:(yi * size + xi) * 4 + 4] = bytes(rgba)

    edge, floor = (30, 35, 42, 255), (74, 82, 92, 255)
    for pad, colour in ((0.012, edge), (0, floor)):
        for a, b in EDGES:
            corridor(NODES[a], NODES[b], CORRIDOR + pad, colour)
        for name, (x0, y0, x1, y1) in BOXES.items():
            tint = {"T Spawn": (98, 84, 62, 255), "CT Spawn": (62, 78, 102, 255)}.get(name, (84, 92, 80, 255))
            fill(x0 - pad, y0 - pad, x1 + pad, y1 + pad, edge if pad else tint)
    glyphs = {"A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
              "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"]}
    for letter, site in (("A", "Bombsite A"), ("B", "Bombsite B")):
        x0, y0, x1, y1 = BOXES[site]
        cx, cy, cell = (x0 + x1) / 2, (y0 + y1) / 2, 0.009
        for j, line in enumerate(glyphs[letter]):
            for i, on in enumerate(line):
                if on == "1":
                    fill(cx + (i - 2.5) * cell, cy + (j - 3.5) * cell, cx + (i - 1.5) * cell - 0.001,
                         cy + (j - 2.5) * cell - 0.001, (150, 160, 140, 255))
    raw = b"".join(b"\x00" + bytes(px[y * size * 4:(y + 1) * size * 4]) for y in range(size))
    chunk = lambda kind, data: (struct.pack(">I", len(data)) + kind + data
                                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ---------------- a match from a demo file ----------------

class _Path:
    """One player's movement in a round: keyframes [(t, (x, y))] with straight runs between them."""

    def __init__(self, start, jitter):
        self.kf = [(0.0, start)]
        self.j = jitter

    def go(self, nodes, speed=RUN, pause=0.0):
        t, at = self.kf[-1]
        t += pause
        if pause:
            self.kf.append((t, at))
        for n in nodes:
            to = n if isinstance(n, tuple) else (NODES[n][0] + self.j[0], NODES[n][1] + self.j[1])
            t += math.dist(at, to) / speed
            self.kf.append((t, to))
            at = to
        return t

    def hold(self, until):
        t, at = self.kf[-1]
        if until > t:
            self.kf.append((until, at))

    def cut(self, t):
        """Everything after t is replaced by what comes next (a rotation)."""
        at = self.at(t)
        self.kf = [k for k in self.kf if k[0] < t] + [(t, at)]

    def at(self, t):
        kf = self.kf
        if t <= kf[0][0]:
            return kf[0][1]
        for (t0, a), (t1, b) in zip(kf, kf[1:]):
            if t <= t1:
                w = (t - t0) / (t1 - t0) if t1 > t0 else 1
                return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w)
        return kf[-1][1]

    def moving(self, t):
        a, b = self.at(t - 0.25), self.at(t + 0.25)
        return math.dist(a, b) > 0.004, a, b


def _yaw(a, b):
    """Degrees from a to b as the game measures them (radar y points down, the game's y up)."""
    return math.degrees(math.atan2(-(b[1] - a[1]), b[0] - a[0])) % 360


def _buy(lost_last, lost_two, pistol, after_pistol):
    if pistol:
        return "pistol"
    if after_pistol:
        return "eco" if lost_last and R.random() < 0.75 else "full" if not lost_last else "half"
    if lost_last and lost_two:
        return R.choices(("eco", "half", "full"), (30, 25, 45))[0]
    if lost_last:
        return R.choices(("eco", "half", "full"), (15, 30, 55))[0]
    return "full" if R.random() < 0.9 else "half"


def _demo_match(start):
    """A match as games/cs2/demo.py reads it from a downloaded demo, and its round replay (games/cs2/tracks.py)."""
    from ..games.cs2.demo import MATCH_VERSION
    names = [ME.split("#")[0]] + [n.split("#")[0] for n in R.sample(NAMES, 9)]
    team = {i: "ally" if i < 5 else "enemy" for i in range(10)}
    me = 0
    side0 = R.choice(("ct", "t"))
    edge = R.uniform(-0.06, 0.08)
    tally = {i: {"k": 0, "d": 0, "a": 0, "hs": 0, "dmg": 0, "fk": 0, "mvp": 0} for i in range(10)}
    rounds, replay, results = [], [], []
    w = l = n = 0
    shots_sum = {"engagements": 0, "moving_first": 0, "long_bursts": 0}
    while True:
        my_side = side0 if n < 12 else ("t" if side0 == "ct" else "ct")
        if n >= 24:
            my_side = side0 if (n - 24) // 3 % 2 == 0 else ("t" if side0 == "ct" else "ct")
        pistol = n in (0, 12)
        lost = [not r for r in results]
        mine = _buy(lost and lost[-1], len(lost) > 1 and lost[-1] and lost[-2], pistol, n in (1, 13))
        theirs = _buy(results and results[-1], len(results) > 1 and results[-1] and results[-2], pistol, n in (1, 13))
        bonus = {("full", "eco"): 0.3, ("full", "half"): 0.15, ("half", "eco"): 0.1}
        won = R.random() < 0.5 + edge + bonus.get((mine, theirs), 0) - bonus.get((theirs, mine), 0)
        rec, rp = _round(n, my_side, won, mine, theirs, names, team, me, tally, shots_sum)
        rounds.append(rec)
        replay.append(rp)
        results.append(won)
        w, l, n = w + won, l + (not won), n + 1
        if (max(w, l) == 13 and min(w, l) < 12) or max(w, l) == 16 or w == l == 15:  # MR12, then MR3 overtime
            break
    nr = len(rounds)
    sides = {i: ("ally" if i < 5 else "enemy") for i in range(10)}
    board = []
    for i in range(10):
        t = tally[i]
        board.append({"name": names[i], "me": i == me, "team": sides[i], "party": False, "agent": None,
                      "agent_icon": None, "rank": None, "rank_icon": None, "kills": t["k"], "deaths": t["d"],
                      "assists": t["a"], "score": 2 * t["k"] + t["a"] + 2 * t["mvp"], "mvps": t["mvp"], "acs": None,
                      "adr": round(t["dmg"] / nr), "hs_pct": round(100 * t["hs"] / t["k"], 1) if t["k"] else None,
                      "fk": t["fk"]})
    board.sort(key=lambda x: (-x["kills"], x["deaths"]))
    you = next(x for x in board if x["me"])
    length = round(sum(rp["len"] / HZ for rp in replay) + nr * 15)
    m = {"v": MATCH_VERSION, "source": "demo", "demo": f"match730_{R.getrandbits(40):012d}.dem",
         "shots": dict(shots_sum, bursts=shots_sum["engagements"], source="demo") if shots_sum["engagements"] else None,
         "start": start, "start_exact": True, "length_sec": length, "map": MAP_NAME, "map_raw": MAP_RAW,
         # Premier, not the "Competitive / Premier" a demo file says: these were played while the tracker ran, and a
         # demo that replaces a live-tracked match takes its queue (games/cs2/matches.py), so they list with the rest.
         "map_icon": f"/radar/{MAP_RAW}.png", "map_icon_lower": None, "queue": "Premier",
         "rounds_won": w, "rounds_lost": l, "won": None if w == l else w > l, "kills": you["kills"],
         "deaths": you["deaths"], "assists": you["assists"], "mvps": you["mvps"], "score": you["score"],
         "adr": you["adr"], "hs_pct": you["hs_pct"], "rounds": rounds, "scoreboard": board}
    weapons = [""]
    for rp in replay:
        for wpn in rp["weapons"]:
            if wpn not in weapons:
                weapons.append(wpn)
    out_rounds, box = [], [1.0, 1.0, 0.0, 0.0]
    for rp in replay:
        rp["pack"](weapons, box)
        out_rounds.append({k: v for k, v in rp.items() if k not in ("pack", "weapons")})
    tracks = {"v": 1, "hz": HZ, "unit": round(1000 / (SCALE * 1024), 4),
              "players": [{"name": names[i], "me": i == me} for i in range(10)], "weapons": weapons,
              "box": [int(max(0, min(1, v)) * 1000) for v in box], "rounds": out_rounds}
    return m, tracks


def _round(n, my_side, won, mine, theirs, names, team, me, tally, shots_sum):
    """One round: (its record in the match, its round replay record)."""
    side_of = {i: my_side if team[i] == "ally" else ("t" if my_side == "ct" else "ct") for i in range(10)}
    buy_of = {i: mine if team[i] == "ally" else theirs for i in range(10)}
    ts = [i for i in range(10) if side_of[i] == "t"]
    cts = [i for i in range(10) if side_of[i] == "ct"]
    t_won = (my_side == "t") == won
    result = R.choices(("eliminated", "bomb exploded") if t_won else ("eliminated", "bomb defused", "time ran out"),
                       (70, 30) if t_won else (60, 28, 12))[0]
    planted = result in ("bomb exploded", "bomb defused")
    site = R.choice("AB")
    other = "B" if site == "A" else "A"
    te = R.uniform(24, 50)          # the Ts go in
    paths, gun = {}, {}
    for k, i in enumerate(ts):
        gun[i] = GUNS[("t", buy_of[i])][k]
        paths[i] = _Path(_in_box("T Spawn", 0.03), (R.uniform(-0.012, 0.012), R.uniform(-0.012, 0.012)))
    for k, i in enumerate(cts):
        gun[i] = GUNS[("ct", buy_of[i])][k]
        paths[i] = _Path(_in_box("CT Spawn", 0.03), (R.uniform(-0.012, 0.012), R.uniform(-0.012, 0.012)))
    # Ts: three on the main way, one from the other side, a lurker
    jobs = ["main", "main", "main", "split", "lurk"]
    R.shuffle(jobs)
    job = dict(zip(ts, jobs))
    target = {}
    for i in ts:
        way = WAYS[site]
        if job[i] == "lurk":
            paths[i].go(_route("T Spawn", way["lurk"]), pause=R.uniform(0, 2))
            paths[i].hold(te + R.uniform(4, 9))
            target[i] = _in_box(SITES[site])
            paths[i].go(_route(way["lurk"], SITES[site])[:-1] + [target[i]])
        else:
            stage = way[job[i]]
            paths[i].go(stage, pause=R.uniform(0, 2))
            paths[i].hold(te + R.uniform(-1, 2))
            target[i] = _in_box(SITES[site])
            paths[i].go([target[i]])
    # CTs: two on each site, one in mid
    posts = ["A", "A", "mid", "B", "B"]
    R.shuffle(posts)
    post = dict(zip(cts, posts))
    for i in cts:
        spot = _in_box(SITES[post[i]]) if post[i] != "mid" else NODES["CT Mid"]
        paths[i].go(_route("CT Spawn", "CT Mid")[:-1] + [spot] if post[i] == "mid" else [spot], pause=R.uniform(0, 1.5))
    arrive = te + 4
    # the deaths, in order: early picks, the fight on the site, the retake
    deaths = []
    t_dead = 5 if result == "eliminated" and not t_won else R.randint(3, 5) if result == "bomb defused" else \
        R.randint(1, 3) if result == "time ran out" else R.randint(0, 3)
    ct_dead = 5 if result == "eliminated" and t_won else R.randint(1, 4) if result == "bomb exploded" else R.randint(0, 3)
    order = ["t"] * t_dead + ["ct"] * ct_dead
    R.shuffle(order)
    if result == "eliminated":  # the losers' last death ends the round
        loser = "ct" if t_won else "t"
        order.remove(loser)
        order.append(loser)
    tp = arrive + R.uniform(6, 12) if planted else None
    clock = arrive - R.uniform(2, 6)
    if R.random() < 0.35 and order:
        clock = R.uniform(12, te - 4)  # an early pick
    for s in order:
        deaths.append([clock, s])
        clock += R.uniform(0.6, 4.5) if clock < arrive + 6 else R.uniform(2, 7)
        if planted and tp and clock > tp - 1 and clock < tp + 6:
            clock = tp + R.uniform(6, 14)  # the retake comes after the plant
    if result == "time ran out":
        for d in deaths:
            d[0] = min(d[0], 100)
    if planted and deaths and result == "bomb defused" and deaths[-1][0] < tp:
        tp = max(arrive + 2, deaths[-1][0] - 3)
    # CTs rotate to the site once it's hit
    for i in cts:
        if post[i] in (other, "mid") and R.random() < 0.8:
            when = arrive + R.uniform(0, 4)
            paths[i].cut(when)
            here = area(paths[i].at(when))
            way = _route(here if here in NODES else "CT Spawn", SITES[site])
            paths[i].go(way[:-1] + [_in_box(SITES[site])])
    alive = set(range(10))
    died, kills, shots, feed = {}, [], [], []
    hp = {i: [(0, 100)] for i in range(10)}
    for t, s in sorted(deaths):
        victims = [i for i in alive if side_of[i] == s]
        killers = [i for i in alive if side_of[i] != s]
        if not victims or not killers:
            continue
        near = lambda i, pool: min(math.dist(paths[i].at(t), paths[j].at(t)) for j in pool)
        v = R.choices(victims, [1 / (0.04 + near(i, killers)) for i in victims])[0]
        k = min(killers, key=lambda j: math.dist(paths[j].at(t), paths[v].at(t)) + R.uniform(0, 0.08))
        died[v] = (t, k)
        alive.discard(v)
        hs = R.random() < 0.42
        kills.append((t, k, v, gun[k], hs))
        hp[v].append((t - 0.7, R.randint(25, 70)))
        if R.random() < 0.5:
            hp[k].append((t - 0.4, R.randint(30, 95)))
        for q in range(R.randint(2, 6)):
            shots.append((t - R.uniform(0, 0.9), k))
        for q in range(R.randint(0, 3)):
            shots.append((t - R.uniform(0.2, 1.2), v))
    # the bomb: carried by a T who lives to plant it (or anyone, then dropped where they died)
    t_alive_at = lambda i, t: i not in died or died[i][0] > t
    carrier = next((i for i in ts if tp is None or t_alive_at(i, tp)), ts[0])
    plant, bomb, defuser = None, {}, None
    if planted:
        when = {i: max(tp, max(t for t, _ in paths[i].kf) + 3.2) for i in ts}  # on the site, then 3 s to plant
        live_ts = [i for i in ts if t_alive_at(i, when[i])]
        if not live_ts:
            planted, result = False, "eliminated"
        else:
            carrier = min(live_ts, key=lambda i: when[i])
            spot, tp = target[carrier], when[carrier]
            plant = {"t": round(tp, 2), "x": round(spot[0], 4), "y": round(spot[1], 4), "site": site}
            bomb["plant"] = plant
    end = None
    if result == "bomb exploded":
        end = tp + 40
        bomb["exploded"] = round(end, 2)
    elif result == "bomb defused":
        live_cts = [i for i in cts if i not in died]
        defuser = live_cts[0] if live_cts else None
        if defuser is None:
            result, end = "bomb exploded", tp + 40  # nobody left to defuse it
            bomb["exploded"] = round(end, 2)
        else:
            kit = R.random() < 0.7
            start = max(tp + 8, max([d[0] for d in died.values()] + [0]) + 1)
            paths[defuser].cut(start - 4)
            paths[defuser].go([(plant["x"] + 0.01, plant["y"] + 0.01)], speed=RUN * 1.2)
            start = max(start, max(t for t, _ in paths[defuser].kf))
            paths[defuser].hold(start + 11)
            bomb["defusing"] = [[round(start, 2), defuser, 1 if kit else 0]]
            end = start + (5 if kit else 10)
            bomb["defused"] = round(end, 2)
    elif result == "time ran out":
        end = 115.0
    else:
        end = max([d[0] for d in died.values()] + [arrive + 5])
    if carrier in died and not planted:
        t, _ = died[carrier]
        x, y = paths[carrier].at(t)
        bomb["drops"] = [[round(t, 2), round(x, 4), round(y, 4)]]
    # utility: the Ts' smokes and flashes on the hit, the CTs' molotov on the way in
    nades = []

    def throw(by, k, t1, to, last):
        if by in died and died[by][0] <= t1 - 1.5:
            return
        frm = paths[by].at(t1 - 1.4)
        pts = []
        for j in range(8):
            u = j / 7
            pts += [int(round((frm[0] + (to[0] - frm[0]) * u) * 1000)), int(round((frm[1] + (to[1] - frm[1]) * u) * 1000))]
        nades.append({"k": k, "by": by, "t0": round(t1 - 1.4, 2), "t1": round(t1, 2), "t2": round(t1 + last, 2),
                      "x": round(to[0], 4), "y": round(to[1], 4), "p": pts})

    x0, y0, x1, y1 = BOXES[SITES[site]]
    entries = [(x0 + 0.02, y0 + 0.015), (x1 - 0.02, y0 + 0.015)]
    tt = [i for i in ts if job[i] != "lurk"]
    for k, by in enumerate(tt[:2]):
        throw(by, "smoke", te - 1 + k, entries[k], 18)
    if len(tt) > 2:
        throw(tt[2], "flash", arrive - 1, ((x0 + x1) / 2, (y0 + y1) / 2), 0)
    if mine != "eco" or my_side == "ct":
        anchors = [i for i in cts if post[i] == site]
        if anchors:
            throw(anchors[0], "molotov", arrive - 2, paths[tt[0]].at(arrive - 2) if tt else NODES["Middle"], 7)
    if planted and tp:
        smoke_by = [i for i in ts if t_alive_at(i, tp + 5)]
        if smoke_by:
            throw(smoke_by[0], "smoke", tp + 4, (plant["x"] + R.uniform(-0.03, 0.03), plant["y"] + 0.05), 18)
    nades.sort(key=lambda g: g["t0"])
    flashed = {}
    for g in nades:
        if g["k"] == "flash":
            for i in range(10):
                if t_alive_at(i, g["t1"]) and math.dist(paths[i].at(g["t1"]), (g["x"], g["y"])) < 0.07:
                    flashed.setdefault(i, []).append((g["t1"], g["t1"] + R.uniform(1.2, 2.4)))
    # the round's record in the match (from your side)
    last = end + 5
    count = int(last * HZ) + 1
    my_death = died.get(me)
    pos = lambda i, t: paths[i].at(t)
    dist_m = lambda a, b: round(math.dist(a, b) * METRES, 1)
    my_kills = [(t, k, v, wpn, hs) for t, k, v, wpn, hs in kills if k == me]
    rel = lambda i: "me" if i == me else team[i]
    rec_kills = []
    for t, k, v, wpn, hs in my_kills:
        a, b = pos(me, t), pos(v, t)
        rec_kills.append({"t": round(t, 1), "weapon": wpn, "victim": names[v], "hs": hs, "vx": round(b[0], 4),
                          "vy": round(b[1], 4), "x": round(a[0], 4), "y": round(a[1], 4), "area": area(a)})
    death = None
    if my_death:
        t, k = my_death
        a, b = pos(me, t), pos(k, t)
        allies = [i for i in range(10) if team[i] == "ally" and i != me and t_alive_at(i, t + 0.01)]
        enemies = [i for i in range(10) if team[i] == "enemy" and t_alive_at(i, t + 0.01)]
        moving, p0, p1 = paths[me].moving(t)
        facing_yaw = _yaw(p0, p1) if moving else _yaw(a, b) + R.uniform(-80, 80)
        fired = [st for st, by in shots if by == me and t - 2 <= st <= t]
        facts = {"allies_alive": len(allies), "enemies_alive": len(enemies),
                 "ally_m": min((dist_m(a, pos(i, t)) for i in allies), default=None), "killer_m": dist_m(a, b),
                 "facing": round(abs((facing_yaw - _yaw(a, b) + 180) % 360 - 180)), "shot_2s": bool(fired)}
        if fired:
            facts["moving_last_shot"] = moving
        before = [x["t"] for x in rec_kills if x["t"] <= t]
        if before:
            facts["after_kill_s"] = round(t - max(before), 1)
        hs = next(h for tt_, kk, vv, _, h in kills if vv == me)
        death = {"t": round(t, 1), "by": names[k], "weapon": gun[k], "hs": hs, "x": round(a[0], 4), "y": round(a[1], 4),
                 "area": area(a), "kx": round(b[0], 4), "ky": round(b[1], 4), "facts": facts}
    traded = bool(my_death) and any(v == my_death[1] and 0 <= t - my_death[0] <= 5 for t, k, v, _, _ in kills)
    assists = sum(1 for t, k, v, _, _ in kills if k != me and team[k] == "ally" and R.random() < 0.25)
    for t, k, v, _, hs in kills:
        tally[k]["k"] += 1
        tally[k]["hs"] += hs
        tally[k]["dmg"] += R.randint(90, 115)
        tally[v]["d"] += 1
    if kills:
        tally[kills[0][1]]["fk"] += 1
    for i in range(10):
        tally[i]["dmg"] += R.randint(0, 45)
    tally[me]["a"] += assists
    for i in range(10):
        if i != me and R.random() < 0.12:
            tally[i]["a"] += 1
    win_team = "ally" if won else "enemy"
    best = max((i for i in range(10) if team[i] == win_team), key=lambda i: sum(1 for x in kills if x[1] == i))
    tally[best]["mvp"] += 1
    gear = {i: R.randint(*EQUIP[buy_of[i]]) for i in range(10)}
    my_dmg = sum(R.randint(90, 110) for _ in my_kills) + R.randint(0, 45)
    plant_rec = None
    if plant:
        plant_rec = {"site": site, "t": plant["t"], "x": plant["x"], "y": plant["y"], "area": SITES[site]}
    utility = [{"type": g["k"], "t": g["t1"], "x": g["x"], "y": g["y"], "area": area((g["x"], g["y"]))}
               for g in nades if g["by"] == me]
    rec = {"n": n, "side": my_side, "won": won, "end": result, "loadout": gear[me],
           "money": R.randint(400, 9000) if n not in (0, 12) else 800,
           "team_loadout": round(sum(gear[i] for i in range(10) if team[i] == "ally") / 5),
           "enemy_loadout": round(sum(gear[i] for i in range(10) if team[i] == "enemy") / 5),
           "buy": mine, "enemy_buy": theirs, "weapon": None, "kills": rec_kills, "death": death,
           "assists": assists, "traded": traded, "damage": my_dmg, "survived": my_death is None,
           "fk": bool(kills) and kills[0][1] == me, "fd": bool(kills) and kills[0][2] == me, "plant": plant_rec,
           "utility": utility,
           "feed": [{"t": round(t, 1), "killer": names[k], "ks": rel(k), "victim": names[v], "vs": rel(v),
                     "weapon": wpn, "hs": hs} for t, k, v, wpn, hs in kills]}
    rec["kast"] = bool(rec["kills"]) or assists > 0 or my_death is None or traded
    mine_fights = [k for k in kills if me in (k[1], k[2])]
    for t, k, v, _, _ in mine_fights:
        shots_sum["engagements"] += 1
        shots_sum["moving_first"] += paths[me].moving(t - 0.6)[0]
        shots_sum["long_bursts"] += R.random() < 0.15
    # the replay's record: everyone four times a second
    weapons = sorted({gun[i] for i in range(10)} | {"C4"})

    def pack(table, box):
        at = [[pos(i, s / HZ) for s in range(count + 1)] for i in range(10)]
        out = bytearray()
        for i in range(10):
            buf = bytearray(SAMPLE.size * count)
            foes_of = [j for j in range(10) if side_of[j] != side_of[i]]
            for s in range(count):
                t = s / HZ
                if i in died and died[i][0] <= t:
                    continue
                x, y = at[i][s]
                box[0], box[1], box[2], box[3] = min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)
                p0, p1 = at[i][max(0, s - 1)], at[i][s + 1]
                foes = [j for j in foes_of if t_alive_at(j, t)]
                near = min(foes, key=lambda j: math.dist(at[j][s], (x, y)), default=None)
                if near is not None and math.dist(at[near][s], (x, y)) < 0.22:
                    yaw = _yaw((x, y), at[near][s])
                elif math.dist(p0, p1) > 0.004:
                    yaw = _yaw(p0, p1)
                else:
                    yaw = _yaw((x, y), NODES["Middle"])
                health = 100
                for ht, hv in hp[i]:
                    if ht <= t:
                        health = hv
                flags = (FLASHED if any(a <= t <= b for a, b in flashed.get(i, ())) else 0)
                holding = gun[i]
                if i == carrier and side_of[i] == "t" and (plant is None or t < plant["t"]):
                    flags |= BOMB
                    if plant and plant["t"] - 3.2 <= t:
                        holding = "C4"
                SAMPLE.pack_into(buf, SAMPLE.size * s, int(round(x * 65535)), int(round(y * 65535)),
                                 int(round(yaw / 360 * 256)) % 256, max(1, min(100, health)), flags,
                                 table.index(holding) if holding in table else 0)
            out += buf
        rp["d"] = base64.b64encode(zlib.compress(bytes(out), 9)).decode()

    rp = {"n": n, "len": count, "end": round(end, 2), "sides": [side_of[i] for i in range(10)], "d": "",
          "kills": [[round(t, 2), k, v, wpn, 1 if hs else 0, round(pos(v, t)[0], 4), round(pos(v, t)[1], 4)]
                    for t, k, v, wpn, hs in kills],
          "shots": [x for st, by in sorted(shots) if 0 <= st for x in (int(round(st * 16)), by)],
          "nades": nades, "bomb": bomb or None, "weapons": weapons, "pack": pack}
    return rec, rp


SITES = {"A": "Bombsite A", "B": "Bombsite B"}
