"""Saved replays: what all ten players did with their utility, and where they went.

replay_file.py reads the .vrf container; this lines it up with Riot's match details and turns it into the `replay`
field of a stored match. On builds whose scramble is known, everyone's movement goes into its own record
(paths.py, snapshot `val_paths:<match id>`).
"""
import math
import os
import statistics
import time
from collections import Counter, defaultdict

import requests

from ... import net
from ...config import DATA_DIR
from . import movement, paths, replay_file, tracks
from .content import GAME_ID
from .rounds import spot


REPLAY_KINDS = {"GameObject": "placed", "Gameobject": "placed", "Patch": "placed", "Zone": "placed",  # Zone: Omen's smokes
                "Projectile": "thrown", "Pawn": "unit"}
REPLAY_SLOTS = {"4", "C", "Q", "E", "X"}  # Riot's internal slot letters; they don't map to the keys reliably
REPLAY_ROUND_ITEMS = 80
READ_BUDGET_S = 30     # seconds of replay reading per sync; the first replay is always read
READ_S_PER_MIB = 0.15  # what reading a 13.10 replay with everyone's movement costs (a 75 MB, 28-round match: ~8 s)


def _replay_owners(raw, al, players, by_dev):
    """Who placed an object when both teams run its agent. Returns owner(spawn, agent) -> PUUID or None.

    The owner is in the scrambled part of a replay, but two things in the clear give it away. Every player has their
    own ability actors, which appear where that player stands at the start of each half (the teams' spawns are far
    apart), or where they died for abilities used from the grave. And a player's ability actors get a burst of
    messages in the second before something of theirs appears."""
    team_of = {sid: p.get("teamId") for sid, p in players.items()}

    def dev_of(cls):
        tokens = cls.split("_")
        return next((tokens[i].lower() for i in (1, 2) if i < len(tokens) and tokens[i].lower() in by_dev), None)

    actors = sorted((a for a in raw["spawns"] if a["cls"].startswith("Ability_") and a.get("act") and dev_of(a["cls"])),
                    key=lambda a: a["t"])
    died = [(e["t"] / 1000, al["ids"].get(e.get("victim"))) for e in raw["events"] if e["kind"] == "characterDeath"]
    owner, wave = {}, []

    def settle(wave):
        if len(wave) < 20:  # not a half starting: an ability gained mid-round, at its owner's body if they just died
            for a in wave:
                dev = dev_of(a["cls"])
                near = [(abs(a["t"] - t), sid) for t, sid in died if sid in by_dev[dev] and -2.0 <= a["t"] - t <= 2.0]
                if len(by_dev[dev]) == 1:
                    owner[id(a)] = by_dev[dev][0]
                elif near:
                    owner[id(a)] = min(near)[1]
            return
        spots = defaultdict(list)  # team -> where its players with a one-team agent stand
        for a in wave:
            sids = by_dev[dev_of(a["cls"])]
            if len(sids) == 1:
                owner[id(a)] = sids[0]
                spots[team_of[sids[0]]].append((a["x"], a["y"]))
        centre = {tm: (statistics.fmean(x for x, _ in pts), statistics.fmean(y for _, y in pts)) for tm, pts in spots.items()}
        for a in wave:
            sids = by_dev[dev_of(a["cls"])]
            if len(sids) == 1 or not centre:
                continue
            far = {tm: math.hypot(a["x"] - cx, a["y"] - cy) for tm, (cx, cy) in centre.items()}
            tm = min(far, key=far.get)
            if len(far) == 1 and far[tm] > 3000:  # only one team's spawn is known, and this isn't in it
                tm = next((t for t in set(team_of.values()) if t != tm), None)
            owner[id(a)] = next((s for s in sids if team_of[s] == tm), None)

    for a in actors:
        if wave and a["t"] - wave[-1]["t"] > 1.0:
            settle(wave)
            wave = []
        wave.append(a)
    settle(wave)
    by_agent = defaultdict(list)
    for a in actors:
        if owner.get(id(a)):
            by_agent[dev_of(a["cls"])].append(a)
    made = []  # (spawn, agent, owner) already worked out, for things that come out of other things

    def busiest(s, dev, before, after):
        bits = Counter()
        for a in by_agent[dev]:
            if a["t"] <= s["t"] and (a["end"] is None or a["end"] >= s["t"] - before):
                bits[owner[id(a)]] += sum(n for t, n in a["act"] if -before <= t - s["t"] <= after)
        top = bits.most_common(2)
        return top[0][0] if top and top[0][1] >= 300 and (len(top) == 1 or top[0][1] >= 1.5 * top[1][1]) else None

    def who_made(s, dev):
        # the cast shows on the caster's ability actors in the same instant (a smoke confirmed on the map), or in
        # the second before (something thrown or set down by hand)
        sid = busiest(s, dev, 0.12, 0.12) or busiest(s, dev, 1.3, 0.4)
        if sid is None:  # it appeared as an enemy died (a Reyna soul orb): it's the killing team's
            fell = {team_of.get(v) for t, v in died if v and v not in by_dev[dev] and 0 <= s["t"] - t <= 0.15}
            if len(fell) == 1:
                sid = next((x for x in by_dev[dev] if team_of[x] not in fell), None)
        if sid is None:  # nobody cast just then: it came out of something else of this agent's
            landed = {o for p, dv, o in made if dv == dev and p["cls"].startswith("Projectile_") and p["end"] is not None
                      and abs(p["end"] - s["t"]) <= 0.3}
            if len(landed) == 1:
                sid = landed.pop()  # a projectile that ended as this appeared
            else:
                near = [(math.hypot(p["x"] - s["x"], p["y"] - s["y"]), o) for p, dv, o in made
                        if dv == dev and p["t"] <= s["t"] and (p["end"] is None or p["end"] >= s["t"] - 1.0)]
                near = [x for x in near if x[0] <= 400]  # e.g. a trap firing its dart
                if near and len({o for _, o in near}) == 1:
                    sid = near[0][1]
        if sid is not None:
            made.append((s, dev, sid))
        return sid

    return who_made


