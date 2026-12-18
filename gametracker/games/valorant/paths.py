"""Everyone's exact movement in each round, from a saved replay (gaming PC side): the match page's round replay draws
it instead of routing between Riot's positions, and the coach reads where each player went.

movement.py reads every character's movement out of the replay (on builds whose scramble is known). This module
works out which character is which player, cuts the movement into rounds on the match's own clock (seconds after
the barriers dropped) and packs it the way CS2's tracks are packed: per round, each player's position and facing
eight times a second.

Kept as its own record (snapshot `val_paths:<match id>`, a few hundred KB a match), separate from `val_tracks`.
Changing the record means bumping replay_file.VERSION (that is what makes saved replays be read again) and, if old
records can't be drawn any more, VERSION together with the check in web/games/valorant.js.
"""
import base64
import bisect
import math
import zlib
from collections import Counter, defaultdict

from . import replay_file, tracks
from .rounds import _area, round_starts

VERSION = 1
HZ = 8              # samples a second
T0 = -1.0           # each round's samples start this long before the barriers drop
TAIL = 4.0          # and run this long after the round is decided (the page plays until 3 s after; players are put
                    # back at their spawns about 7 s after, sooner in overtime)
GONE = 0xFFFF       # x of a sample when the player is dead or not in the replay
OFF = 0xFFFE        # x of a sample when the player is alive but off the map (Iso's duel arena, a fall off Abyss)
GAP = 0.35          # a character with no sample for longer than this isn't drawn in between
MAX_SPEED = 4000    # cm/s: faster than this between two samples is a teleport (Jett's and Waylay's dashes: ~2700)
MATCH_CM = 300      # a Riot position votes for the character within 3 m of it
MIN_VOTES = 3
REVIVE_GAP = 1.0    # a dead player's character that drops out of the replay this long and comes back was revived
STILL_S = 1.0       # a body lies still this long (within STILL_CM) before getting up counts as a revive
STILL_CM = 50
STEP_CM = 100       # and gets up with walking-sized steps between samples (a body moved by a teleport doesn't count)
ROUTE_STEP = 4      # samples between route checks (twice a second)
ROUTE_HOLD = 1.5    # seconds in a new area before the route counts it


def _at(tr, t):
    """A character at replay second t: (x, y, yaw degrees), interpolated between samples at most GAP apart; None
    when the replay has no sample near then. Across a teleport (a step faster than anyone moves) there is nothing
    in between to draw: the nearer sample is used."""
    ts = tr[0]
    j = bisect.bisect_left(ts, t)
    if 0 < j < len(ts) and ts[j] - ts[j - 1] <= GAP and (
            math.hypot(tr[1][j] - tr[1][j - 1], tr[2][j] - tr[2][j - 1]) <= MAX_SPEED * (ts[j] - ts[j - 1])):
        a, b = j - 1, j
        w = (t - ts[a]) / (ts[b] - ts[a]) if ts[b] > ts[a] else 0.0
        turn = (tr[3][b] - tr[3][a] + 180) % 360 - 180
        return tr[1][a] + (tr[1][b] - tr[1][a]) * w, tr[2][a] + (tr[2][b] - tr[2][a]) * w, (tr[3][a] + turn * w) % 360
    k = min((i for i in (j - 1, j) if 0 <= i < len(ts)), key=lambda i: abs(ts[i] - t), default=None)
    if k is None or abs(ts[k] - t) > GAP / 2:
        return None
    return tr[1][k], tr[2][k], tr[3][k]


def identify(mv, d, al, content):
    """{player id: character NetGUID}. At every kill Riot lists where each living player stood; each of those votes
    for the character nearest to it in the replay at that instant. A character's votes must mostly agree, and its
    agent class must be that player's agent. Players no character agrees on are left out."""
    chars = mv["tracks"]
    dev = {p["subject"]: (content["agents"].get((p.get("characterId") or "").lower()) or {}).get("dev")
           for p in d.get("players") or []}
    votes = defaultdict(Counter)  # character -> player
    for k in d.get("kills") or []:
        if k.get("gameTime") is None:
            continue
        t = (k["gameTime"] + replay_file.offset_at(al, k.get("round"), k["gameTime"])) / 1000
        here = {g: p for g, tr in chars.items() if (p := _at(tr, t)) is not None}
        for pl in k.get("playerLocations") or []:
            loc = pl.get("location")
            if not loc or not here:
                continue
            dist, g = min((math.hypot(p[0] - loc["x"], p[1] - loc["y"]), g) for g, p in here.items())
            if dist <= MATCH_CM:
                votes[g][pl["subject"]] += 1
    best = {}  # player -> (votes, character)
    for g, c in votes.items():
        (sid, n), total = c.most_common(1)[0], sum(c.values())
        cls = mv["characters"].get(g)
        if n < MIN_VOTES or n * 3 < total * 2 or (cls and dev.get(sid) and cls.lower() != dev[sid].lower()):
            continue
        if n > best.get(sid, (0, None))[0]:
            best[sid] = (n, g)
    return {sid: g for sid, (n, g) in best.items()}


