"""League replays you downloaded in the client (.rofl files, gaming PC): what they add to a match.

A replay (the "ROFL2" format, patch 14 on) is a header with the game version, the game's spectator stream as
zstd-compressed chunks (about 30 s each) and keyframes (one a minute), a 256-byte signature, and a JSON block at the
end with every player's end-of-game stats. The stats block is plain text, and the stream is framed in plain bytes:
each packet's game time, type, sender and length can be read. What's inside each packet is scrambled with a table
of its own that Riot changes every patch, along with the type numbers. Most packets stay unread; the movement
packets are unscrambled from the replay itself (moves.py), and the item packets with constants worked out for each
patch (inventory.py). So a replay adds four things to a match:

- From the stats block, fields the client's match history leaves out: Riot's own role for each player, pings by
  kind, casts of each ability and summoner spell, control wards placed, camps taken in each jungle, turret plates,
  time spent dead, damage to epic monsters, shields and heals on teammates.
- From the packets' framing alone: the moment each player reached each level, and how long each death lasted. Which
  packet type is which differs every patch, so it's worked out from each replay itself: the death packets are the
  ones whose count per player matches the stats block and whose times match Riot's kill list; the respawns follow
  each death and add up to each player's time spent dead; the level-ups have one byte that maps to a level and
  must agree with the timeline's level each minute. Whatever doesn't check out is left out.
- From the movement packets: where every champion was, every half second, checked against Riot's own positions
  each minute; and every minion and jungle monster from when it appeared to when it died, the deaths checked against
  Riot's epic monster kills (see moves.py).
- From the item packets: every player's purchases to the moment, and what they sold, checked by rebuilding each
  player's inventory and finding their final items in it (see inventory.py).
"""
import glob
import json
import math
import os
import re
import struct
from collections import Counter, defaultdict

from ...config import DATA_DIR
from . import inventory
from . import moves as M
from .common import MATCH_VERSION

MAGIC = b"RIOT"
ZSTD = b"\x28\xb5\x2f\xfd"
STATE = os.path.join(DATA_DIR, "league_replays.json")
READER = 5            # a newer reader (or match version) reads every replay again
NEAR_KILL = 1.5       # seconds between a death packet and Riot's kill time
DEAD_MIN, DEAD_MAX = 4, 130  # a death timer outside this isn't a death timer

PINGS = ("ALL_IN", "ASSIST_ME", "BASIC", "COMMAND", "DANGER", "ENEMY_MISSING", "ENEMY_VISION", "GET_BACK", "HOLD",
         "NEED_VISION", "ON_MY_WAY", "PUSH", "RETREAT", "VISION_CLEARED")
FIELDS = {  # stats block key -> name in the match's replay.players
    "WARD_PLACED_DETECTOR": "control_wards", "NEUTRAL_MINIONS_KILLED_YOUR_JUNGLE": "own_jungle",
    "NEUTRAL_MINIONS_KILLED_ENEMY_JUNGLE": "enemy_jungle", "Missions_TurretPlatesDestroyed": "plates",
    "TOTAL_TIME_SPENT_DEAD": "time_dead", "TOTAL_DAMAGE_DEALT_TO_EPIC_MONSTERS": "epic_damage",
    "TOTAL_DAMAGE_SHIELDED_ON_TEAMMATES": "shielded", "TOTAL_HEAL_ON_TEAMMATES": "healed_allies",
    "TOTAL_TIME_CROWD_CONTROL_DEALT_TO_CHAMPIONS": "cc_on_champions", "OBJECTIVES_STOLEN": "stolen",
    "TOTAL_DAMAGE_TAKEN_FROM_CHAMPIONS": "taken_from_champions", "ITEMS_PURCHASED": "items_bought",
    "CONSUMABLES_PURCHASED": "consumables", "TIME_SPENT_DISCONNECTED": "disconnected",
}


class BadReplay(Exception):
    """Not a replay the tracker can read."""


def available():
    try:
        import pyarrow  # noqa: F401  (its zstd codec unpacks the chunks)
        return True
    except ImportError:
        return False


# ---------------- the file ----------------