def summarize(raw, d, puuid, content):
    """What a saved replay adds to a match (see replay_file): per round, every player's utility, ultimates, weapons
    dropped mid-round and ult orbs, on the match's own round clock and map coordinates. `raw` is replay_file.read's
    result, `d` Riot's match details. None when the replay's deaths can't be lined up with Riot's kills."""
    al = replay_file.align(raw["events"], d.get("kills"))
    if not al:
        return None
    mapinfo = content["maps"].get(d["matchInfo"].get("mapId")) or {}
    players = {p["subject"]: p for p in d.get("players") or []}
    my_team = (players.get(puuid) or {}).get("teamId")

    def agent_of(sid):
        return content["agents"].get((players.get(sid, {}).get("characterId") or "").lower(), {})

    def who(sid):
        return "me" if sid == puuid else "ally" if players.get(sid, {}).get("teamId") == my_team else "enemy"

    by_dev = defaultdict(list)  # Riot's internal agent name (object classes carry it) -> the players on that agent
    for sid in players:
        if agent_of(sid).get("dev"):
            by_dev[agent_of(sid)["dev"].lower()].append(sid)
    starts, barrier = replay_file.clock(raw["events"], al, d)  # replay ms
    order = sorted(starts)

    def place(ms):
        """(round, seconds after its barriers dropped) for a replay time."""
        i = next((i for i in range(len(order) - 1, -1, -1) if starts[order[i]] <= ms), None)
        if i is None:
            return None, None
        return order[i], round((ms - barrier[order[i]]) / 1000, 1)

    def round_end(n):
        i = order.index(n)
        return starts[order[i + 1]] if i + 1 < len(order) else None

    who_made = _replay_owners(raw, al, players, by_dev)
    plants = [e["t"] for e in raw["events"] if e["kind"] == "spikePlanted"]   # replay ms
    deaths = [e["t"] for e in raw["events"] if e["kind"] == "characterDeath"]
    rounds = {n: {"n": n, "utility": [], "ults": [], "drops": [], "orbs": []} for n in order}
    for s in raw["spawns"]:
        n, t = place(s["t"] * 1000)
        if n is None:
            continue
        tokens = s["cls"].split("_")
        end, reset = s.get("end"), round_end(n)
        lasted = end is not None and (reset is None or end * 1000 < reset - 1000)  # gone before the round reset
        dur = round(end - s["t"], 1) if lasted else None
        where = spot(mapinfo, {"x": s["x"], "y": s["y"]})
        # GameObject_<agent>_<slot>_<name>, sometimes <slot>_<agent>, sometimes no slot at all
        at = next((i for i in (1, 2) if i < len(tokens) and tokens[i].lower() in by_dev), None)
        if tokens[0] in REPLAY_KINDS and at is not None:
            sids = by_dev[tokens[at].lower()]
            sid = sids[0] if len(sids) == 1 else who_made(s, tokens[at].lower())  # both teams have one: work it out
            what = [x for i, x in enumerate(tokens[1:], 1) if i != at and not (i <= 3 and x in REPLAY_SLOTS)] or tokens[-1:]
            if len(rounds[n]["utility"]) < REPLAY_ROUND_ITEMS:
                rounds[n]["utility"].append({"t": t, "agent": agent_of(sids[0]).get("name"),
                                             "who": who(sid) if sid else None,
                                             "what": " ".join(what), "kind": REPLAY_KINDS[tokens[0]], "dur": dur, **where})
        elif s["cls"] == "EquippableGroundPickup" and t >= 0:
            if not any(0 <= s["t"] * 1000 - d <= 1500 for d in deaths):  # a dead player's gun is already in the feed
                rounds[n]["drops"].append({"t": t, **where})
        elif s["cls"] == "UltPointOrb":
            rounds[n]["orbs"].append({"taken": round(t + dur, 1) if lasted else None, "_end": end * 1000 if lasted else None, **where})
    for rr in rounds.values():
        # Orbs also vanish together when the spike goes down or the round ends: only one disappearing on its own,
        # away from a plant, is somebody taking it.
        ends = [o["_end"] for o in rr["orbs"] if o["_end"] is not None]
        for o in rr["orbs"]:
            e = o.pop("_end")
            if e is not None and (sum(1 for x in ends if abs(x - e) <= 300) > 1 or any(abs(e - p) <= 500 for p in plants)):
                o["taken"] = None
    ulted = set()
    for e in raw["events"]:
        if e["kind"] != "characterUltimateUsed":
            continue
        n, t = place(e["t"])
        sid = al["ids"].get(e.get("player"))
        if (n, e.get("player")) in ulted:
            continue  # the replay repeats the event while one ultimate is out (each of Jett's knives, say)
        ulted.add((n, e.get("player")))
        if n is not None:
            rounds[n]["ults"].append({"t": t, "agent": agent_of(sid).get("name") if sid else None,
                                      "who": who(sid) if sid else None})
    return {"v": replay_file.VERSION, "patch": raw.get("patch"), "offset_ms": round(al["offset"]),
            "spread_ms": round(al["spread"]), "kills_matched": al["pairs"], "players_matched": len(al["ids"]),
            "rounds": [rounds[n] for n in order]}


