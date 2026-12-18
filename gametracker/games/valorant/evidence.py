"""What the gaming PC saw of a match beyond Riot's data: the player's mouse and keyboard (inputs.py) and, with video
evidence on, frames from the NVIDIA recording (capture.py). Runs on the gaming PC, on a freshly built match summary."""
import statistics

from ... import capture, inputs
from . import api, keybinds
from .content import GAME_ID
from .rounds import BUY_PHASE_MS, round_starts

RIOT_CASTS = {"grenadeCasts": "c", "ability1Casts": "q", "ability2Casts": "e", "ultimateCasts": "x"}
REPORT_LEAD = 25.0   # grab the combat report this long before the next round's barriers drop: a few seconds into its buy phase
# HUD regions in units of the frame height (the HUD scales with height and hugs the corners, so this holds for
# 16:9, 16:10 and ultrawide): (edge, distance from that edge, top, width, height). Checked against a 1440p recording.
HUD = {"minimap": ("left", 0.0, 0.0, 0.46, 0.47), "feed": ("right", 0.52, 0.075, 0.52, 0.19),
       "report": ("right", 0.39, 0.14, 0.39, 0.72)}  # combat report: centred on the screen, grows both ways


SKIP_QUEUES = {"deathmatch", "hurm", "ggteam"}  # no rounds, so no death reviews: not recorded
SKIP_FLOWS = {"ShootingRange", "NewPlayerExperience", "ReplayNewPlayerExperience"}


def recording_state():
    """Whether a match worth recording is on right now (see GamePlugin.recording_state), from the client's presence."""
    st = api.match_state()
    if st is None:
        return None
    in_match = st["loop"] == "INGAME"
    return {"in_match": in_match,
            "record": in_match and st["queue"] not in SKIP_QUEUES and st["flow"] not in SKIP_FLOWS,
            "label": f"VALORANT {st.get('queue') or 'custom'} match", "info": {"queue": st.get("queue"), "map": st.get("map")}}


def add(s, d, puuid, content):
    """Add everything the PC saw to match summary `s` (built from Riot's details `d`)."""
    me = next((p for p in d.get("players") or [] if p["subject"] == puuid), {})
    agent = content["agents"].get((me.get("characterId") or "").lower(), {})
    _add_inputs(s, d, puuid, agent.get("abilities") or {}, (me.get("stats") or {}).get("abilityCasts"))
    _add_video(s)


def _add_video(s):
    """Frames from the last seconds before each death, cut from the NVIDIA recording of this match (when video
    evidence is on). Needs the input log's clock offset to find the deaths in the video. Runs on the gaming PC."""
    cap = capture.active()
    if not cap or not s["start"]:
        return
    off = (s.get("inputs") or {}).get("offset")
    t0 = s["start"]
    deaths = None if off is None else [(r["n"], t0 + r["death"]["gt"] / 1000 + off) for r in s["rounds"]
                                       if r.get("death") and r["death"].get("gt") is not None]
    # each death's combat report, as it shows a few seconds into the next round's buy phase
    gt0 = {r["n"]: r.get("gt0") for r in s["rounds"]}
    reports = None if off is None else {r["n"]: t0 + (gt0[r["n"] + 1] / 1000 - REPORT_LEAD) + off
                                        for r in s["rounds"] if r.get("death") and gt0.get(r["n"] + 1) is not None}
    video = cap.attach_match(GAME_ID, f"val:{s['match_id']}", t0, t0 + (s["length_sec"] or 0), deaths, reports,
                             hud=HUD, label="VALORANT")
    if video:
        s["video"] = video


def _add_inputs(s, d, puuid, ability_names=None, riot_casts=None):
    """Lines your mouse and keyboard log (if the tracker was reading it) up with the match, then adds what your
    hands were doing at each death, how you shot overall and when you used your abilities. Runs on the gaming PC."""
    kill_gt = [k["gameTime"] for k in d.get("kills") or [] if k.get("killer") == puuid and k.get("gameTime") is not None]
    if not kill_gt:
        kill_gt = [k["gt"] for r in s["rounds"] for k in r.get("kills") or [] if k.get("gt") is not None]
    t0, t1 = s["start"], s["start"] + (s["length_sec"] or 0)
    if not kill_gt or not t0:
        return
    kb = keybinds.load(puuid)  # your own binds: Q might be "last weapon" and an ability on a mouse button
    log = inputs.Log(t0 - 180, t1 + 180, game=GAME_ID, binds=kb["binds"] if kb else None)
    if log.empty():
        return
    off, share = inputs.align(log, [t0 + g / 1000 for g in kill_gt])
    s["inputs"] = {"aligned": off is not None, "share": share, "offset": off}
    if off is None:
        return
    for r in s["rounds"]:
        dth = r.get("death")
        if dth and dth.get("gt") is not None:
            dth.setdefault("facts", {}).update(inputs.death_facts(log, int((t0 + dth["gt"] / 1000 + off) * 1000)))
    fights = [int((t0 + k["gameTime"] / 1000 + off) * 1000) for k in d.get("kills") or []
              if puuid in (k.get("killer"), k.get("victim")) and k.get("gameTime") is not None]
    s["shots"] = inputs.shot_summary(log, int((t0 + off) * 1000), int((t1 + off) * 1000), fights)
    if s["rounds"]:
        _add_abilities(s, d, log, off, ability_names or {}, riot_casts or {}, (kb or {}).get("keys") or {})


