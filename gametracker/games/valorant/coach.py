"""VALORANT in words: the text the coach (Claude) is given about the player's history and about one match."""
import math
import re
from datetime import datetime

from ... import db
from .content import GAME_ID
from .stats import BUY_LABELS, pct, round_based, round_stats, standard
from .summary import CAREER_QUEUES

KEY_LABEL = {"c": "C", "q": "Q", "e": "E", "x": "X"}


def career_text(d):
    comp = d["queues"].get("competitive") or []
    lines = []
    if comp:
        games, wins = sum(r["games"] for r in comp), sum(r["wins"] for r in comp)
        peak = max(comp, key=lambda r: (r.get("peak_tier") or 0, r["start"] or 0))
        lines.append(f"Ranked history (Riot's record of every act): {len(comp)} acts, {games} competitive games, {wins} wins "
                     f"({100 * wins / games:.1f}%); peak {peak['peak_rank']} in {peak['act']}. By act, oldest first (final rank, games, win rate): "
                     + "; ".join(f"{r['act']} {r['rank']} {r['games']}G {pct(r['wins'], r['games'])}" for r in comp))
    other = [(CAREER_QUEUES[q], sum(r["games"] for r in rows), sum(r["wins"] for r in rows))
             for q, rows in d["queues"].items() if q != "competitive"]
    if other:
        lines.append("Other queues, all acts: " + "; ".join(f"{n} {g} games, {pct(w, g)} won" for n, g, w in other))
    return "\n".join(lines)


def lifetime_text(snap):
    d, o, a, df = snap["data"], snap["data"]["overall"], snap["data"].get("attack") or {}, snap["data"].get("defense") or {}
    when = datetime.fromtimestamp(d.get("imported") or snap["ts"]).strftime("%Y-%m-%d")
    lines = [f"Lifetime competitive stats from tracker.gg (all acts, imported {when}; tracker.gg has stored your matches for years, "
             f"so this covers far more than the recent matches below): {o.get('Matches Played')} matches, {o.get('Time Played')} played, "
             f"{o.get('Wins')}W-{o.get('Losses')}L-{o.get('Ties', 0)}T ({o.get('Win %')}), round win {o.get('Round Win %')}, "
             f"K/D {o.get('K/D Ratio')}, KAD {o.get('KAD Ratio')}, ACS {o.get('ACS')}, ADR {o.get('Damage/Round')}, "
             f"HS {o.get('Headshot %')}, KAST {o.get('KAST')}, DDΔ/round {o.get('DDΔ/Round')}, first bloods {o.get('First Bloods')} vs "
             f"first deaths {o.get('First Deaths')}, clutches {o.get('Clutches')} ({o.get('Clutches (1v1)')} 1v1, clutch rate "
             f"{o.get('Clutch %')}), {o.get('Aces')} aces, peak rank {o.get('Peak Rating')}."]
    for name, s in (("Attack", a), ("Defense", df)):
        if s:
            lines.append(f"{name}: round win {s.get('Round Win %')}, ACS {s.get('ACS')}, ADR {s.get('Damage/Round')}, "
                         f"K/D {s.get('K/D Ratio')}, KAST {s.get('KAST')}, first bloods {s.get('First Bloods')} vs first deaths {s.get('First Deaths')}.")
    if d.get("loadouts"):
        lines.append("By your buy: " + "; ".join(f"{x['loadout']} ({x['range']}) K/D {x['kd']}, ACS {x['acs']}, KAST {x['kast']}%"
                                              for x in d["loadouts"]))
    if d.get("roles"):
        lines.append("Roles: " + "; ".join(f"{x['role']} {x['wins']}W-{x['losses']}L ({x['win_pct']}%), KDA {x['kda']}" for x in d["roles"]))
    if d.get("agents"):
        lines.append("Agents (matches, win %, K/D, ACS, ADR, HS %, KAST): " + "; ".join(
            f"{x['agent']} {x['matches']}, {x['win_pct']}%, {x['kd']}, {x['acs']}, {x['adr']}, {x['hs_pct']}%, {x['kast']}%"
            for x in d["agents"][:14]))
    if d.get("maps"):
        lines.append("Maps (W-L, win %, K/D, ACS; your best agents there by win %): " + "; ".join(
            f"{x['map']} {x['wins']}-{x['losses']} {x['win_pct']}% K/D {x['kd']} ACS {x['acs']}"
            + (f" ({', '.join(t['agent'] + ' ' + format(t['win_pct'], 'g') + '%' for t in x.get('top_agents') or [])})" if x.get("top_agents") else "")
            for x in d["maps"]))
    if d.get("weapons"):
        lines.append("Weapons (kills, kills per match): " + ", ".join(
            f"{x['weapon']} {x['kills']} ({x['kills_per_match']}/match" + (f", HS {x['hs_pct']}%" if x.get("hs_pct") is not None else "") + ")"
            for x in d["weapons"][:10]))
    return "\n".join(lines)