def _revived(ts, t_dead, until):
    """When a dead player's character dropped out of the replay for a while and then moved again before `until`
    (one way a revive shows), or None."""
    i = bisect.bisect_right(ts, t_dead)
    while i + 1 < len(ts) and ts[i + 1] < until:
        if ts[i + 1] - ts[i] >= REVIVE_GAP:
            return ts[i + 1]
        i += 1
    return None


def _got_up(ch, t_dead, until):
    """When a dead player's body, after lying still, walked off before `until` (the other way a revive shows: the
    character never leaves the replay), or None."""
    ts, xs, ys = ch[0], ch[1], ch[2]
    i = bisect.bisect_right(ts, t_dead)
    since = None
    while i < len(ts) and ts[i] < until:
        if since is None or math.hypot(xs[i] - xs[spot], ys[i] - ys[spot]) > STILL_CM:
            if (since is not None and ts[i] - since >= STILL_S and ts[i] - ts[i - 1] <= GAP
                    and math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]) <= STEP_CM):
                return ts[i]
            since, spot = ts[i], i
        i += 1
    return None


def _back(ch, t_dead, until, seen, ulted, revive):
    """When a player who died at replay second t_dead was alive again before `until`, or None if they stayed dead:
    the earliest of the ultimate that revived them (`revive`: Clove's own, or a Sage's aimed at their body), their
    character dropping out of the replay and coming back, Riot listing them alive later in the round (`seen`), and,
    only when they or a teammate used an ultimate (`ulted`), their body getting up and walking off."""
    found = [x for x in (revive, _revived(ch[0], t_dead, until), _got_up(ch, t_dead, until) if ulted else None,
                         max(t_dead + 0.05, seen - 0.2) if seen is not None else None) if x is not None]
    return min(found) if found else None


def _revives(order, chars, deaths, ults, content):
    """{(player index, death time): replay second of the ultimate that brought them back}. Clove (class Smonk) gets
    herself back up with her own ultimate; Sage (Thorne) revives the dead teammate whose body lies nearest her when
    she casts it. The revived character moves again within about 0.1 s, but its body lies still for 1.6 s (Clove)
    or 3.4 s (Sage) first, so the ultimate is the moment."""
    dev = [(content["agents"].get((p.get("characterId") or "").lower()) or {}).get("dev") for p in order]
    team = [p.get("teamId") for p in order]
    out = {}
    for t_u, q in sorted(ults):
        if dev[q] == "Smonk":
            td = max((td for td in deaths[q] if td < t_u), default=None)
            if td is not None and t_u - td < 15 and not any(td < x < t_u for x in deaths[q]):
                out.setdefault((q, td), t_u)
        elif dev[q] == "Thorne" and chars[q] is not None:
            here = _at(chars[q], t_u)
            dead = []
            for p, ch in enumerate(chars):
                if p == q or team[p] != team[q] or ch is None:
                    continue
                td = max((td for td in deaths[p] if td < t_u), default=None)
                body = _at(ch, td + 0.5) if td is not None and t_u - td < 60 else None
                if body is not None and (p, td) not in out:
                    dead.append((math.hypot(body[0] - here[0], body[1] - here[1]) if here else 0, p, td))
            if dead:
                _, p, td = min(dead)
                out[(p, td)] = t_u
    return out


def _pack(v):
    return max(0, min(OFF - 1, int(round(v * (GONE - 1)))))