def _open(path):
    """(game version, stats block, [(chunk id, kind, raw size, compressed size, offset)], file bytes)."""
    with open(path, "rb") as f:
        b = f.read()
    if b[:4] != MAGIC or len(b) < 64:
        raise BadReplay("not a League replay")
    if struct.unpack_from("<H", b, 4)[0] != 2:
        raise BadReplay("an older replay format (before patch 14)")
    meta_len = struct.unpack_from("<I", b, len(b) - 4)[0]
    meta_at = len(b) - 4 - meta_len
    try:
        meta = json.loads(b[meta_at:len(b) - 4])
        stats = json.loads(meta["statsJson"])
    except (ValueError, KeyError, TypeError):
        raise BadReplay("its stats block can't be read")
    n = b[14]
    version = b[15:15 + n].decode("ascii", "replace")
    p, recs, extra = 15 + n, [], None
    while p + 17 <= meta_at:
        cid, _slot, tag, raw, comp = struct.unpack_from("<IBIII", b, p)
        kind = tag >> 24
        if kind not in (1, 2, 3, 4) or tag & 0xFFFFFF:
            break  # the signature before the stats block
        q = p + 17
        if extra is None:  # recent patches put a byte (4) before each chunk's data
            extra = 1 if b[q] == 4 and (comp == 0 or b[q + 1:q + 5] == ZSTD) else 0
        q += extra
        if q + (comp or raw) > meta_at:
            break
        recs.append((cid, kind, raw, comp, q))
        p = q + (comp or raw)
    if not recs:
        raise BadReplay("no game data in it")
    return version, stats, recs, b


def _unpack(b, rec):
    import pyarrow as pa
    _cid, _kind, raw, comp, q = rec
    if not comp:
        return b[q:q + raw]
    return pa.decompress(b[q:q + comp], decompressed_size=raw, codec="zstd", asbytes=True)


_F, _I, _H = struct.Struct("<f").unpack_from, struct.Struct("<I").unpack_from, struct.Struct("<H").unpack_from


def _frame(data, f2, visit):
    """Walk one chunk's packets, calling visit(t, type, sender, data, offset, length). Returns whether the walk ended
    exactly at the chunk's end (the framing is right). f2: whether each packet carries a second time (16.2x on)."""
    p, n, t, typ, param = 0, len(data), 0.0, 0, 0
    try:
        while p < n:
            m = data[p]
            p += 1
            if m & 0x80:
                t += data[p] / 1000
                p += 1
            else:
                t = _F(data, p)[0]
                p += 4
            if f2:
                p += 4
            if m & 0x10:
                size = data[p]
                p += 1
            else:
                size = _I(data, p)[0]
                p += 4
            if not m & 0x40:
                typ = _H(data, p)[0]
                p += 2
            if m & 0x20:
                d = data[p]
                param += d - 256 if d > 127 else d
                p += 1
            else:
                param = _I(data, p)[0]
                p += 4
            if visit:
                visit(t, typ, param, data, p, size)
            p += size
    except (IndexError, struct.error):
        return False
    return p == n


# ---------------- a replay lined up with its match ----------------

def read(path, g, tl):
    """What the replay adds to its match: {"patch", "players": {participant id: {...}}, "levels": {pid: [[level, t]]},
    "deaths": {pid: [[t, seconds dead or None]]}, "checked": {...}}. g and tl are the client's match record and
    timeline (the timeline checks the packets; without one only the stats block is used)."""
    version, stats, recs, b = _open(path)
    idents = {(i.get("player") or {}).get("puuid"): i.get("participantId") for i in g.get("participantIdentities") or []}
    pids = [idents.get(s.get("PUUID")) for s in stats]
    if None in pids or len(set(pids)) != len(pids):
        if len(stats) != len(g.get("participants") or []):
            raise BadReplay("its players don't match the match's")
        pids = [p["participantId"] for p in g["participants"]]  # bots have no puuid: the stats block is in order
    out = {"patch": ".".join(version.split(".")[:2]), "build": version, "players": {}, "levels": {}, "deaths": {},
           "checked": {}}
    for pid, s in zip(pids, stats):
        out["players"][str(pid)] = _player(s)
    chunks = [r for r in recs if r[1] == 1]
    if not chunks or not tl or not (tl.get("frames") or []):
        out["checked"]["packets"] = "no timeline to check the packets against"
        return out
    first = _unpack(b, chunks[0])
    f2 = next((f for f in (True, False) if _frame(first, f, None)), None)
    if f2 is None:
        out["checked"]["packets"] = "unknown packet framing"
        return out
    _packets(b, chunks, f2, stats, pids, tl, out)
    mv = out.pop("_moves", None)
    if mv:
        _paths(out, mv, g, tl)
    items, ihow = out.pop("_items", None) or (None, None)
    if ihow:
        out["checked"]["items"] = ihow
    if items:
        out["items"] = _sold_or_used(items, out.get("paths"), tl)
    return out