def ability_text(m, r=None):
    """Ability use as text for the coach: the match summary, or one round's casts."""
    a = m.get("abilities") or {}
    # the slot letter is the ability (grenade, ability 1, ability 2, ultimate); the key is what the player presses
    name = lambda k: f"{(a.get('keys') or {}).get(k) or KEY_LABEL[k]} {a.get('names', {}).get(k) or ''}".strip()
    if r is not None:
        return ", ".join(f"{name(x['k'])} {'buy phase' if x['t'] < 0 else str(x['t']) + 's'}" for x in r.get("abilities") or [])
    if not a:
        return ""
    slots = "; ".join((f"{name(k)}: not recorded (its key wasn't being read then), Riot counted {c['riot'] if c['riot'] is not None else '?'}"
                       if c["status"] == "unrecorded" else f"{name(k)}: {c['timed']} timed of {c['riot'] if c['riot'] is not None else '?'} cast")
                      + (f", usually {a['per_slot'][k]['median_t']}s into the round" if (a.get("per_slot") or {}).get(k, {}).get("median_t") is not None else "")
                      for k, c in a["check"].items())
    return (f"Abilities (from their key presses{', read through their own keybinds' if a.get('keys') else ''}; "
            f"{'matches' if a['status'] == 'exact' else 'close to' if a['status'] == 'close' else 'does not match' if a['status'] == 'off' else 'no'} "
            f"Riot's cast counts): {slots}. "
            + (f"First ability after barriers drop: median {a['first_s']}s; " if a.get("first_s") is not None else "")
            + f"{a['buy_phase']} cast in buy phase; "
            + (f"died before using any ability in {a['deaths_no_util']} of {a['deaths']} deaths; " if a.get("deaths_no_util") is not None else "")
            + "ultimate in " + (f"rounds {', '.join(map(str, a['ult_rounds']))}." if a["ult_rounds"] else "no round."))


def replay_text(rr):
    """One round of a replay summary as coach text lines."""
    lines = []
    # a digest: where things landed, leaving out split-second impact objects (the database has every item)
    landed = [u for u in rr.get("utility") or [] if u["kind"] != "thrown" and not (u.get("dur") is not None and u["dur"] < 1)]
    if landed:
        lines.append("    utility: " + "; ".join(
            f"{u['t']}s {u['who'] or 'either team'} {u['agent']} {u['what']} at {u.get('area') or '?'}"
            + (f" for {u['dur']}s" if u.get("dur") else "") for u in landed[:16])
            + (f"; and {len(landed) - 16} more" if len(landed) > 16 else ""))
    if rr.get("ults"):
        lines.append("    ultimates: " + "; ".join(f"{u['t']}s {u['who'] or '?'} {u['agent'] or '?'}" for u in rr["ults"]))
    taken = [o for o in rr.get("orbs") or [] if o.get("taken") is not None]
    if taken:
        lines.append("    ult orbs taken: " + "; ".join(f"{o['taken']}s at {o.get('area') or '?'}" for o in taken))
    return lines


# Projectiles that don't start in their thrower's hand (Raze's bomblets, a trap's dart): not where anyone stood.
NOT_AT_THROWER = re.compile(r"Secondary|Spawner|Dart|ForObservers")


def reachable(tr, r, fixes, t, x, y):
    """Whether the player could have stood at x, y (minimap units) at second t, given where Riot saw them and their
    spawn. Weeds out a cast credited to the wrong player when both teams run the agent. Same rule as the match page."""
    m = tr.get("m") or 8
    if any(math.hypot(fx - x, fy - y) > m * (3 + 9 * abs(ft - t)) for ft, fx, fy in fixes):
        return False
    sp = (tr.get("spawn") or {}).get(r.get("side"))
    return not sp or math.hypot(sp[0] - x, sp[1] - y) <= m * (15 + 9 * t)