def _encode(xs, ys, yaws):
    """One round's samples for every player, as base64 of zlib data: for each player in order its x then its y
    steps (each sample minus the one before, wrapping at 16 bits, the first from 0), high bytes of all of those
    first, then the low bytes, then each player's facing steps (wrapping at 8 bits). Movement between samples is
    small, so most high bytes are 0 or 255 and the whole compresses to about a third."""
    hi, lo, turn = bytearray(), bytearray(), bytearray()
    for p in range(len(xs)):
        for seq in (xs[p], ys[p]):
            prev = 0
            for v in seq:
                step = (v - prev) & 0xFFFF
                hi.append(step >> 8)
                lo.append(step & 0xFF)
                prev = v
    for seq in yaws:
        prev = 0
        for v in seq:
            turn.append((v - prev) & 0xFF)
            prev = v
    return base64.b64encode(zlib.compress(bytes(hi + lo + turn), 9)).decode()


def decode(rnd, players):
    """The inverse of _encode for one stored round: [(xs, ys, facings)] per player, xs/ys in 0..1 or None where
    the player isn't drawn (dead, not in the replay, or off the map), facing in minimap degrees. For checking a
    record by hand; the match page has its own copy (valExactRound)."""
    s, buf = rnd["s"], zlib.decompress(base64.b64decode(rnd["d"]))
    half = players * 2 * s
    out = []
    for p in range(players):
        planes = []
        for c in (0, 1):
            k, acc, vals = (p * 2 + c) * s, 0, []
            for i in range(s):
                acc = (acc + (buf[k + i] << 8 | buf[half + k + i])) & 0xFFFF
                vals.append(None if acc >= OFF else acc / (GONE - 1))
            planes.append(vals)
        acc, face = 0, []
        for i in range(s):
            acc = (acc + buf[2 * half + p * s + i]) & 0xFF
            face.append(acc / 256 * 360)
        out.append((planes[0], [None if x is None else y for x, y in zip(planes[0], planes[1])], face))
    return out


def _sightings(d, order, al):
    """Player index -> replay seconds at which Riot's data has them alive: listed at a kill, being killed, planting or
    defusing. Not getting a kill: Riot credits a kill by utility that lands after its thrower died to the dead player
    (a living killer is always listed at their kill anyway)."""
    idx = {p["subject"]: i for i, p in enumerate(order)}
    seen = defaultdict(list)

    def add(sid, n, game_ms):
        if sid in idx and game_ms is not None:
            seen[idx[sid]].append((game_ms + replay_file.offset_at(al, n, game_ms)) / 1000)
    for k in d.get("kills") or []:
        for pl in k.get("playerLocations") or []:
            add(pl.get("subject"), k.get("round"), k.get("gameTime"))
        add(k.get("victim"), k.get("round"), (k["gameTime"] - 50) if k.get("gameTime") is not None else None)
    starts = round_starts(d)
    for r in d.get("roundResults") or []:
        n = r.get("roundNum")
        for key, when in (("plantPlayerLocations", "plantRoundTime"), ("defusePlayerLocations", "defuseRoundTime")):
            if n in starts and r.get(when) is not None:
                for pl in r.get(key) or []:
                    add(pl.get("subject"), n, starts[n] + r[when])
    return {p: sorted(v) for p, v in seen.items()}