def sync_saved(c, content, sink, have):
    """Read replays you saved for matches the tracker has, and add what they show to those matches."""
    state = os.path.join(DATA_DIR, "val_replays.json")
    todo, done = replay_file.pending(state)
    todo = [(mid, path) for mid, path in todo if f"val:{mid}" in have]  # others wait: their match may sync later
    if not todo:
        return []
    if not replay_file.available():
        return [f"{len(todo)} replay(s) waiting: pyooz isn't installed yet (restart the tracker)"]
    if not getattr(sink, "can_patch", False):
        return [f"{len(todo)} replay(s) waiting: the tracker server needs updating first"]
    ok, bad, stopped = [], [], None
    unknown = {}  # match id -> patch, for replays read before the tracker knew how to unscramble their patch
    began = time.monotonic()
    for mid, path in todo:
        if len(ok) + len(bad) >= 3:
            break  # a few a sync; the rest come next time
        try:
            with open(path, "rb"):  # in use or gone: try again next sync, and don't spend a Riot call on it
                size_mib = os.path.getsize(path) / 2 ** 20
        except OSError as e:
            print(f"[valorant] replay {mid} can't be opened right now ({e}); trying again next sync")
            continue
        if (ok or bad) and time.monotonic() - began + size_mib * READ_S_PER_MIB > READ_BUDGET_S:
            break  # reading everyone's movement takes a while: leave the rest for the next sync
        try:  # Riot first: when it doesn't answer, nothing is lost and no read is wasted
            d = c.get(f"/match-details/v1/matches/{mid}")
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else None
            if code is not None and 400 <= code < 500 and code not in (401, 403, 408, 425, 429):
                print(f"[valorant] replay {mid}: Riot has no details for its match ({code}), so it was left out")
                bad.append((mid, path))
                continue
            stopped = "Riot didn't answer, so the rest wait for the next sync"
            break
        except (net.Unavailable, requests.RequestException, ValueError) as e:
            stopped = str(e) if isinstance(e, net.Unavailable) else "Riot didn't answer, so the rest wait for the next sync"
            break
        try:
            raw = replay_file.read(path, moves=True)
            rep = summarize(raw, d, c.puuid, content)
        except OSError as e:
            print(f"[valorant] replay {mid} can't be read right now ({e}); trying again next sync")
            continue
        except Exception as e:
            print(f"[valorant] couldn't read replay {mid}: {type(e).__name__}: {e}")
            bad.append((mid, path))  # don't retry a broken replay every sync
            continue
        if rep is None:
            print(f"[valorant] replay {mid}: its deaths don't line up with Riot's kills, so it was left out")
            bad.append((mid, path))
            continue
        try:  # the round replay needs the match's tracks: a match older than Riot's latest 25 gets them only here
            tracks.send(c, content, sink, GAME_ID, mid, d)
        except Exception as e:
            print(f"[valorant] replay {mid}: its round replay wasn't sent: {type(e).__name__}: {e}")
        try:
            moves, why = paths.build(raw, d, c.puuid, content)
        except Exception as e:  # the movement is an extra: never lose the rest of the replay over it
            print(f"[valorant] replay {mid}: movement failed: {type(e).__name__}: {e}")
            moves, why = None, "the tracker hit an error reading it"
        rep["paths"] = "exact" if moves else why
        if movement.build_for(raw.get("patch")) is None and raw.get("patch"):
            unknown[mid] = raw["patch"]
        print(f"[valorant] replay {mid}: {rep['kills_matched']} kills matched within {rep['spread_ms']} ms, "
              f"{rep['players_matched']} players identified, {sum(len(r['utility']) for r in rep['rounds'])} utility items, "
              f"movement: {'%d players, %d rounds' % (moves['matched'], len(moves['rounds'])) if moves else why}")
        if moves:
            sink.snapshot(GAME_ID, f"val_paths:{mid}", moves)
        sink.patch(f"val:{mid}", GAME_ID, {"replay": rep})
        ok.append((mid, path))
    replay_file.mark_done(state, done, ok + bad, unknown)
    return [f"{len(ok)} replay{'s' if len(ok) != 1 else ''} read" + (f", {len(bad)} unusable" if bad else "")
            + (f" ({stopped})" if stopped else "")]