def _sold_or_used(items, paths, tl):
    """{pid: [[t, item id, out at or None, "sold" | "used" | None]]}: an item taken out on its own while its owner was
    alive and away from their fountain wasn't sold (you can only sell there or while dead): it was used up, such as a
    jungle pet growing up. Without the movement every such item counts as sold."""
    rows_of = (paths or {}).get("players") or {}
    step = (paths or {}).get("step") or 1
    first = ((tl.get("frames") or [{}])[0].get("participantFrames") or {})
    for pid, rows in items.items():
        row, home = rows_of.get(pid), ((first.get(pid) or {}).get("position") or {})
        for r in rows:
            how = None
            if r[2] is not None:
                k = int(round(r[2] / step))
                here = row[k] if row and 0 <= k < len(row) else None  # None: dead (or no movement)
                away = here is not None and home and math.dist(here, (home["x"], home["y"])) > M.HOME
                how = "used" if away else "sold"
            r.append(how)
    return items


def _paths(out, mv, g, tl):
    """out["paths"]: every champion's position every half second, when the decoded movement agrees with Riot's; with
    it out["mobs"] (minions and monsters) and out["camps"] (jungle camps taken) when their deaths check out."""
    moves, hero_pid, how, units = mv
    if moves is None:
        out["checked"]["movement"] = how
        return
    frames = tl.get("frames") or []
    spawns = {int(k): (v["position"]["x"], v["position"]["y"]) for k, v in (frames[0].get("participantFrames") or {}).items()
              if (v or {}).get("position")}
    trk = M.tracks(moves, hero_pid, out["deaths"], spawns)
    fixes = [(fr.get("timestamp", 0) / 1000, int(k), v["position"]["x"], v["position"]["y"]) for fr in frames[1:]
             for k, v in (fr.get("participantFrames") or {}).items() if (v or {}).get("position")]
    ck = M.check(trk, fixes)
    if not ck or ck[0] > 60 or ck[1] < 0.85:
        out["checked"]["movement"] = ("the movement packets don't agree with Riot's positions"
                                      + (f" (median {ck[0]:.0f} map units off)" if ck else ""))
        if "worked out" in how:
            M.forget(out["patch"])  # a table worked out wrong mustn't read the patch's other replays
        return
    length = g.get("gameDuration") or (frames[-1].get("timestamp", 0) / 1000 if frames else 0)
    if length > 20000:
        length /= 1000  # some records give milliseconds
    out["paths"] = {"step": M.STEP, "players": {str(pid): rows for pid, rows in M.sample(trk, length).items()}}
    out["checked"]["movement"] = (f"positions agree with Riot's each minute: median {ck[0]:.0f} map units off, "
                                  f"{ck[1]:.0%} within 200 ({ck[2]} compared; {how})")
    found, uhow = units or (None, None)
    if uhow:
        out["checked"]["units"] = uhow
    if found:
        # [kind, team or camp, born, died or None, [[t, x, y], ...]] in seconds and map units
        out["mobs"] = [[kind, side, round(born, 1), round(died, 1) if died is not None else None,
                        [[round(t, 1), round(p[0]), round(p[1])] for t, p in M.keyframes(evs, born, died, length)]]
                       for kind, side, born, died, evs in found]
        out["camps"] = M.camps(found, trk)


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _player(s):
    p = {"role": s.get("TEAM_POSITION") or None, "level": _num(s.get("LEVEL")),
         "pings": {k.lower(): _num(s.get(f"{k}_PINGS")) for k in PINGS if _num(s.get(f"{k}_PINGS"))},
         "casts": {k: _num(s.get(f"SPELL{i}_CAST")) for i, k in enumerate("QWER", 1)}}
    p["casts"].update({"D": _num(s.get("SUMMON_SPELL1_CAST")), "F": _num(s.get("SUMMON_SPELL2_CAST"))})
    for key, name in FIELDS.items():
        if key in s:
            p[name] = _num(s[key])
    if p["role"] not in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"):
        p["role"] = None
    return p