def build(raw, d, puuid, content):
    """(the record, None) or (None, why not). `raw` is replay_file.read(..., moves=True), `d` Riot's match details."""
    mv = raw.get("moves") or {}
    if mv.get("status") != "ok":
        return None, mv.get("status") or "movement not read"
    tr = tracks.build(d, puuid, content)
    if not tr:
        return None, "no round data for this match"
    al = replay_file.align(raw["events"], d.get("kills"))
    if not al:
        return None, "the replay's deaths don't line up with Riot's kills"
    mapinfo = content["maps"].get((d.get("matchInfo") or {}).get("mapId")) or {}
    xm, ym, xa, ya = mapinfo["xMultiplier"], mapinfo["yMultiplier"], mapinfo["xScalarToAdd"], mapinfo["yScalarToAdd"]
    order = tracks.order(d, puuid)
    who = identify(mv, d, al, content)
    if len(who) < len(order) // 2:
        return None, f"only {len(who)} of {len(order)} players could be matched to the replay"
    chars = [mv["tracks"].get(who.get(p["subject"])) for p in order]
    starts, barrier = replay_file.clock(raw["events"], al, d)
    later = sorted(starts.values())
    idx = {p["subject"]: i for i, p in enumerate(order)}
    team = [p.get("teamId") for p in order]
    deaths = defaultdict(list)  # player index -> replay seconds of each death
    for k in d.get("kills") or []:
        if k.get("victim") in idx and k.get("gameTime") is not None:
            deaths[idx[k["victim"]]].append((k["gameTime"] + replay_file.offset_at(al, k.get("round"), k["gameTime"])) / 1000)
    seen = _sightings(d, order, al)
    ults = set()  # (replay seconds, player index) of every ultimate used (the event repeats while one is out)
    for e in raw["events"]:
        sid = al["ids"].get(e.get("player")) if e["kind"] == "characterUltimateUsed" else None
        if sid in idx and not any(q == idx[sid] and abs(t - e["t"] / 1000) < 20 for t, q in ults):
            ults.add((e["t"] / 1000, idx[sid]))
    revive = _revives(order, chars, deaths, ults, content)
    areas, area_ids = [], {}

    def area(x, y):
        a = _area(mapinfo, {"x": x, "y": y})
        if a not in area_ids:
            area_ids[a] = len(areas)
            areas.append(a)
        return area_ids[a]

    rounds = []
    for r in tr["rounds"]:
        n = r["n"]
        if n not in barrier:
            continue
        b = barrier[n] / 1000
        nxt = next((s / 1000 for s in later if s > starts.get(n, barrier[n])), None)
        stop = b + r["end"] + TAIL if nxt is None else min(nxt - 0.05, b + r["end"] + TAIL)
        count = max(0, int((stop - (b + T0)) * HZ) + 1)
        if not count:
            continue
        xs, ys, yaws, routes = [], [], [], []
        for p, ch in enumerate(chars):
            px, py, pv, route = [GONE] * count, [GONE] * count, [0] * count, []
            if ch is not None:
                dead = []
                for td in deaths[p]:
                    if b + T0 <= td <= stop:
                        back = _back(ch, td, stop, next((x for x in seen.get(p, ()) if td + 0.3 < x <= stop), None),
                                     any(td - 1 <= ut <= stop and team[q] == team[p] for ut, q in ults),
                                     revive.get((p, td)))
                        dead.append((td, back if back is not None else math.inf))
                held = None  # (area, since) waiting to count
                for i in range(count):
                    t = b + T0 + i / HZ
                    if any(d0 < t < d1 for d0, d1 in dead):
                        held = None
                        continue
                    at = _at(ch, t)
                    if at is None:
                        continue
                    x, y, yaw = at
                    u, v = y * xm + xa, x * ym + ya  # the minimap swaps x and y (rounds._project)
                    if not (-0.02 <= u <= 1.02 and -0.02 <= v <= 1.02):
                        px[i] = py[i] = OFF  # alive but off the map: the page keeps them where they left it
                        continue
                    px[i], py[i] = _pack(u), _pack(v)
                    a = math.radians(yaw)
                    pv[i] = int(round(math.degrees(math.atan2(math.cos(a) * ym, math.sin(a) * xm)) % 360 / 360 * 256)) % 256
                    # from the barriers dropping to the round's end (an area entered just before it still counts)
                    if i % ROUTE_STEP == 0 and b - 0.01 <= t <= b + r["end"] + ROUTE_HOLD:
                        here = area(x, y)
                        rt = max(0.0, round(t - b, 1))
                        if not route:
                            route.append([rt, here])
                        elif here == route[-1][1]:
                            held = None
                        elif held is None or held[0] != here:
                            held = (here, rt) if rt <= r["end"] else None
                        elif rt - held[1] >= ROUTE_HOLD:
                            if len(route) == 1 and held[1] - route[0][0] < 1:
                                route[0] = [route[0][0], here]  # left where they stood at once: start there
                            else:
                                route.append([held[1], here])
                            held = None
            xs.append(px)
            ys.append(py)
            yaws.append(pv)
            routes.append(route)
        rounds.append({"n": n, "s": count, "d": _encode(xs, ys, yaws), "routes": routes})
    if not rounds:
        return None, "no round of the replay lines up with the match"
    return {"v": VERSION, "hz": HZ, "t0": T0, "patch": raw.get("patch"), "agents": [p["agent"] for p in tr["players"]],
            "has": [c is not None for c in chars], "matched": sum(1 for c in chars if c is not None), "areas": areas,
            "rounds": rounds}, None
