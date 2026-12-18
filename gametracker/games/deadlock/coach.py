"""Deadlock in words: the text the coach (Claude) is given about the player's history and about one match."""
from ... import db
from .common import GAME_ID, mmss


def _used(casts):
    return ", ".join(f"{c['name']} x{c['n']}" for c in casts) or "nothing"


def _damage(rows):
    return ", ".join(f"{r['hero']} {r['damage']:,}" for r in rows)


def coach_context():
    rows = [r["data"] for r in db.matches(GAME_ID, 20)]
    if not rows:
        return ""
    rank = db.latest_snapshot(GAME_ID, "dl_rank")
    n, wins = len(rows), sum(1 for m in rows if m["won"])
    lines = [f"Deadlock, last {n} matches: {wins} won"
             + (f"; rank {rank['data'].get('name')}" if rank and rank["data"].get("name") else "")]
    for m in rows:
        deaths = m.get("deaths_at") or []
        alone = sum(1 for d in deaths if d.get("fight") is None and not d.get("allies"))
        lines.append(f"- {m.get('queue')} {m['hero']} ({m.get('lane') or '?'} lane): {'W' if m['won'] else 'L'} in {mmss(m['length_sec'])}, "
                     f"{m['kills']}/{m['deaths']}/{m['assists']}, {m['souls']:,} souls ({m['spm']}/min), "
                     f"{m['player_damage']:,} hero dmg, {m['obj_damage']:,} objective dmg, {m['last_hits']} last hits, {m['denies']} denies"
                     + (f", {alone} deaths with no ally near" if deaths else "")
                     + f"; build: {', '.join(b['name'] for b in (m.get('build') or []) if not b.get('sold'))}")
    return "\n".join(lines)


def match_context(m):
    tl = m.get("timeline") or {}
    lines = [f"Match focus: Deadlock {m.get('queue')}, {m['hero']} ({m.get('lane') or '?'} lane, {m.get('side')} side), "
             f"{'won' if m['won'] else 'lost'} in {mmss(m['length_sec'])}; {m['kills']}/{m['deaths']}/{m['assists']}, "
             f"{m['souls']:,} souls ({m['spm']}/min), {m['last_hits']} last hits, {m['denies']} denies, level {m.get('level')}, "
             f"{m['player_damage']:,} hero damage, {m['obj_damage']:,} objective damage, {m['healing']:,} healing, "
             f"{m['taken']:,} damage taken, accuracy {m.get('accuracy')}%"]
    if m.get("ally_rank") or m.get("enemy_rank"):
        lines.append(f"Average rank: your team {m.get('ally_rank') or '?'}, enemy {m.get('enemy_rank') or '?'}")
    lines.append("Scoreboard (souls, K/D/A, hero dmg, objective dmg, healing, lane; final items):")
    for p in m.get("scoreboard") or []:
        lines.append(f"  {'YOU ' if p['me'] else ''}{p['team']} {p['hero']}: {p['souls']:,}, {p['kills']}/{p['deaths']}/{p['assists']}, "
                     f"{p['player_damage']:,}, {p['obj_damage']:,}, {p['healing']:,}, {p.get('lane') or '?'}; "
                     f"{', '.join(i['name'] for i in p.get('items') or [])}")
    if tl.get("t"):
        lines.append("Souls over time (minute: you / your team / enemy team): " + "; ".join(
            f"{t // 60}: {s:,} / {a:,} / {e:,}" for t, s, a, e in zip(tl["t"], tl["souls"], tl["ally"], tl["enemy"])))
    lines.append("Build order: " + ", ".join(f"{mmss(b['t'])} {b['name']} (T{b.get('tier')} {b.get('slot')})"
                                             + (f" sold {mmss(b['sold'])}" if b.get("sold") else "") for b in m.get("build") or []))
    lines.append("Ability points: " + ", ".join(f"{mmss(a['t'])} {a['name']}" + ("" if a["n"] == 1 else f" +{a['n'] - 1}")
                                                for a in m.get("abilities") or []))
    replay = m.get("replay") or {}
    for d in m.get("deaths_at") or []:
        r = (replay.get("deaths") or {}).get(str(d["t"]))
        lines.append(f"Death {mmss(d['t'])} to {d['by']} at {d.get('where')}: {d.get('allies', 0)} allies and {d.get('enemies', 0)} enemies nearby"
                     + (f", in fight {d['fight'] + 1}" if d.get("fight") is not None else ", not in a team fight")
                     + f", dead {d.get('respawn')}s"
                     + (f"; last 10 s: hero damage taken from {_damage(r['taken']) or 'nobody'}, dealt {r['dealt']:,}, "
                        f"used {_used(r['casts'])}" if r else ""))
    lines.append("Kills: " + (", ".join(f"{mmss(k['t'])} {k['victim']} ({k.get('where')})" for k in m.get("kills_at") or []) or "none"))
    for i, f in enumerate(m.get("fights") or []):
        r = (replay.get("fights") or {}).get(str(i))
        y = f["you"]
        lines.append(f"Fight {i + 1}, {mmss(f['t0'])}-{mmss(f['t1'])} at {f['where']}: your team lost {f['ally_deaths']}, theirs {f['enemy_deaths']}; "
                     + ("you weren't there" if not y["there"] else f"you got {y['kills']} kills{' and died' if y['died'] else ''}")
                     + (f"; hero damage your team {r['ally_damage']:,} vs theirs {r['enemy_damage']:,}, you dealt {r['dealt']:,} and took "
                        f"{r['taken']:,}, used {_used(r['casts'])}" if r else ""))
    lines.append("Objectives: " + ", ".join(f"{mmss(o['t'])} {'lost' if o['lost'] else 'took'} " + (f"{o['lane']} " if o.get("lane") else "") + o["name"]
                                             for o in m.get("objectives") or []))
    if m.get("mid_boss"):
        lines.append("Mid Boss: " + ", ".join(f"{mmss(b['t'])} {'your team' if b['yours'] else 'enemy'}" for b in m["mid_boss"]))
    if replay:
        lines.append("From the replay file. You used: " + _used(replay.get("casts") or [])
                     + ". Your hero damage came from: " + ", ".join(f"{s['name']} {s['damage']:,}" for s in replay.get("sources") or [])
                     + ". You damaged: " + _damage(replay.get("dealt") or [])
                     + ". Damaged you: " + _damage(replay.get("taken") or []))
    return "\n".join(lines)
