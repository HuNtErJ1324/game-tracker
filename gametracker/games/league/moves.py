"""Everyone's movement from a League replay (gaming PC): the path each champion was sent and how fast it walked it.

The game server sends a unit's path whenever it changes (a click, a chase, a stop): one entry per unit with its
network id, its move speed and its waypoints, the first being where it stands. Positions are 16-bit steps of two map
units around the map's middle. In a replay that packet is scrambled in ways Riot changes every patch: each byte value
stands for another (16.23: every byte shifted by a constant; 16.24: a table of 256 with no formula), and the entries
may be written riffled with their own reverse (first byte, last byte, second byte, next-to-last, ...), after a short
header and the entries' length. None of it needs the game: the packet type and the shift are found from each replay
itself. The movement type is the one whose packets all parse, entry for entry, under the shift that makes their
length byte right. A new patch scrambled by a table gets the table worked out from the replay too (_solve): from
the bytes every entry has, the payload lengths, and what makes every payload parse and every unit's paths join up.
Every champion's decoded position must then agree with Riot's own minute-by-minute positions, or the movement is
left out. Patch 16.23: type 0x0060, every byte +0x97, riffled. Patch 16.24: type 0x029a, a table, in order.

Flashes, dashes, recalls and teleports travel in other packets, so a champion jumps at its next move after one; a
recall (the next move starting in its fountain) lands at the end of its eight-second channel instead.

The same packets move every minion and jungle monster. Which unit is which, and when it dies, comes from packets
whose contents stay scrambled: only their type, time and the unit they're about are read. A unit's death packet
comes after its last move, usually at that very moment (the server stops it where it fell), so the death type is the
one whose packets name each unit once with nothing moving after; the monsters are the units one packet type creates, all of them at jungle camps;
the minions are the units another type creates, all of them at a nexus. All three are found in each replay, so a
patch that renumbers them still reads. The deaths must line up with Riot's own dragon, Baron, Herald and grub
kills, or the minions and monsters are left out. Baron never moves: it's placed in its pit when its death lines up
with one of Riot's Baron kills.
"""
import bisect
import itertools
import math
import random
import struct
from collections import Counter, defaultdict

STEP = 0.5            # seconds between the stored positions
JUMP = 600            # map units between where a champion should be and where its next path starts: it jumped
RECALL = 8.0          # seconds a recall channels
HOME = 1800           # map units from its spawn point that count as the fountain
SOLVE_LEFT = 32       # byte values the payload lengths leave unnamed that a new patch's table may still be solved with
# (packet type, byte op, key) already worked out: tried first. "table": key is each byte value's plain value, in hex.
HINTS = {
    "16.23": (0x0060, "add", 0x97),
    "16.24": (0x029a, "table",
              "b5b7b6b8bdbfbec0b9bbbabcc1c3c2c4d5d7d6d8dddfdee0d9dbdadce1e3e2e4"
              "252726282d2f2e30292b2a2c31333234454746484d4f4e50494b4a4c51535254"
              "353736383d3f3e40393b3a3c41434244555756585d5f5e60595b5a5c61636264"
              "e5e7e6e8edefeef0e9ebeaecf1f3f2f4050706080d0f0e10090b0a0c11131214"
              "f5f7f6f8fdfffe00f9fbfafc01030204151716181d1f1e20191b1a1c21232224"
              "656766686d6f6e70696b6a6c71737274858786888d8f8e90898b8a8c91939294"
              "757776787d7f7e80797b7a7c81838284959796989d9f9ea0999b9a9ca1a3a2a4"
              "a5a7a6a8adafaeb0a9abaaacb1b3b2b4c5c7c6c8cdcfced0c9cbcaccd1d3d2d4"),
}