def _pick_casts(presses, riot, unread=()):
    """Which presses were casts, per ability. Riot counts each ability's casts in the match, so when you pressed more
    often than you cast (no charges left, cancelled), the presses followed by a throw-click are kept if that's closer to
    Riot's count. Returns ({slot: [cast times]}, {slot: {"riot", "timed", "status"}}); status says how well it matched,
    or "unrecorded" for an ability on a key or button the tracker wasn't reading then (`unread`)."""
    casts, check = {}, {}
    for slot in "cqex":
        ps = [p for p in presses if p[1] == slot]
        n = riot.get(slot)
        if slot in unread:
            casts[slot] = []
            check[slot] = {"riot": n, "timed": None, "status": "unrecorded"}
            continue
        chosen = ps
        if n == 0:
            chosen = []  # Riot saw none: the presses did nothing (an ultimate that wasn't ready, say)
        elif n is not None and len(ps) > n:
            thrown = [p for p in ps if p[2] is not None]
            if abs(len(thrown) - n) < abs(len(ps) - n):
                chosen = thrown
        casts[slot] = [p[2] or p[0] for p in chosen]
        if n is not None or ps:
            diff = abs(len(chosen) - n) if n is not None else 0
            check[slot] = {"riot": n, "timed": len(chosen), "status": "unknown" if n is None else "exact" if diff == 0
                           else "close" if diff <= max(1, round(0.25 * n)) else "off"}
    return casts, check


def _add_abilities(s, d, log, off, names, riot_raw, keys=None):
    """When in each round you used each ability, from your ability key presses (read through your own keybinds),
    checked against Riot's count of casts for the match. Times are seconds after the barriers dropped; negative means
    the buy phase. `keys`: the key each ability slot is on, for display."""
    t0, starts = s["start"], round_starts(d)
    if not starts:
        return
    wall = lambda gt: int((t0 + gt / 1000 + off) * 1000)  # game time (ms) -> the input log's clock
    order = sorted(starts)
    presses = inputs.ability_presses(log, wall(starts[order[0]]) - 60000, int((t0 + (s["length_sec"] or 0) + off) * 1000))
    if not presses:
        return  # nothing recorded: logs from before ability keys were read, or the keys are bound elsewhere
    # an ability on a key or button this log couldn't hold (the thumb buttons weren't read before 2026-11-30)
    unread = {act for act in "cqex" if not any(log.binds.get(t) == act for t in log.readable)}
    casts, check = _pick_casts(presses, {RIOT_CASTS[k]: v for k, v in riot_raw.items() if k in RIOT_CASTS}, unread)
    rec = {r["n"]: r for r in s["rounds"]}
    for i, n in enumerate(order):
        # a round runs from its buy phase to the next round's (the first one also has the match's opening seconds)
        lo = wall(starts[n]) - (60000 if i == 0 else BUY_PHASE_MS + 2000)
        hi = wall(starts[order[i + 1]]) - BUY_PHASE_MS - 2000 if i + 1 < len(order) else float("inf")
        r = rec.get(n)
        if r is None:
            continue
        r["abilities"] = sorted(({"k": slot, "t": round((ms - wall(starts[n])) / 1000, 1)}
                                 for slot, times in casts.items() for ms in times if lo <= ms < hi), key=lambda a: a["t"])
        dth = r.get("death")
        if dth and dth.get("t") is not None and not unread:  # with an ability unread, "no utility" would be a guess
            before = [a for a in r["abilities"] if a["t"] <= dth["t"]]
            dth.setdefault("facts", {}).update({
                "util_before": len(before), "util_used": "".join(sorted({a["k"] for a in before}, key="cqex".index)),
                "last_util_s": round(dth["t"] - before[-1]["t"], 1) if before else None})
    rounds = [r for r in s["rounds"] if "abilities" in r]
    firsts = [next((a["t"] for a in r["abilities"] if a["t"] >= 0), None) for r in rounds]
    firsts = [t for t in firsts if t is not None]
    deaths = [r for r in rounds if r.get("death")]
    ranks = {"exact": 0, "close": 1, "off": 2}
    known = [c["status"] for c in check.values() if c["status"] in ranks]
    s["abilities"] = {
        "names": {k: names.get(k) for k in "cqex"}, "keys": {k: (keys or {}).get(k) or k.upper() for k in "cqex"}, "check": check,
        "status": max(known, key=ranks.get) if known else "unknown",
        "first_s": round(statistics.median(firsts), 1) if firsts and not unread else None,
        "buy_phase": sum(1 for r in rounds for a in r["abilities"] if a["t"] < 0),
        "deaths": len(deaths),
        "deaths_no_util": None if unread else sum(1 for r in deaths if not r["death"]["facts"].get("util_before")),
        "ult_rounds": [r["n"] + 1 for r in rounds if any(a["k"] == "x" for a in r["abilities"])],
        "per_slot": {k: {"rounds": sum(1 for r in rounds if any(a["k"] == k for a in r["abilities"])),
                         "median_t": round(statistics.median(ts), 1) if (ts := [a["t"] for r in rounds for a in r["abilities"]
                                                                              if a["k"] == k and a["t"] >= 0]) else None}
                     for k in "cqex" if casts.get(k)},
    }