def routes_text(tr, routes, areas, has=None):
    """Each player's way through the round from a replay's exact movement: the callout areas they moved into, with
    the second they got there, until they died or the round was decided. `has` says which players the replay could
    be matched to; the others' way is unknown."""
    players = tr["players"]
    me = next((i for i, p in enumerate(players) if p.get("me")), None)

    def way(i):
        if has is not None and i < len(has) and not has[i]:
            return "(not in the replay)"
        return ", ".join(f"{t:g}s {areas[a] if 0 <= a < len(areas) else '?'}" for t, a in routes[i]) or "-"
    team = lambda side: "; ".join(f"{players[i]['agent']} {way(i)}" for i in range(len(players))
                                  if players[i]["team"] == side and i != me and i < len(routes))
    lines = []
    if me is not None and me < len(routes) and (has is None or has[me]):
        lines.append(f"    you went: {way(me)}")
    lines.append(f"    your team went: {team('ally') or '-'}")
    lines.append(f"    enemies went: {team('enemy') or '-'}")
    return lines


def positions_text(tr, r, rep=None, routes=None):
    """Where everyone stood at the moments that shaped one round (Riot records every living player's position at
    each kill, the plant and the defuse), and the places the player was seen at, in order. `routes` is
    (the round's routes, area names, which players have movement) when a replay gave everyone's exact movement: then
    everyone's way through the round replaces the places the player was seen at (unless the player's own movement
    is missing)."""
    players, areas = tr["players"], tr.get("areas") or []
    me = next((i for i, p in enumerate(players) if p.get("me")), None)
    name = lambda i: "you" if i == me else players[i]["agent"]
    where = lambda a: areas[a] if a is not None and 0 <= a < len(areas) else "?"
    at = {}
    for t, i, _x, _y, _v, a in r.get("pos") or []:
        at.setdefault(t, {})[i] = a
    lines = []

    def moment(label, t):
        seen = at.get(t)
        if not seen:
            return
        team = lambda side: ", ".join(f"{name(i)} {where(a)}" for i, a in sorted(seen.items()) if players[i]["team"] == side)
        lines.append(f"    at {label} {t:g}s: your team {team('ally') or '-'}; enemies {team('enemy') or '-'}")

    kills = r.get("kills") or []
    if kills:
        moment("the first kill", kills[0][0])
    if r.get("plant"):
        moment(f"the plant ({r['plant']['site']})", r["plant"]["t"])
    death = next((k for k in kills if k[2] == me), None)
    if death and death is not kills[0]:
        moment("your death", death[0])
    if routes:
        lines += routes_text(tr, *routes)
        has = routes[2] if len(routes) > 2 else None
        if has is None or me is None or me >= len(has) or has[me]:
            return lines
    mine = [(t, x, y) for t, i, x, y, _v, _a in r.get("pos") or [] if i == me]
    path = [(t, where(a), "") for t, i, _x, _y, _v, a in r.get("pos") or [] if i == me]
    path += [(u["t"], u.get("area") or "?", " (ability)") for u in (rep or {}).get("utility") or []
             if u.get("who") == "me" and u["kind"] == "thrown" and u["t"] >= 0 and not NOT_AT_THROWER.search(u["what"])
             and reachable(tr, r, mine, u["t"], u["x"] * 1000, u["y"] * 1000)]
    path.sort()
    steps = [x for k, x in enumerate(path) if k == 0 or x[1] != path[k - 1][1]]  # each place once until you move on
    if steps:
        lines.append("    you were at: " + ", ".join(f"{t:g}s {a}{c}" for t, a, c in steps))
    return lines