def _packets(b, chunks, f2, stats, pids, tl, out):
    """Level-up times and death timers for everyone, from the packets' framing (see the module docstring)."""
    n = len(stats)
    kinds, counts = defaultdict(set), Counter()

    def tally(t, typ, param, data, p, size):
        if param >> 24 == 0x40:
            kinds[param].add(typ)
            counts[typ, param] += 1

    datas = []
    for rec in chunks:
        d = _unpack(b, rec)
        if not _frame(d, f2, tally):
            out["checked"]["packets"] = "a chunk's packets don't add up"
            return
        datas.append(d)
    # the players' champions send by far the most kinds of packet; their ids run in the stats block's order
    heroes = sorted(sorted(kinds, key=lambda h: -len(kinds[h]))[:n])
    if len(heroes) < n:
        out["checked"]["packets"] = "fewer champions than players"
        return
    idx = {h: i for i, h in enumerate(heroes)}
    walk = lambda visit: [_frame(d, f2, visit) for d in datas]
    try:
        found, how = M.find(walk, set(heroes), out["patch"])
    except Exception as e:  # movement is extra: a surprise in it mustn't cost the rest
        found, how = None, f"movement: {type(e).__name__}: {e}"
    units = None
    if found:
        epics = [(e["timestamp"] / 1000, e.get("monsterType")) for fr in tl.get("frames") or []
                 for e in fr.get("events") or [] if e.get("type") == "ELITE_MONSTER_KILL"]
        try:
            units = M.find_units(walk, found, set(heroes), epics)
        except Exception as e:
            units = (None, f"minions and monsters: {type(e).__name__}: {e}")
    out["_moves"] = (found, {h: pids[i] for h, i in idx.items()}, how, units)
    try:
        items, ihow = inventory.read(walk, heroes, out["patch"], [[_num(s.get(f"ITEM{k}")) for k in range(7)] for s in stats])
    except Exception as e:  # purchases are extra too
        items, ihow = None, f"items: {type(e).__name__}: {e}"
    # participant id -> [[t, item id, taken out on its own at or None]] in purchase order; read() files it after the
    # movement, which tells a sale from an item used up
    out["_items"] = ({str(pids[i]): rows for i, rows in items.items()} if items else None, ihow)
    vec = defaultdict(lambda: [0] * n)
    for (typ, param), c in counts.items():
        if param in idx:
            vec[typ][idx[param]] = c
    deaths_n = [_num(s.get("NUM_DEATHS")) for s in stats]
    levels_n = [max(1, _num(s.get("LEVEL"))) for s in stats]
    total_d = max(1, sum(deaths_n))
    death_like = [t for t, v in vec.items() if sum(abs(a - b_) for a, b_ in zip(v, deaths_n)) <= max(2, total_d // 10)]
    level_like = [t for t, v in vec.items() if all(a <= lv + 2 for a, lv in zip(v, levels_n))
                  and 0.6 * sum(lv - 1 for lv in levels_n) <= sum(v) <= 1.3 * sum(lv - 1 for lv in levels_n)]
    want = set(death_like) | set(level_like)
    got = defaultdict(list)  # type -> [(t, hero index, first payload bytes)]

    def collect(t, typ, param, data, p, size):
        if typ in want and param in idx:
            got[typ].append((t, idx[param], bytes(data[p:p + min(size, 4)])))

    for d in datas:
        _frame(d, f2, collect)

    kills = defaultdict(list)  # participant id -> Riot's kill times (s)
    for fr in tl.get("frames") or []:
        for e in fr.get("events") or []:
            if e.get("type") == "CHAMPION_KILL" and e.get("victimId"):
                kills[e["victimId"]].append(e["timestamp"] / 1000)
    n_kills = sum(len(v) for v in kills.values())

    # deaths: the packet type whose times line up with Riot's kills
    def death_fit(typ):
        rows = got[typ]
        hit = sum(1 for t, i, _ in rows if any(abs(t - k) <= NEAR_KILL for k in kills.get(pids[i], ())))
        return hit / max(1, len(rows)), hit / max(1, n_kills)

    scored = sorted(((death_fit(t), t) for t in death_like if got[t]), reverse=True)
    if not scored or scored[0][0][0] < 0.9 or scored[0][0][1] < 0.8:
        out["checked"]["deaths"] = "no packet type lines up with Riot's kills"
    else:
        dtype = scored[0][1]
        died = defaultdict(list)
        for t, i, _ in got[dtype]:
            died[i].append(t)
        timers = _respawns(got, [t for t in death_like if t != dtype], died, stats, n)
        for i in range(n):
            ts = sorted(died[i])
            out["deaths"][str(pids[i])] = [[round(t, 1), (timers or {}).get((i, t))] for t in ts]
        out["checked"]["deaths"] = (f"{scored[0][0][0]:.0%} of death packets match Riot's kills"
                                    + ("; death timers add up to each player's time dead" if timers else
                                       "; no respawn packets that add up to the time dead"))
    # level-ups: a packet type and byte that maps to the level, agreeing with the timeline each minute
    best = None
    for typ in level_like:
        for pos in range(4):
            fit = _level_fit(got[typ], pos, tl, pids, n)
            if fit and (best is None or fit[0] > best[0]):
                best = fit
    if not best or best[0] < 0.9:
        out["checked"]["levels"] = "no packet type agrees with the timeline's levels"
        return
    _, ups = best
    for i in range(n):
        first = {}
        for t, lv in ups[i]:
            first.setdefault(lv, round(t, 1))
        out["levels"][str(pids[i])] = sorted([lv, t] for lv, t in first.items())
    out["checked"]["levels"] = f"{best[0]:.0%} of the timeline's minute-by-minute levels agree"


def _respawns(got, types, died, stats, n):
    """{(hero index, death time): seconds dead}, from the packet type that follows each death and adds up to every
    player's time spent dead in the stats block; None when none does."""
    want = [_num(s.get("TOTAL_TIME_SPENT_DEAD")) for s in stats]
    best = None
    for typ in types:
        back = defaultdict(list)
        for t, i, _ in got[typ]:
            back[i].append(t)
        timers, err = {}, 0
        for i in range(n):
            ds, rs = sorted(died[i]), sorted(back[i])
            for k, d in enumerate(ds):
                nxt = ds[k + 1] if k + 1 < len(ds) else float("inf")
                r = next((r for r in rs if d < r < nxt), None)
                if r is not None and DEAD_MIN <= r - d <= DEAD_MAX:
                    timers[i, d] = round(r - d, 1)
            err += abs(sum(v for (j, _), v in timers.items() if j == i) - want[i])
        if sum(want) and err <= 0.15 * sum(want) and (best is None or err < best[0]):
            best = (err, timers)
    return best[1] if best else None


def _level_fit(rows, pos, tl, pids, n):
    """(share of timeline levels it agrees with, {hero index: [(t, level)]}) when byte `pos` of these packets maps to
    the level (the first byte value each champion shows is level 2, the next level 3, ...; votes across champions)."""
    if not rows:
        return None
    seq = defaultdict(list)
    for t, i, head in rows:
        seq[i].append((t, head[pos] if len(head) > pos else None))
    votes = defaultdict(Counter)
    for i, s in seq.items():
        seen = []
        for _, key in s:
            if key not in seen:
                seen.append(key)
        for k, key in enumerate(seen):
            votes[key][k + 2] += 1
    level_of = {key: c.most_common(1)[0][0] for key, c in votes.items()}
    if len(set(level_of.values())) < len(level_of) * 0.8:
        return None  # several values for one level: not a level byte
    ups = {i: [(t, level_of[key]) for t, key in seq.get(i, [])] for i in range(n)}
    agree = total = 0
    for fr in (tl.get("frames") or [])[1:]:
        at = fr.get("timestamp", 0) / 1000
        for i in range(n):
            pf = (fr.get("participantFrames") or {}).get(str(pids[i])) or {}
            if not pf.get("level"):
                continue
            have = max([lv for t, lv in ups[i] if t <= at] or [1])
            total += 1
            agree += have == pf["level"]
    return (agree / total, ups) if total else None


# ---------------- finding replays (gaming PC) ----------------

def folder(c):
    """Where the League client saves replays (a setting in the client), or its default (c None: the default)."""
    try:
        p = c.get("/lol-replays/v1/rofls/path", timeout=5) if c else None
        if isinstance(p, str) and os.path.isdir(p):
            return p
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents", "League of Legends", "Replays")


def pending(c, where=None):
    """[(game id, path, key)] of replays not read yet, newest first: in the client's replay folder, or `where`."""
    done = _state()
    out = []
    for path in glob.glob(os.path.join(where or folder(c), "*.rofl")):
        m = re.fullmatch(r"[A-Z0-9]+-(\d+)\.rofl", os.path.basename(path), re.I)
        if not m:
            continue
        try:
            key = f"{MATCH_VERSION}.{READER}:{os.path.getsize(path)}:{int(os.path.getmtime(path))}"
        except OSError:
            continue
        if done.get(m.group(1)) != key:
            out.append((int(m.group(1)), path, key))
    return sorted(out, key=lambda r: -os.path.getmtime(r[1]))


def mark(game_id, key):
    """Remember a replay as read (or unreadable), so it isn't read again unless the file changes."""
    s = _state()
    s[str(game_id)] = key
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(list(s.items())[-500:]), f)
    os.replace(STATE + ".tmp", STATE)


def _state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}
