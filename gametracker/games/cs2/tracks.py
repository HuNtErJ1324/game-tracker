"""Everyone's movement in a CS2 demo, packed for the round replay on the match page (gaming PC).

For every round, from the end of freeze time until a few seconds after the round is decided:

- where each player was four times a second, with view direction, health, the weapon in hand and whether they were
  flashed, carrying the bomb or on the map's lower level;
- kills, shots, each grenade's flight and what it did, and the bomb (dropped, planted, defused or exploded).

It is stored as its own record (snapshot kind `cs2_tracks:<match id>`), not in the match: it is large, and only the
match page reads it.
"""
import base64
import bisect
import struct
import zlib

from .demo import GUNLESS, TICKRATE, _records, _sid, weapon_name

VERSION = 1
HZ = 4                       # samples a second
STEP = TICKRATE // HZ
AFTER_END = 5                # seconds kept after the round is decided
NADE_STEP = 8                # ticks between the points of a grenade's flight
SMOKE_SEC, FIRE_SEC = 22, 7  # how long they last, when the demo has no end for one
MIN_BLIND = 1.0              # shorter flashes barely affect a player: not shown
PROJECTILES = {"CSmokeGrenadeProjectile": "smoke", "CFlashbangProjectile": "flash", "CHEGrenadeProjectile": "he",
               "CMolotovProjectile": "molotov"}
LANDED = {"smokegrenade_detonate": "smoke", "flashbang_detonate": "flash", "hegrenade_detonate": "he",
          "inferno_startburn": "molotov"}
ENDED = {"smoke": ("smokegrenade_expired", SMOKE_SEC), "molotov": ("inferno_expire", FIRE_SEC)}
LOWER, FLASHED, BOMB = 1, 2, 4  # sample flags
SAMPLE = struct.Struct("<HHBBBB")  # x, y (0..65535 across the radar), yaw (0..255), health (0: dead), flags, weapon
KNIVES = ("knife", "bayonet", "karambit", "daggers")
HELD = {"C4 Explosive": "C4", "High Explosive Grenade": "HE grenade", "Incendiary Grenade": "Incendiary",
        "Smoke Grenade": "Smoke", "Decoy Grenade": "Decoy", "Zeus x27": "Zeus"}


def _held(name):
    """The weapon in hand as the demo names it, tidied: every knife skin is a knife."""
    if not isinstance(name, str) or not name:
        return ""
    if any(k in name.lower() for k in KNIVES):
        return "Knife"
    return HELD.get(name, name)


def _events(p, name, **kw):
    """One kind of event from the demo; none when the demo has no such event."""
    try:
        return _records(p.parse_event(name, **kw))
    except Exception:
        return []


def _u16(rel):
    return max(0, min(65535, int(round(rel * 65535))))