def match_context(m, extra=None):
    """Detailed text of one match for the coach. `extra` is the plugin's match_extra (where everyone was)."""
    res = ("won" if m["won"] else "lost" if m["won"] is False else "drew") if round_based(m) else f"placed {m['placement']}/{m['players']}"
    lines = [f"Match focus: {m['queue']} on {m['map']} as {m['agent']}, {res}"
             + (f" {m['rounds_won']}-{m['rounds_lost']}" if m.get("rounds_won") is not None else "")
             + f"; {m['kills']}/{m['deaths']}/{m['assists']}"
             + (f", ACS {m['acs']}, ADR {m['adr']}" if m.get("acs") is not None else "")
             + (f", HS {m['hs_pct']}%" if m.get("hs_pct") is not None else "")
             + (f", RR {m['rr_change']:+d}" if m.get("rr_change") is not None else "")]
    if m.get("abilities"):
        lines.append(ability_text(m))
    replay = {rr["n"]: rr for rr in (m.get("replay") or {}).get("rounds") or []}
    if replay:
        lines.append("The player saved this match's replay, so each round also lists all ten players' utility where it "
                     "landed (Riot's internal ability names; seconds after the barriers dropped, negative = buy phase), "
                     "ultimates and ult orbs. Who placed it comes from the agent, and when both teams run that agent, "
                     "from whose abilities were active at that instant.")
    tr = (extra or {}).get("tracks") or {}
    tr_rounds = {r["n"]: r for r in tr.get("rounds") or []} if tr.get("players") else {}
    pa = (extra or {}).get("paths") or {}
    has = pa.get("has")
    moved = ({r["n"]: (r.get("routes") or [], pa.get("areas") or [], has) for r in pa.get("rounds") or []}
             if tr_rounds and pa.get("agents") == [p["agent"] for p in tr["players"]] else {})
    if moved:
        missing = ["you" if p.get("me") else f"{p['agent']} ({'your team' if p['team'] == 'ally' else 'enemy'})"
                   for p, h in zip(tr["players"], has or []) if not h]
        lines.append("Positions are exact all through this match" + (f" for everyone but {', '.join(missing)} (not "
                     "matched to the replay: only Riot's positions at kills for them)" if missing else "")
                     + ": the saved replay was read for everyone's movement (eight times a second). Each round lists "
                     "where everyone stood at the first kill, the plant and your death (Riot's record), then the way each "
                     "player went: the callout areas they moved into, each with the second after the barriers dropped "
                     "they got there (counting only areas they stayed in at least 1.5 s), until they died or the round "
                     "was decided. Use it for timings, rotations, stacks and who was where when a fight started.")
    elif tr_rounds:
        lines.append("Positions are Riot's own, recorded for every living player at each kill, the plant and the defuse, so "
                     "they are exact at those instants (nothing is recorded in between). Each round lists where everyone "
                     "stood at the first kill, the plant and your death, and the places you were seen at in order"
                     + (" (with where you threw abilities from, out of the replay)" if replay else "") + ".")
    if m.get("scoreboard"):
        lines.append("Scoreboard (sorted by combat score):")
        for p in m["scoreboard"]:
            lines.append(f"  {'YOU ' if p['me'] else ''}{p['team']}{' (your party)' if p['party'] else ''} {p['agent']}"
                         f"{' ' + p['rank'] if p.get('rank') else ''}: {p['kills']}/{p['deaths']}/{p['assists']}"
                         + (f", ACS {p['acs']}, ADR {p['adr']}" if p.get("acs") is not None else "")
                         + (f", HS {p['hs_pct']}%" if p.get("hs_pct") is not None else "") + f", first kills {p['fk']}")
    for r in m.get("rounds") or []:
        kills = ", ".join(f"{k['weapon']} on {k['victim']} {k['t']}s from {k.get('area') or '?'}" for k in r["kills"])
        d = r["death"]
        econ = (f"team avg ${r['team_loadout']} vs enemy ${r['enemy_loadout']}" if r.get("team_loadout") is not None
                else f"buy {r['buy']} vs {r['enemy_buy']}")
        lines.append(f"R{r['n'] + 1} {r['side']} {'W' if r['won'] else 'L'} ({r.get('end')}), {econ}, you had "
                     f"{r.get('weapon') or 'no gun'} ${r.get('loadout')}: {kills or 'no kills'}; "
                     + (f"died {d['t']}s to {d['by']} ({d['weapon']}) at {d.get('area') or '?'}" + (", traded" if r["traded"] else "")
                        if d else "survived")
                     + (" [first kill]" if r["fk"] else "") + (" [first death]" if r["fd"] else "")
                     + (f"; spike planted {r['plant']['site']} at {r['plant']['t']}s" if r.get("plant") else "")
                     + (f"; abilities: {ability_text(m, r)}" if r.get("abilities") else ""))
        if r.get("feed"):
            lines.append("    feed: " + "; ".join(f"{f['t']}s {f['killer']}({f['ks']}) > {f['victim']}({f['vs']}) {f['weapon']}"
                                                  for f in r["feed"]))
        if r["n"] in tr_rounds:
            lines += positions_text(tr, tr_rounds[r["n"]], replay.get(r["n"]), moved.get(r["n"]))
        if r["n"] in replay:
            lines += replay_text(replay[r["n"]])
    return "\n".join(lines)