def _unriffle(w):
    n = len(w)
    b = bytearray(n)
    b[:(n + 1) // 2] = w[0::2]
    b[n - n // 2:] = w[1::2][::-1]
    return bytes(b)


LAYOUTS = {"riffle": _unriffle, "reversed": lambda w: w[::-1], "plain": bytes}


def _entries(b):
    """[(net id, speed, [(x, y) in map units])] from an entry buffer, or None when it doesn't parse exactly."""
    out, r, n = [], 0, len(b)
    while r < n:
        if r + 10 > n:
            return None
        flags = b[r]
        count = flags >> 1
        nid, speed = struct.unpack_from("<If", b, r + 2)
        r += 10 + (flags & 1)  # bit 0: one more byte follows
        pts = []
        if count:
            mask = b""
            if count > 1:
                k = ((count - 2) >> 2) + 1
                mask = b[r:r + k]
                r += k
            if r + 4 > n:
                return None
            x, z = struct.unpack_from("<hh", b, r)
            r += 4
            pts.append((x, z))
            for i in range(1, count):  # each axis: a one-byte step from the last point, or a new 16-bit value
                for axis in (0, 1):
                    bit = (i - 1) * 2 + axis
                    if mask[bit >> 3] >> (bit & 7) & 1:
                        if r >= n:
                            return None
                        d = b[r] - 256 if b[r] > 127 else b[r]
                        r += 1
                        v = ((z if axis else x) + d + 32768) % 65536 - 32768
                    else:
                        if r + 2 > n:
                            return None
                        v = struct.unpack_from("<h", b, r)[0]
                        r += 2
                    if axis:
                        z = v
                    else:
                        x = v
                pts.append((x, z))
        if speed != speed or not 0 <= speed < 5000:
            return None
        out.append((nid, speed, [(px * 2 + 7358, pz * 2 + 7412) for px, pz in pts]))
    return out if r == n else None


def _table(op, key):
    if op == "table":
        return bytes.fromhex(key) if isinstance(key, str) else bytes(key)
    if op == "add":
        return bytes((c - key) & 0xFF for c in range(256))
    return bytes(c ^ key for c in range(256))


SOLVED = {}  # patch -> (packet type, "table", key) a replay's movement was worked out with (see _solve), this run


def forget(patch):
    """Drop a worked-out table whose positions turned out not to agree with Riot's."""
    SOLVED.pop(patch, None)


def _how(typ, op, key, layout, solved=False):
    bytes_ = "byte table" if op == "table" else f"bytes {'+' if op == 'add' else '^'}{key:#04x}"
    return f"type {typ:#06x}, {bytes_}{' worked out from a replay' if solved else ''}, {layout}"


def _decode(payload, table, layout):
    x = payload.translate(table)
    for h in range(1, 8):  # the header's length varies; the entries' length (a varint) follows it
        length = shift = k = 0
        while h + k < len(x) and k < 3:
            c = x[h + k]
            k += 1
            length |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80:
                break
        if length and h + k + length == len(x):
            es = _entries(LAYOUTS[layout](x[h + k:]))
            if es is not None:
                return es
    return None


def _keys(rows):
    """Likely (op, key) pairs: the ones that make some byte near the start equal the bytes left after it."""
    votes = Counter()
    for _, x in rows[:400]:
        for h in range(1, 7):
            left = len(x) - h - 1
            if 0 < left < 128 and h < len(x):
                votes["add", (x[h] - left) & 0xFF] += 1
                votes["xor", x[h] ^ left] += 1
    return [k for k, _ in votes.most_common(6)]


def _pick(layout, n, i):
    """Where entry byte i sits in an n-byte entry buffer written in `layout` (for the first few bytes)."""
    if layout == "reversed":
        return n - 1 - i
    if layout == "riffle":
        return 2 * i if i < (n + 1) // 2 else 2 * (n - 1 - i) + 1
    return i


def _gaps(rows, table, layout):
    """The mean distance between where a unit's path had it and where its next path (within 2 s) starts."""
    last, total, n = {}, 0.0, 0
    for t, x in rows:
        for nid, speed, pts in _decode(x, table, layout) or ():
            if not pts:
                continue
            prev = last.get(nid)
            if prev and t - prev[0] < 2:
                total += math.dist(_walk(prev, t), pts[0])
                n += 1
            last[nid] = (t, speed, pts)
    return total / n if n else math.inf


def _solve(rows):
    """(table, layout) for a movement type whose bytes are scrambled by a table of their own (as on 16.24), worked out
    from its payloads alone, or None. Every entry's second byte is 00 and its unit id ends in 00 40, which names
    those two byte values (and the layout: the one where they line up); every payload's length, the varint after
    its header, says how many bytes follow, which names most of the rest; the last few are the ones that make every
    payload parse, then the ones that keep each unit's paths joined up."""
    sample = [x for _, x in rows[::max(1, len(rows) // 3000)]]
    best = None
    for layout in LAYOUTS:
        votes = Counter()
        for x in sample:
            for e in range(2, 10):
                n = len(x) - e
                if n >= 12 and x[e + _pick(layout, n, 1)] == x[e + _pick(layout, n, 4)]:
                    votes[x[e + _pick(layout, n, 1)], x[e + _pick(layout, n, 5)]] += 1
        if votes:
            pair, hits = votes.most_common(1)[0]
            if not best or hits > best[0]:
                best = (hits, layout, pair)
    if not best or best[0] < 0.8 * len(sample) or best[2][0] == best[2][1]:
        return None
    _, layout, (z, f) = best
    votes = defaultdict(Counter)
    for _, x in rows:
        for h in range(1, 8):
            for k in (1, 2):
                e, n = h + k, len(x) - h - k
                if n < 12 or any(x[e + _pick(layout, n, i)] != c for i, c in ((1, z), (4, z), (5, f))):
                    continue
                if k == 1 and n < 128:
                    votes[x[h]][n] += 1
                elif k == 2 and n >= 128:
                    votes[x[h]][0x80 | n & 0x7F] += 1
                    votes[x[h + 1]][n >> 7] += 1
    known = {}
    for c, cnt in votes.items():
        p, hits = cnt.most_common(1)[0]
        if hits >= 3 and hits >= 0.9 * sum(cnt.values()):
            known[c] = p
    known[z], known[f] = 0x00, 0x40
    named = Counter(known.values())
    known = {c: p for c, p in known.items() if named[p] == 1 or c in (z, f)}  # two values naming one: neither
    if len(set(known.values())) != len(known):
        return None

    left_c = [c for c in range(256) if c not in known]
    left_p = sorted(set(range(256)) - set(known.values()))
    if not left_c:
        return bytes(known[c] for c in range(256)), layout
    if len(left_c) > SOLVE_LEFT:
        return None
    rnd = random.Random(1)
    hard = [x for _, x in rows if any(c in x for c in left_c)]
    hard = rnd.sample(hard, min(600, len(hard)))
    unnamed = set(left_c)
    common = Counter(b for x in hard for b in x if b in unnamed)
    left_c.sort(key=lambda c: -common[c])

    def table(give):
        return bytes(give[c] if c in give else known[c] for c in range(256))

    def parses(give):
        m = table(give)
        return sum(_decode(x, m, layout) is not None for x in hard)

    def climb(give, score, better):
        """Swap pairs of guessed values while that makes `score` better."""
        best = score(give)
        while True:
            moved = False
            for a, b in itertools.combinations(left_c, 2):
                give[a], give[b] = give[b], give[a]
                now = score(give)
                if better(now, best):
                    best, moved = now, True
                else:
                    give[a], give[b] = give[b], give[a]
            if not moved:
                return best

    # the values that make every payload parse (from a few starting guesses: the best one), then, among swaps that
    # keep that, the ones that join each unit's paths up best: a wrong coordinate byte throws units across the map
    tries = []
    for k in range(3):
        give = dict(zip(left_c, left_p if k == 0 else rnd.sample(left_p, len(left_p))))
        tries.append((climb(give, parses, lambda a, b: a > b), give))
    top, give = max(tries, key=lambda r: r[0])
    if top < 0.95 * len(hard):
        return None
    window = rows[len(rows) // 3:len(rows) // 3 + 6000]
    climb(give, lambda g: -_gaps(window, table(g), layout) if parses(g) == top else -math.inf, lambda a, b: a > b)
    return table(give), layout


def _moves(rs, table, layout, heroes):
    """Every unit's paths from a type's packets read with `table` and `layout`, or None when they don't read."""
    sample = rs[::max(1, len(rs) // 150)]
    if sum(_decode(x, table, layout) is not None for _, x in sample) < 0.95 * len(sample):
        return None
    moves, bad = defaultdict(list), 0
    for t, x in rs:
        es = _decode(x, table, layout)
        if es is None:
            bad += 1
            continue
        for nid, speed, pts in es:
            if pts:
                moves[nid].append((t, speed, pts))
    return dict(moves) if bad <= 0.02 * len(rs) and heroes <= moves.keys() else None


def find(walk, heroes, patch):
    """({net id: [(t, speed, [(x, y), ...])]} for every unit that moves, "type 0x0060, +0x97") from a replay's packets,
    or (None, why).
    walk(visit) calls visit(t, type, sender, data, offset, length) for every packet; heroes are the champions' ids.
    A patch with no hint, whose movement no single byte shift reads, gets its byte table worked out from the
    replay (see _solve); the table then serves as that patch's hint until the tracker restarts."""
    count, rows = Counter(), defaultdict(list)

    def visit(t, typ, param, data, p, size):
        count[typ] += 1
        if param == 0 and size >= 14:
            rows[typ].append((t, bytes(data[p:p + size])))

    walk(visit)
    total = sum(count.values()) or 1
    solved = None if patch in HINTS else SOLVED.get(patch)
    hint = HINTS.get(patch) or solved
    cands = [typ for typ, r in rows.items() if 0.004 * total <= len(r) and len(r) >= 0.9 * count[typ]]
    cands.sort(key=lambda typ: (not hint or typ != hint[0], -len(rows[typ])))
    for typ in cands[:12]:
        rs = rows[typ]
        keys = _keys(rs)
        if hint and typ == hint[0]:
            keys.insert(0, hint[1:])
        for op, key in dict.fromkeys(keys):  # (a table hint's key is a str, so it hashes)
            table = _table(op, key)
            for layout in LAYOUTS:
                moves = _moves(rs, table, layout, heroes)
                if moves:
                    return moves, _how(typ, op, key, layout, solved == (typ, op, key))
    if patch in HINTS:
        return None, "no packet type reads as movement"
    for typ in cands[:4]:  # a new patch: its movement may be scrambled by a table of its own
        got = _solve(rows[typ])
        moves = got and _moves(rows[typ], got[0], got[1], heroes)
        if moves:
            SOLVED[patch] = (typ, "table", got[0].hex())
            return moves, _how(typ, "table", None, got[1], True)
    return None, "no packet type reads as movement"


# ---------------- where each champion was ----------------

def _length(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def _walk(ev, t):
    """Where a unit is at time t on the path it was sent at ev[0]."""
    t0, speed, pts = ev
    left = max(0.0, t - t0) * speed
    x, y = pts[0]
    for nx, ny in pts[1:]:
        seg = math.hypot(nx - x, ny - y)
        if seg >= left:
            f = left / seg if seg else 0.0
            return x + (nx - x) * f, y + (ny - y) * f
        left -= seg
        x, y = nx, ny
    return x, y


class Track:
    """One champion's position at any time: its paths, plus where it stood after a recall or a respawn."""

    def __init__(self, evs, dead, spawn):
        self.dead = sorted(dead)  # [(from, to)]
        self.spawn = spawn
        evs = sorted(evs, key=lambda e: e[0])
        extra = [(b, 0.0, [spawn]) for a, b in self.dead if b is not None and spawn]
        for prev, cur in zip(evs, evs[1:]):
            if self.is_dead(cur[0]) or any(prev[0] <= a <= cur[0] for a, _ in self.dead):
                continue
            here = _walk(prev, cur[0])
            start = cur[2][0]
            if spawn and math.dist(here, start) > JUMP and math.dist(start, spawn) < HOME:
                done = prev[0] + (_length(prev[2]) / prev[1] if prev[1] else 0.0)
                land = min(cur[0], done + RECALL)
                if land < cur[0]:
                    extra.append((land, 0.0, [start]))
        self.evs = sorted(evs + extra, key=lambda e: e[0])
        self.times = [e[0] for e in self.evs]

    def is_dead(self, t):
        return any(a <= t and (b is None or t < b) for a, b in self.dead)

    def at(self, t):
        if self.is_dead(t):
            return None
        i = bisect.bisect_right(self.times, t) - 1
        if i < 0:
            return self.spawn
        return _walk(self.evs[i], t)


def tracks(moves, heroes_pid, deaths, spawns):
    """{participant id: Track}. moves by hero net id, heroes_pid {net id: participant id}, deaths {pid: [[t, secs]]}
    from the replay (secs None: dead until the end), spawns {pid: (x, y)} from the timeline's first frame."""
    out = {}
    for nid, evs in moves.items():
        if nid not in heroes_pid:
            continue
        pid = heroes_pid[nid]
        dead = [(t, t + s if s else None) for t, s in deaths.get(str(pid)) or []]
        out[pid] = Track(evs, dead, spawns.get(pid))
    return out


def check(trk, frames):
    """How well the tracks agree with Riot's minute positions [(t, pid, x, y)] of champions alive then:
    (median error, share within 200 map units, number compared)."""
    errs = []
    for t, pid, x, y in frames:
        tr = trk.get(pid)
        if not tr or tr.is_dead(t) or tr.is_dead(t - 3):
            continue
        p = tr.at(t)
        if p:
            errs.append(math.dist(p, (x, y)))
    if not errs:
        return None
    errs.sort()
    return errs[len(errs) // 2], sum(e <= 200 for e in errs) / len(errs), len(errs)


def sample(trk, length):
    """{pid: [[x, y] or None every STEP seconds from 0 to the end]} in whole map units."""
    n = int(length / STEP) + 1
    out = {}
    for pid, tr in trk.items():
        row = []
        for k in range(n):
            p = tr.at(k * STEP)
            row.append([round(p[0]), round(p[1])] if p else None)
        out[pid] = row
    return out


# ---------------- minions and monsters ----------------

NEXUS = {100: (1550, 1660), 200: (13300, 13300)}  # where each team's minions come from (map units)
BASE = 2500        # map units from a nexus that a minion's first move starts within
CAMPS = {          # camp (the side whose jungle it's in) -> its centre in map units
    "blue:100": (3800, 7900), "gromp:100": (2100, 8400), "wolves:100": (3800, 6500), "raptors:100": (6950, 5400),
    "red:100": (7800, 4000), "krugs:100": (8400, 2700), "blue:200": (10950, 7000), "gromp:200": (12700, 6450),
    "wolves:200": (11000, 8400), "raptors:200": (7850, 9500), "red:200": (7100, 10900), "krugs:200": (6400, 12250),
    "scuttle:bot": (10500, 5170), "scuttle:top": (4400, 9600), "dragon": (9866, 4414), "baron": (5007, 10471),
}
CAMP_NEAR = 1000   # map units from a camp's centre that its monsters first stand within
PITS = {"DRAGON": "dragon", "BARON_NASHOR": "baron", "RIFTHERALD": "baron", "HORDE": "baron"}  # Riot's kill -> pit
AT_DEATH = 0.3     # seconds between a unit's death packet and its last move
NEAR_EPIC = 2.0    # seconds between a monster's death packet and Riot's kill time
SIMPLIFY = 60      # map units a stored minion or monster may stray from the straight line between kept points


def find_units(walk, moves, heroes, epics):
    """Minions and monsters: ([(kind "minion"|"monster", team 100|200 or camp, born, died or None, movement)], how), or
    (None, why). moves are find's (every unit), heroes the champions' ids, epics Riot's [(t, monsterType)] kills."""
    if not epics:
        return None, "no epic monster kills to check the deaths against"
    first, last, pos0 = {}, {}, {}
    for nid, evs in moves.items():
        if nid not in heroes:
            first[nid], last[nid], pos0[nid] = evs[0][0], evs[-1][0], evs[0][2][0]
    # type -> [units it's about that move, of them at their last move, before it, ones it's about again,
    # {unit: first time}], each unit counted by the type's first packet about it: a few odd units (a spell's
    # objects) get the same packet a hundred times, which mustn't outweigh thousands of minions
    seen, again = defaultdict(dict), defaultdict(set)

    def visit(t, typ, param, data, p, size):
        if param in first:
            if param in seen[typ]:
                again[typ].add(param)
            else:
                seen[typ][param] = t

    walk(visit)
    stats = {typ: [len(us), sum(abs(t - last[u]) <= AT_DEATH for u, t in us.items()),
                   sum(t < last[u] - AT_DEATH for u, t in us.items()), len(again[typ]), us]
             for typ, us in seen.items()}
    once = {typ: s for typ, s in stats.items() if s[0] >= 20 and s[3] <= 0.02 * s[0]}
    # deaths: once per unit, nothing moves after one, most come with the unit's last move (the server stops it where
    # it fell), and of the types like that, the one about the most units
    dtype = max(((s[0], typ) for typ, s in once.items() if s[0] >= 100 and s[2] <= 0.02 * s[0] and s[1] >= 0.5 * s[0]),
                default=(0, None))[1]
    if dtype is None:
        return None, "no packet type marks when units die"

    def camp(pos):
        d, k = min((math.dist(pos, c), k) for k, c in CAMPS.items())
        return k if d <= CAMP_NEAR else None

    def nexus(pos):
        d, k = min((math.dist(pos, c), k) for k, c in NEXUS.items())
        return k if d <= BASE else None

    def creator(where, skip):
        """The packet type that creates units (just before they first move) all at the places `where` names."""
        best = None
        for typ, s in once.items():
            if typ in skip:
                continue
            us = s[4]
            made = sum(-0.5 <= first[u] - t <= 5 for u, t in us.items())
            score = (round(sum(where(pos0[u]) is not None for u in us) / len(us), 2), len(us))
            if made >= 0.9 * len(us) and score[0] >= 0.9 and (not best or score > best[0]):
                best = (score, typ)
        return best and best[1]

    mtype = creator(camp, {dtype})
    if mtype is None:
        return None, "no packet type creates the jungle monsters"
    ntype = creator(nexus, {dtype, mtype})
    if ntype is None:
        return None, "no packet type creates the minions"
    # the deaths and monsters again, now with the units that never move (Baron)
    every = {dtype: {}, mtype: {}}

    def visit2(t, typ, param, data, p, size):
        if typ in every and param >> 24 == 0x40 and param not in heroes:
            every[typ].setdefault(param, t)

    walk(visit2)
    died = every[dtype]
    units, still = [], []
    for u, t in every[mtype].items():
        d = died.get(u)
        if u in first:
            units.append(("monster", camp(pos0[u]) or "", min(t, first[u]), d, moves[u]))
            continue
        still.append(d)
        pit = next((PITS[k] for te, k in epics if d is not None and abs(d - te) <= NEAR_EPIC and k in PITS), None)
        if pit:  # it stands in the pit of the epic kill its death lines up with
            units.append(("monster", pit, t, d, [(t, 0.0, [CAMPS[pit]])]))
    units += [("minion", nexus(pos0[u]), first[u], died.get(u), moves[u]) for u in once[ntype][4]
              if u not in every[mtype] and nexus(pos0[u])]
    mons = [(d, side) for k, side, _, d, _ in units if k == "monster" and d is not None]
    mons += [(d, None) for d in still if d is not None]
    hit = sum(any(abs(d - t) <= NEAR_EPIC and (side is None or kind not in PITS or side == PITS[kind]) for d, side in mons)
              for t, kind in epics)
    if hit < 0.8 * len(epics):
        return None, f"monster deaths don't line up with Riot's epic monster kills ({hit} of {len(epics)})"
    n_min = sum(k == "minion" for k, *_ in units)
    return units, (f"{n_min} minions and {len(units) - n_min} monsters; {hit} of {len(epics)} of Riot's epic monster "
                   f"kills line up with a death packet (deaths {dtype:#06x}, monsters {mtype:#06x}, "
                   f"minions {ntype:#06x})")


def keyframes(evs, born, died, end):
    """A unit's way from born to died (or end) as [(t, (x, y))], straight between points: its paths walked out,
    then thinned to the points that keep it within SIMPLIFY of where it was."""
    stop = died if died is not None else end
    pts = [(born, evs[0][2][0])] if born < evs[0][0] else []
    for k, (t0, speed, path) in enumerate(evs):
        if t0 > stop:
            break
        nxt = min(evs[k + 1][0] if k + 1 < len(evs) else stop, stop)
        t, here = t0, path[0]
        pts.append((t, here))
        for q in path[1:]:
            dt = math.dist(here, q) / speed if speed else math.inf
            if t + dt >= nxt:
                f = (nxt - t) / dt if dt and dt != math.inf else 0.0
                here = (here[0] + (q[0] - here[0]) * f, here[1] + (q[1] - here[1]) * f)
                t = nxt
                break
            t, here = t + dt, q
        if t < nxt:
            t = nxt
        pts.append((t, here))
    if not pts:
        return []
    keep, todo = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while todo:
        a, b = todo.pop()
        (ta, pa), (tb, pb) = pts[a], pts[b]
        worst, at = 0.0, None
        for i in range(a + 1, b):
            t, (x, y) = pts[i]
            f = (t - ta) / (tb - ta) if tb > ta else 0.0
            d = math.hypot(x - (pa[0] + (pb[0] - pa[0]) * f), y - (pa[1] + (pb[1] - pa[1]) * f))
            if d > worst:
                worst, at = d, i
        if at is not None and worst > SIMPLIFY:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


def camps(units, trk, near=1500, gap=20.0):
    """Jungle camps taken: [[t, camp, participant id of the champion nearest it then, or None]], one per clear (its
    monsters' deaths within `gap` seconds of each other). Pits are left out: Riot's own kill events cover those."""
    by = defaultdict(list)
    for kind, where, _, died, _ in units:
        if kind == "monster" and died is not None and where and where not in ("dragon", "baron"):
            by[where].append(died)
    out = []
    for where, ts in by.items():
        ts.sort()
        group = [ts[0]]
        for t in ts[1:] + [None]:
            if t is not None and t - group[-1] <= gap:
                group.append(t)
                continue
            end = group[-1]
            c = CAMPS[where]
            who = min(((math.dist(p, c), pid) for pid, tr in trk.items() for p in [tr.at(end)] if p), default=None)
            out.append([round(end, 1), where, who[1] if who and who[0] <= near else None])
            group = [t]
    return sorted(out)