def build(p, me, windows, spot, scale, deaths, rounds):
    """The replay record of a parsed demo, or None when the map has no radar data.

    `windows` are the rounds as (freeze-end tick, round-end tick, end event), `spot` projects a position onto the
    radar, `deaths` are the demo's kills and `rounds` the match's round records (for where the bomb was planted)."""
    if not scale or spot(0, 0)["x"] is None:
        return None
    starts = sorted(int(e["tick"]) for e in _events(p, "round_start"))
    spans = []  # per round: the first and last tick kept
    for i, (st, en, _) in enumerate(windows):
        last = en + AFTER_END * TICKRATE
        nxt = next((s for s in starts if s > en), None)  # players are moved back to spawn here
        if nxt is not None:
            last = min(last, nxt - 1)
        if i + 1 < len(windows):
            last = min(last, windows[i + 1][0] - 1)
        spans.append((st, max(last, en)))
    span_starts = [s[0] for s in spans]

    def round_of(tick):
        i = bisect.bisect_right(span_starts, tick) - 1
        return i if i >= 0 and tick <= spans[i][1] else None

    sec = lambda tick, i: round((tick - spans[i][0]) / TICKRATE, 2)
    where, counts = {}, []
    for i, (st, last) in enumerate(spans):
        n = 0
        for n, tick in enumerate(range(st, last + 1, STEP), 1):
            where[tick] = (i, n - 1)
        counts.append(n)

    players, index = [], {}

    def player(sid, name=None):
        key = _sid(sid) or (f"bot:{name}" if name else None)
        if key is None:
            return -1
        if key not in index:
            if name is None:
                return -1  # never seen on the map
            index[key] = len(players)
            players.append({"name": str(name), "me": key == me})
        return index[key]

    blind = {}  # player key -> (starts, ends) of the times they were flashed, in ticks
    for e in sorted(_events(p, "player_blind"), key=lambda e: e["tick"]):
        dur = e.get("blind_duration") or 0
        key = _sid(e.get("user_steamid"))
        if key and dur >= MIN_BLIND:
            s, t = blind.setdefault(key, ([], []))
            s.append(e["tick"])
            t.append(max(e["tick"] + dur * TICKRATE, t[-1] if t else 0))

    def flashed(key, tick):
        s, t = blind.get(key) or ((), ())
        j = bisect.bisect_right(s, tick) - 1
        return j >= 0 and tick <= t[j]

    weapons, weapon_at = [""], {"": 0}
    props = ["X", "Y", "Z", "yaw", "health", "is_alive", "team_num", "active_weapon_name", "inventory", "name"]
    df = p.parse_ticks(props, ticks=sorted(where))
    cols = [df[c].tolist() for c in ("tick", "steamid", *props)]
    data, sides = {}, [dict() for _ in spans]  # (round, player) -> packed samples; per round: player -> "t" | "ct"
    box = [1.0, 1.0, 0.0, 0.0]  # the part of the radar anyone stood on: the page zooms to it
    for tick, sid, x, y, z, yaw, hp, alive, team, held, inventory, name in zip(*cols):
        at = where.get(tick)
        idx = player(sid, name)
        if at is None or idx < 0:
            continue
        i, k = at
        side = {2: "t", 3: "ct"}.get(team)
        if side is None:
            continue  # spectating or not on a team yet
        sides[i].setdefault(idx, side)
        if not alive or not hp or x != x or y != y:
            continue  # the sample stays all zero: dead
        at_ = spot(x, y, z)
        box = [min(box[0], at_["x"]), min(box[1], at_["y"]), max(box[2], at_["x"]), max(box[3], at_["y"])]
        w = _held(held)
        if w not in weapon_at and len(weapons) < 255:
            weapon_at[w] = len(weapons)
            weapons.append(w)
        flags = ((LOWER if at_.get("lower") else 0) | (FLASHED if flashed(_sid(sid), tick) else 0)
                 | (BOMB if "C4 Explosive" in (inventory if inventory is not None else ()) else 0))
        buf = data.get((i, idx))
        if buf is None:
            buf = data[(i, idx)] = bytearray(SAMPLE.size * counts[i])
        SAMPLE.pack_into(buf, SAMPLE.size * k, _u16(at_["x"]), _u16(at_["y"]), int(round((yaw or 0) % 360 / 360 * 256)) % 256,
                         max(1, min(100, int(hp))), flags, weapon_at.get(w, 0))

    out = []
    for i, (st, last) in enumerate(spans):
        empty = bytes(SAMPLE.size * counts[i])
        packed = b"".join(bytes(data.get((i, idx)) or empty) for idx in range(len(players)))
        out.append({"n": i, "len": counts[i], "end": sec(windows[i][1], i),
                    "sides": [sides[i].get(idx) for idx in range(len(players))],
                    "d": base64.b64encode(zlib.compress(packed, 9)).decode(),
                    "kills": [], "shots": [], "nades": [], "bomb": None})

    for k in sorted(deaths, key=lambda k: k["tick"]):
        i = round_of(k["tick"])
        victim = player(k.get("user_steamid"))
        if i is None or victim < 0:
            continue
        v = spot(k.get("user_X"), k.get("user_Y"))
        out[i]["kills"].append([sec(k["tick"], i), player(k.get("attacker_steamid")), victim, weapon_name(k.get("weapon")) or "",
                                1 if k.get("headshot") else 0, v["x"], v["y"]])

    for f in sorted(_events(p, "weapon_fire"), key=lambda f: f["tick"]):  # flat pairs: sixteenths of a second, player
        i, idx = round_of(f["tick"]), player(f.get("user_steamid"))
        if i is not None and idx >= 0 and not any(g in str(f.get("weapon") or "") for g in GUNLESS):
            out[i]["shots"] += [int(round((f["tick"] - spans[i][0]) * 16 / TICKRATE)), idx]

    _grenades(p, out, spans, round_of, sec, player, spot)
    _bomb(p, out, rounds, round_of, sec, player, spot)
    return {"v": VERSION, "hz": HZ, "unit": round(1000 / (scale * 1024), 4), "players": players, "weapons": weapons,
            "box": [int(max(0, min(1, v)) * 1000) for v in box] if box[0] <= box[2] else None, "rounds": out}


