"""League of Legends in words: the text the coach (Claude) is given about the player's history and about one match."""
from ... import db
from . import opgg
from .common import FULL_VERSION, GAME_ID, RANKED_NAMES, mmss, rank_text


def _matches(n):
    return [r["data"] for r in db.matches(GAME_ID, n * 2) if (r["data"] or {}).get("v", 0) >= FULL_VERSION
            and not r["data"].get("remake")][:n]


def coach_context():
    rows = _matches(20)
    rank = db.latest_snapshot(GAME_ID, "lol_rank")
    lines = []
    if rank:
        ranks = [f"{q.get('name') or RANKED_NAMES.get(q.get('queue'), q.get('queue'))} {rank_text(q['tier'], q.get('division'), q.get('lp')) if q.get('tier') else 'unranked'} "
                 f"({q['wins']}W/{q['losses']}L)" for q in rank["data"].get("queues") or []]
        lines.append(f"League of Legends account {rank['data'].get('name')}, level {rank['data'].get('level')}"
                     + (f"; {', '.join(ranks)}" if ranks else "; no ranked games this season"))
    mastery = db.latest_snapshot(GAME_ID, "lol_mastery")
    if mastery:
        lines.append("Most mastery: " + ", ".join(f"{c['champion']} {c['points']:,}" for c in mastery["data"].get("champions", [])[:8]))
    if not rows:
        return "\n".join(lines)
    wins = sum(1 for m in rows if m["won"])
    lines.append(f"Last {len(rows)} matches (newest first), {wins} won:")
    for m in rows:
        at10, at15 = (m.get("at") or {}).get("10") or {}, (m.get("at") or {}).get("15") or {}
        opp = (m.get("opponent") or {}).get("champion")
        early = sum(1 for d in m.get("deaths_at") or [] if d["t"] < 600)
        lines.append(
            f"- {m.get('queue')} {m['champion']}" + (f" {m['role_name']}" if m.get("role_name") else "")
            + (f" vs {opp}" if opp else "") + f": {'W' if m['won'] else 'L'}"
            + (f" ({m['lp_change']:+d} LP)" if isinstance(m.get("lp_change"), int) else "")
            + (f", placed {m['placement']}" if m.get("placement") else "")
            + f" in {mmss(m['length_sec'])}, {m['kills']}/{m['deaths']}/{m['assists']}, {m['cs']} CS ({m.get('cs_min')}/min), "
            f"{m['damage']:,} dmg ({m.get('dmg_share')}% of team), KP {m.get('kp')}%, vision {m.get('vision')}"
            + (f"; at 10 min CS {at10.get('cs')} vs {at10.get('opp_cs')}" if at10.get("opp_cs") is not None else "")
            + (f"; gold diff at 15 {at15['gd']:+,}" if at15.get("gd") is not None else "")
            + (f"; {early} death{'s' if early != 1 else ''} before 10 min" if early else "")
            + (f"; {m['live']['banked_sec'] // 60} min alive on 1,500+ unspent gold" if (m.get("live") or {}).get("banked_sec", 0) >= 60 else "")
            + "; items: " + ", ".join(i["name"] for i in m.get("items") or []))
    lines += _opgg(opgg.history_lines, rows)
    return "\n".join(lines)


def _opgg(fn, arg):
    """OP.GG's advice lines, or none when anything about them goes wrong: they never stop the rest."""
    try:
        return fn(arg)
    except Exception as e:
        print(f"[opgg] {fn.__name__}: {type(e).__name__}: {e}")
        return []