def coach_context():
    rank = db.latest_snapshot(GAME_ID, "val_rank")
    ms = [m["data"] for m in db.matches(GAME_ID, 30)]
    history = []  # all-time numbers first: the recent matches below are only a small sample
    car, life = db.latest_snapshot(GAME_ID, "val_career"), db.latest_snapshot(GAME_ID, "val_trackergg")
    if life:
        history.append(lifetime_text(life))
    if car:
        history.append(career_text(car["data"]))
    lines = []
    if rank:
        lines.append(f"Current rank: {rank['data']['rank']} ({rank['data'].get('rr')} RR)")
    for m in ms:
        if not round_based(m):
            lines.append(f"- {m['queue']} on {m['map']} as {m['agent']}: placed {m['placement']}/{m['players']}, "
                         f"{m['kills']}/{m['deaths']}/{m['assists']} (no rounds, so no ACS/ADR)")
            continue
        lines.append(f"- {m['queue']} on {m['map']} as {m['agent']}: "
                     f"{'W' if m['won'] else 'L' if m['won'] is False else 'D'} {m.get('rounds_won')}-{m.get('rounds_lost')}, "
                     f"{m['kills']}/{m['deaths']}/{m['assists']}, ACS {m['acs']}, ADR {m['adr']}, HS {m.get('hs_pct')}%, "
                     f"first kills {m.get('first_kills')}, placed {m['placement']}/{m['players']}"
                     + (f", RR {m['rr_change']:+d}" if m.get("rr_change") is not None else ""))
    st = round_stats(ms)
    if st:
        sd = st["sides"]
        lines += ["", f"Round analysis ({st['rounds']} rounds, last {st['matches']} matches on standard maps):",
                  f"KAST {pct(st['kast'], 1)}, first-kill rate {pct(st['fk'], 1)}, first-death rate {pct(st['fd'], 1)}, "
                  f"deaths traded {pct(st['traded'], 1)}",
                  "Sides: " + "; ".join(f"{k} {v['won']}/{v['rounds']} won, {v['kills']} kills, {v['deaths']} deaths, "
                                        f"{v['fk']} first kills, {v['fd']} first deaths" for k, v in sd.items() if v["rounds"]),
                  "Buys (your team): " + "; ".join(f"{BUY_LABELS[b]} {v['won']}/{v['rounds']} won, K/D {v['kills']}/{v['deaths']}"
                                                  for b, v in st["buys"].items() if v["rounds"]),
                  "Most common death spots: " + "; ".join(f"{mp} {area} x{n} ({fd} as first death)" for mp, area, n, fd in st["death_areas"][:8]),
                  "Kills by weapon: " + ", ".join(f"{w} {n}" for w, n in st["weapons"])]
        last = next((m for m in ms if standard(m) and m.get("rounds")), None)
        if last:
            lines += ["", f"Most recent round-by-round ({last['map']}, {last['queue']}):"]
            for r in last["rounds"]:
                kills = ", ".join(f"{k['weapon']} kill on {k['victim']} at {k['area']} {k['t']}s" for k in r["kills"])
                d = r["death"]
                lines.append(f"  R{r['n'] + 1} {r['side']} {'W' if r['won'] else 'L'} buy {r['buy']} vs {r['enemy_buy']} "
                             f"({r.get('weapon') or '-'}, ${r.get('loadout')}): {kills or 'no kills'}; "
                             + (f"died {d['t']}s to {d['by']} ({d['weapon']}) at {d['area']}" + (", traded" if r["traded"] else "")
                                if d else "survived")
                             + (" [first kill]" if r["fk"] else "") + (" [first death]" if r["fd"] else "")
                             + (f"; abilities: {ability_text(last, r)}" if r.get("abilities") else ""))
            if last.get("abilities"):
                lines.append("  " + ability_text(last))
    recent = "VALORANT recent matches (newest first):\n" + "\n".join(lines) if lines else ""
    return "\n\n".join(x for x in history + [recent] if x)