def _grenades(p, out, spans, round_of, sec, player, spot):
    """Each thrown grenade: who threw it, its flight as points on the radar, where it landed and how long it lasted.

    {"k": smoke|flash|he|molotov, "by": player, "t0": thrown, "t1": landed, "t2": gone, "x", "y": where it landed,
     "p": [x, y, ...] the flight in thousandths of the radar, evenly spaced from t0 to t1}. "dud" marks one that
    never went off (a molotov put out in the air, or the round was over first)."""
    g = p.parse_grenades()
    g = g[g["grenade_type"].isin(list(PROJECTILES))].dropna(subset=["x", "y"]).sort_values(["grenade_entity_id", "tick"])
    flights, cur = [], None
    for ent, tick, kind, sid, x, y in zip(*(g[c].tolist() for c in ("grenade_entity_id", "tick", "grenade_type", "steamid", "x", "y"))):
        if cur is None or ent != cur["ent"] or tick - cur["ticks"][-1] > TICKRATE // 2 or PROJECTILES[kind] != cur["k"]:
            cur = {"ent": ent, "k": PROJECTILES[kind], "by": _sid(sid), "ticks": [], "pts": [], "used": False}
            flights.append(cur)
        cur["ticks"].append(tick)
        cur["pts"].append((x, y))
    by_thrower = {}
    for f in flights:
        by_thrower.setdefault((f["k"], f["by"]), []).append(f)

    def path(f, until):
        pts = [pt for tick, pt in zip(f["ticks"], f["pts"]) if tick <= until][::NADE_STEP]
        flat = []
        for x, y in pts:
            at = spot(x, y)
            flat += [int(round(at["x"] * 1000)), int(round(at["y"] * 1000))]
        return flat

    ends = {kind: sorted(((e.get("entityid"), e["tick"]) for e in _events(p, name)), key=lambda e: e[1])
            for kind, (name, _) in ENDED.items()}
    for name, kind in LANDED.items():
        for e in sorted(_events(p, name), key=lambda e: e["tick"]):
            tick, i = e["tick"], round_of(e["tick"])
            if i is None:
                continue
            thrown = [f for f in by_thrower.get((kind, _sid(e.get("user_steamid"))), ()) if not f["used"]]
            # The grenade in flight is the entity that goes off, except a molotov: its fire is a new one, so the
            # bottle that stopped existing at that moment is taken.
            f = next((f for f in thrown if f["ent"] == e.get("entityid") and f["ticks"][0] <= tick <= f["ticks"][-1] + TICKRATE), None)
            if not f and kind == "molotov":
                f = min((f for f in thrown if abs(f["ticks"][-1] - tick) <= TICKRATE // 2),
                        key=lambda f: abs(f["ticks"][-1] - tick), default=None)
            at = spot(e.get("x"), e.get("y"))
            if at["x"] is None:
                continue
            gone = tick
            if kind in ENDED:
                gone = next((t for ent, t in ends[kind] if ent == e.get("entityid") and t > tick), tick + ENDED[kind][1] * TICKRATE)
            rec = {"k": kind, "by": player(e.get("user_steamid")), "t0": sec(tick, i), "t1": sec(tick, i),
                   "t2": sec(min(gone, spans[i][1]), i), "x": at["x"], "y": at["y"]}
            if f:
                f["used"] = True
                rec["t0"] = sec(max(f["ticks"][0], spans[i][0]), i)
                rec["p"] = path(f, tick) + [int(round(at["x"] * 1000)), int(round(at["y"] * 1000))]
            out[i]["nades"].append(rec)
    for f in flights:
        i = round_of(f["ticks"][0])
        if f["used"] or i is None or f["k"] == "smoke":
            continue
        last = min(f["ticks"][-1], spans[i][1])
        flat = path(f, last)
        if len(flat) >= 4:
            out[i]["nades"].append({"k": f["k"], "by": player(f["by"]), "t0": sec(f["ticks"][0], i), "t1": sec(last, i),
                                    "t2": sec(last, i), "x": flat[-2] / 1000, "y": flat[-1] / 1000, "p": flat, "dud": True})
    for r in out:
        r["nades"].sort(key=lambda n: n["t0"])


def _bomb(p, out, rounds, round_of, sec, player, spot):
    """Per round: {"drops": [[t, x, y]], "plant": {t, x, y, site}, "defusing": [[t, player, has kit]],
    "defused": t | "exploded": t}. None for a round where the bomb never left a player's hands."""
    bomb = [dict() for _ in out]
    for e in _events(p, "bomb_dropped", player=["X", "Y"]):
        i, at = round_of(e["tick"]), spot(e.get("user_X"), e.get("user_Y"))
        if i is not None and at["x"] is not None:
            bomb[i].setdefault("drops", []).append([sec(e["tick"], i), at["x"], at["y"]])
    for e in _events(p, "bomb_begindefuse"):
        i, idx = round_of(e["tick"]), player(e.get("user_steamid"))
        if i is not None and idx >= 0:
            bomb[i].setdefault("defusing", []).append([sec(e["tick"], i), idx, 1 if e.get("haskit") else 0])
    for name, key in (("bomb_defused", "defused"), ("bomb_exploded", "exploded")):
        for e in _events(p, name):
            i = round_of(e["tick"])
            if i is not None:
                bomb[i][key] = sec(e["tick"], i)
    for i, r in enumerate(out):
        plant = (rounds[i] or {}).get("plant") if i < len(rounds) else None
        if plant and plant.get("x") is not None:
            bomb[i]["plant"] = {k: plant.get(k) for k in ("t", "x", "y", "site")}
        if bomb[i]:
            for key in ("drops", "defusing"):
                bomb[i].get(key, []).sort(key=lambda d: d[0])
            r["bomb"] = bomb[i]