def match_context(m):
    if (m or {}).get("v", 0) < FULL_VERSION:
        return ""
    opp = m.get("opponent") or {}
    ally, enemy = (m.get("teams") or {}).get("ally") or {}, (m.get("teams") or {}).get("enemy") or {}
    lines = [f"Match focus: League of Legends {m.get('queue')} on {m.get('map')} (patch {m.get('patch')}), {m['champion']}"
             + (f" {m['role_name']}" if m.get("role_name") else "") + f" on {m.get('side')} side"
             + (f" against {opp['champion']}" if opp else "")
             + f", {'won' if m['won'] else 'lost'}" + (" (remake)" if m.get("remake") else "")
             + (f", placed {m['placement']} of {m.get('players')}" if m.get("placement") else "")
             + (f" ({m['lp_change']:+d} LP)" if isinstance(m.get("lp_change"), int) else "")
             + f" in {mmss(m['length_sec'])}.",
             f"You: {m['kills']}/{m['deaths']}/{m['assists']}, level {m.get('level')}, {m['cs']} CS ({m.get('cs_min')}/min, "
             f"{m.get('jungle_cs')} from monsters), {m['gold']:,} gold ({m.get('gpm')}/min), {m['damage']:,} damage to champions "
             f"({m.get('dpm')}/min, {m.get('dmg_share')}% of team), {m['taken']:,} taken, {m.get('mitigated', 0):,} mitigated, "
             f"{m.get('obj_damage', 0):,} to objectives, KP {m.get('kp')}%, vision {m.get('vision')} ({m.get('wards')} wards, "
             f"{m.get('control_wards')} control wards bought, {m.get('wards_killed')} cleared), CC {m.get('cc')} s",
             "Spells: " + ", ".join(s["name"] for s in m.get("spells") or []) + "; runes: " + ", ".join(m.get("runes") or []),
             f"Teams (yours / theirs): kills {ally.get('kills')} / {enemy.get('kills')}, gold {ally.get('gold', 0):,} / {enemy.get('gold', 0):,}, "
             f"towers {ally.get('towers')} / {enemy.get('towers')}, dragons {ally.get('dragons')} / {enemy.get('dragons')}, "
             f"grubs {ally.get('grubs')} / {enemy.get('grubs')}, heralds {ally.get('heralds')} / {enemy.get('heralds')}, "
             f"barons {ally.get('barons')} / {enemy.get('barons')}"]
    bans = [b["champion"] for side in (ally, enemy) for b in side.get("bans") or []]
    if bans:
        lines.append("Bans: " + ", ".join(bans))
    lines += _opgg(opgg.match_lines, m)
    sb = m.get("scoreboard") or []
    who = {p["pid"]: f"you ({p['champion']})" if p["me"] else f"{p['team']} {p['champion']}" for p in sb}
    lines.append("Scoreboard, everyone (role, level, K/D/A, CS, gold, damage to champions, damage taken, vision, KP, "
                 "and the rest of what Riot records; items at the end):")
    for p in sb:
        lines.append(f"  {'YOU ' if p['me'] else ''}{p['team']} {p['champion']} ({p.get('role') or '?'}): " + _player_line(p))
    tl = m.get("timeline") or {}
    if tl.get("t") and any(p.get("minutes") for p in sb):
        keep = [i for i, t in enumerate(tl["t"]) if t and (t // 60) % 2 == 0 or i == len(tl["t"]) - 1]
        lines.append("Everyone's gold / CS / level every 2 minutes (from Riot's timeline):")
        for p in sb:
            mn = p.get("minutes") or {}
            if mn.get("gold"):
                lines.append(f"  {who[p['pid']]}: " + "; ".join(
                    f"{'end' if i == len(tl['t']) - 1 else tl['t'][i] // 60}: {mn['gold'][i]:,}/{mn['cs'][i]}/{mn['level'][i]}"
                    for i in keep if i < len(mn["gold"])))
    if tl.get("t"):
        has_opp = "opp_gold" in tl
        lines.append("Each minute (minute: your gold / CS / level" + (" vs opponent gold / CS" if has_opp else "")
                     + "; team gold lead): " + "; ".join(
            f"{'end' if i == len(tl['t']) - 1 else t // 60}: {tl['gold'][i]:,}/{tl['cs'][i]}/{tl['level'][i]}"
            + (f" vs {tl['opp_gold'][i]:,}/{tl['opp_cs'][i]}" if has_opp else "")
            + f"; {tl['ally'][i] - tl['enemy'][i]:+,}" for i, t in enumerate(tl["t"]) if t and (t // 60) % 2 == 0 or i == len(tl["t"]) - 1))
    if m.get("path"):
        lines.append("Where you were each minute: " + "; ".join(f"{mn}: {w}" for mn, w in m["path"]))
    routes = (m.get("replay") or {}).get("routes")
    if not routes and any(p.get("path") for p in sb):  # without a replay's movement, Riot's minute-by-minute positions
        lines.append("Where everyone else was each minute (from Riot's timeline; map sides as you see them):")
        lines += [f"  {who[p['pid']]}: " + "; ".join(f"{mn}: {w}" for mn, w in p["path"]) for p in sb if p.get("path") and not p["me"]]
    if m.get("skills"):
        lines.append("Skill points in order: " + " ".join(s["key"] for s in m["skills"]))
    buys = lambda rows: ", ".join(f"{mmss(b['t'])} {b['name']}" + (f" (sold {mmss(b['sold'])})" if b.get("sold") else "")
                                  for b in rows if b.get("kind") not in ("consumable", "trinket"))
    if any(p.get("build") for p in sb):
        lines.append("Purchases, everyone (" + ("exact, from your replay" if m.get("builds_from") == "replay"
                                                 else "from the game's live feed, checked every 2 s")
                     + "; potions, wards and trinkets left out; sold = when it was sold):")
        lines += [f"  {who[p['pid']]}" + (" (your lane opponent)" if _is_opp(p, opp) else "") + ": " + buys(p["build"])
                  for p in sb if p.get("build")]
    else:
        if m.get("build"):
            lines.append("Purchases: " + buys(m["build"]))
        if m.get("opp_build") and opp:
            lines.append(f"Your lane opponent {opp['champion']}'s purchases (from the replay): " + buys(m["opp_build"]))
    for d in m.get("deaths_at") or []:
        lines.append(f"Death {mmss(d['t'])} to {d['by']}" + (f" (with {', '.join(d['helpers'])})" if d.get("helpers") else "")
                     + f" at {d.get('where')}, level {d.get('level')}: {d.get('enemies')} enemies took part, {d.get('allies')} of your allies "
                     + ("was" if d.get("allies") == 1 else "were") + " in the fight" + (f", in fight {d['fight'] + 1}" if d.get("fight") is not None else "")
                     + (f"; you had {d['gold']:,} gold unspent" if d.get("gold") is not None else "")
                     + (f"; dead {d['dead']} s" if d.get("dead") else ""))
    lines.append("Kills: " + (", ".join(f"{mmss(k['t'])} {k['victim']}{' solo' if k.get('solo') else ''} ({k.get('where')})"
                                        for k in m.get("kills_at") or []) or "none"))
    for i, f in enumerate(m.get("fights") or []):
        y = f["you"]
        lines.append(f"Fight {i + 1}, {mmss(f['t0'])}-{mmss(f['t1'])} at {f.get('where')}: your team lost {f['ally_deaths']}, theirs "
                     f"{f['enemy_deaths']}; " + (f"you: {y['kills']} kills, {y['assists']} assists{', died' if y['died'] else ''}" if y["there"] else "you weren't in it")
                     + (f"; then {'your team' if f['then']['team'] == 'ally' else 'they'} took {f['then']['name']}" if f.get("then") else ""))
    if m.get("objectives"):
        lines.append("Objectives: " + ", ".join(f"{mmss(o['t'])} {'we took' if o['team'] == 'ally' else 'they took'} {o['name']}"
                                                 + (" (you helped)" if o.get("you") else "") + (f" by {o['by']}" if o.get("by") else "")
                                                 for o in m["objectives"]))
    if m.get("kill_feed"):
        name = lambda pid: who.get(pid) or "?"
        lines.append("Every kill in the match (time: killer > victim, with who helped, where; fight number):")
        lines += [f"  {mmss(k['t'])}: {name(k['killer']) if k['killer'] else 'executed (tower, minion or monster)'} > {name(k['victim'])}"
                  + (f", with {', '.join(name(a) for a in k['assists'])}" if k.get("assists") else "")
                  + (f", at {k['where']}" if k.get("where") else "") + (f"; fight {k['fight'] + 1}" if k.get("fight") is not None else "")
                  for k in m["kill_feed"]]
    live = m.get("live")
    if live:
        lines.append(f"From the game's live feed: {live['banked_sec']} s alive holding 1,500+ unspent gold, peak {live['peak_gold']:,} gold, "
                     f"{live.get('dead_sec', 0)} s dead" + (f", steals: {', '.join(s['what'] + ' by ' + str(s['by']) for s in live['steals'])}" if live.get("steals") else ""))
    if m.get("replay"):
        lines += _replay_lines(m["replay"], opp, who, next((p["pid"] for p in sb if p["me"]), None))
    return "\n".join(lines)


def _is_opp(p, opp):
    return bool(opp) and p["team"] == "enemy" and p["champion"] == opp.get("champion") and p.get("name") == opp.get("name")


def _player_line(p):
    """One player's scoreboard line, with everything the client's record has about them."""
    n = lambda v: f"{v:,}" if isinstance(v, (int, float)) else "?"
    has = lambda *ks: all(isinstance(p.get(k), (int, float)) for k in ks)
    bits = [f"level {p.get('level')}", f"{p['kills']}/{p['deaths']}/{p['assists']}", f"KP {p.get('kp')}%",
            f"{p['cs']} CS" + (f" ({p['own_jungle']} monsters in own jungle, {p['enemy_jungle']} in the enemy's)"
                               if has("own_jungle", "enemy_jungle") and p["own_jungle"] + p["enemy_jungle"] else ""),
            f"{n(p['gold'])} gold" + (f" ({n(p['gold_spent'])} spent)" if has("gold_spent") else ""),
            f"{n(p['damage'])} damage to champions ({p.get('dmg_share')}% of team"
            + (f": {n(p['physical_damage'])} physical, {n(p['magic_damage'])} magic, {n(p['true_damage'])} true"
               if has("physical_damage", "magic_damage", "true_damage") else "") + ")",
            f"{n(p.get('taken'))} damage taken" + (f" ({n(p['physical_taken'])} physical, {n(p['magic_taken'])} magic, "
                                                    f"{n(p['true_taken'])} true)" if has("physical_taken", "magic_taken", "true_taken") else ""),
            f"{n(p.get('mitigated'))} mitigated", f"{n(p.get('healing'))} healing",
            f"{n(p.get('obj_damage'))} to objectives" + (f" ({n(p['turret_damage'])} to towers)" if has("turret_damage") else "")]
    if has("turrets", "inhibitors") and p["turrets"] + p["inhibitors"]:
        bits.append(f"destroyed {p['turrets']} towers and {p['inhibitors']} inhibitors")
    bits.append(f"vision {p.get('vision')} ({p.get('wards')} wards placed, {p.get('wards_killed')} cleared, "
                f"{p.get('control_wards')} control wards bought)")
    bits.append(f"CC score {p.get('cc')}" + (f", {p['cc_total']} s of CC dealt" if has("cc_total") else ""))
    if p.get("largest_crit"):
        bits.append(f"largest crit {n(p['largest_crit'])}")
    if p.get("longest_life"):
        bits.append(f"longest life {mmss(p['longest_life'])}")
    if p.get("spree"):
        bits.append(f"largest killing spree {p['spree']}")
    if p.get("multikills"):
        bits.append(", ".join(f"{v} {k} kill{'s' if v != 1 else ''}" for k, v in p["multikills"].items()))
    if p.get("firsts"):
        bits.append(", ".join(p["firsts"]))
    bits.append("spells " + " + ".join(s["name"] for s in p.get("spells") or []))
    if p.get("runes"):
        bits.append("runes " + ", ".join(p["runes"]))
    elif p.get("keystone"):
        bits.append(f"keystone {p['keystone']['name']}")
    if p.get("first_item"):
        bits.append(f"first item at {mmss(p['first_item'])}")
    return ", ".join(bits) + "; items: " + (", ".join(i["name"] for i in p.get("items") or []) or "none")


def _replay_lines(rp, opp, who=None, me=None):
    """What a replay you downloaded adds (see replay.py)."""
    y = rp.get("you") or {}
    c = y.get("casts") or {}
    out = [f"From your downloaded replay (patch {rp.get('patch')})" + ("; roles are Riot's own" if rp.get("riot_roles") else "")
           + f": casts Q {c.get('Q')}, W {c.get('W')}, E {c.get('E')}, R {c.get('R')}, summoners D {c.get('D')} / F {c.get('F')}; "
           f"{y.get('control_wards')} control wards placed; {y.get('own_jungle')} monsters killed in your jungle, "
           f"{y.get('enemy_jungle')} in the enemy's; {y.get('plates')} turret plates; {y.get('time_dead')} s dead; "
           f"{y.get('epic_damage') or 0:,} damage to epic monsters; {y.get('shielded') or 0:,} shielded and "
           f"{y.get('healed_allies') or 0:,} healed on teammates; {y.get('stolen') or 0} objectives stolen; "
           f"{y.get('items_bought')} items bought" + (f"; {y['disconnected']} s disconnected" if y.get("disconnected") else "")]
    if y.get("pings"):
        out.append("Your pings: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(y["pings"].items(), key=lambda kv: -kv[1])))
    if rp.get("level_race"):
        out.append("Level reached (you" + (f" vs {opp['champion']}" if opp else "") + "): " + "; ".join(
            f"{r['level']} at {mmss(r['you']) if r['you'] is not None else '?'}"
            + (f" vs {mmss(r['opp']) if r['opp'] is not None else '?'}" if opp else "") for r in rp["level_race"]))
    if rp.get("death_timers"):
        out.append("Your death timers: " + ", ".join(f"{mmss(t)} {round(s)} s" if s else f"{mmss(t)} (the game ended)"
                                                     for t, s in rp["death_timers"]))
    who = who or {}
    name = lambda p: who.get(p["pid"]) or f"{p['team']} {p['champion']}"
    if any("casts" in p for p in rp.get("players") or []):
        out.append("Everyone, from the replay's end-of-game stats and packets:")
        out += [f"  {name(p)}: " + _replay_player(p) for p in rp["players"]]
    elif rp.get("players"):
        out.append("Everyone (level 6 at, time dead, control wards placed, enemy-jungle monsters, turret plates, pings): " + "; ".join(
            f"{p['team']} {p['champion']} {mmss(p['lv6']) if p.get('lv6') else '-'}, {p.get('time_dead')} s, {p.get('control_wards')}, "
            f"{p.get('enemy_jungle')}, {p.get('plates')}, {p.get('pings')}" for p in rp["players"]))
    if rp.get("route"):
        out.append("Where you went (from the replay's movement, each time you moved to a new part of the map): "
                   + ", ".join(f"{mmss(t)} {w}" for t, w in rp["route"]))
    if rp.get("camps"):
        out.append("Jungle camps taken (from the replay: when the camp's last monster died, and the champion nearest it "
                   "then): " + ", ".join(f"{mmss(t)} {w}" + (f" ({c}, {team})" if c else " (no one close)")
                                       for t, w, c, team in rp["camps"]))
    routes = rp.get("routes") or {}
    if routes:
        out.append("Where everyone else went, the whole match (from the replay's movement: a new entry each time they "
                   "moved to a new part of the map; map sides as you see them):")
        out += [f"  {name(p)}: " + ", ".join(f"{mmss(t)} {w}" for t, w in routes[str(p["pid"])])
                for p in rp.get("players") or [] if p["pid"] != me and routes.get(str(p["pid"]))]
    elif rp.get("opp_route") and opp:
        out.append(f"Where {opp['champion']} went in the first {mmss(900)} (map sides as you see them): "
                   + ", ".join(f"{mmss(t)} {w}" for t, w in rp["opp_route"]))
    return out


def _replay_player(p):
    """One player's line from the replay: levels, deaths, casts, wards, jungle, plates, help to teammates, pings."""
    c = p.get("casts") or {}
    n = lambda v: f"{v:,}" if isinstance(v, (int, float)) else "?"
    bits = []
    if p.get("levels"):
        bits.append("reached level " + ", ".join(f"{lv} at {mmss(t)}" for lv, t in p["levels"] if lv in (2, 3, 6, 9, 11, 13, 16, 18)))
    bits.append(f"{p.get('time_dead')} s dead in all" + (": " + ", ".join(f"died {mmss(t)} for {round(s)} s" if s else f"died {mmss(t)} (the game ended)"
                                                                       for t, s in p["death_timers"]) if p.get("death_timers") else ""))
    bits.append(f"casts Q {c.get('Q')}, W {c.get('W')}, E {c.get('E')}, R {c.get('R')}, summoners {c.get('D')} / {c.get('F')}")
    bits.append(f"{p.get('control_wards')} control wards placed")
    bits.append(f"{p.get('own_jungle')} monsters in own jungle, {p.get('enemy_jungle')} in the enemy's")
    bits.append(f"{p.get('plates')} turret plates")
    bits.append(f"{n(p.get('epic_damage'))} damage to epic monsters" + (f", {p['stolen']} stolen" if p.get("stolen") else ""))
    if p.get("shielded") or p.get("healed_allies"):
        bits.append(f"{n(p.get('shielded'))} shielded and {n(p.get('healed_allies'))} healed on teammates")
    if p.get("cc_on_champions"):
        bits.append(f"{p['cc_on_champions']} s of CC on champions")
    if p.get("taken_from_champions"):
        bits.append(f"{n(p['taken_from_champions'])} damage taken from champions")
    bits.append(f"{p.get('items_bought')} items and {p.get('consumables')} consumables bought")
    if p.get("disconnected"):
        bits.append(f"{p['disconnected']} s disconnected")
    kinds = p.get("ping_kinds") or {}
    bits.append("pings: " + (", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) or "none"))
    return "; ".join(bits)
