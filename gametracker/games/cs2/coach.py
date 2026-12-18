"""CS2 in words: the text the coach (Claude) is given about the player's history and about one match."""
from collections import Counter

from ... import db
from .common import GAME_ID
from .matches import hs_in, kills_in


def match_context(m):
    if m.get("source") == "demo":
        return _demo_context(m)
    lines = [f"Match focus: CS2 {m['queue']} on {m['map']}, "
             f"{'won' if m['won'] else 'lost' if m['won'] is False else 'unfinished/draw'} {m.get('rounds_won')}-{m.get('rounds_lost')}; "
             f"{m['kills']}/{m['deaths']}/{m['assists']}, ADR {m['adr']}, HS {m.get('hs_pct')}%, MVPs {m.get('mvps')}"]
    for r in m.get("rounds") or []:
        lines.append(f"R{r['n'] + 1} {r.get('side') or '?'} {'W' if r['won'] else 'L'} ({r.get('end') or '?'}), "
                     f"start ${r.get('money')} / equipment ${r.get('loadout')} ({r.get('buy')}): {kills_in(r)} kills "
                     f"({hs_in(r)} HS), {r['damage']} dmg, {'survived' if r['survived'] else 'died'}")
    return "\n".join(lines)


def coach_context():
    snap = db.latest_snapshot(GAME_ID, "cs2_lifetime")
    lines = []
    if snap:
        s = snap["data"]
        keys = ["total_kills", "total_deaths", "total_kills_headshot", "total_rounds_played", "total_wins",
                "total_mvps", "total_damage_done", "total_shots_fired", "total_shots_hit", "total_time_played"]
        lines.append("CS2 lifetime: " + ", ".join(f"{k.replace('total_', '')} {s.get(k)}" for k in keys if s.get(k) is not None))
        lines.append("Last match (Steam): " + ", ".join(f"{k.replace('last_match_', '')} {v}" for k, v in s.items() if k.startswith("last_match_")))
    for m in [m["data"] for m in db.matches(GAME_ID, 15)]:
        lines.append(f"- {m['queue']} {m['map']}: {'W' if m['won'] else 'L' if m['won'] is False else '?'} "
                     f"{m.get('rounds_won')}-{m.get('rounds_lost')}, {m['kills']}/{m['deaths']}/{m['assists']}, ADR {m['adr']}, HS {m.get('hs_pct')}%")
    return "\n".join(lines)


def _demo_context(m):
    """Detailed text of a demo-parsed CS2 match for the coach (positions as callouts)."""
    lines = [f"Match focus (from demo): CS2 on {m['map']}, {'won' if m['won'] else 'lost' if m['won'] is False else 'draw'} "
             f"{m['rounds_won']}-{m['rounds_lost']}; {m['kills']}/{m['deaths']}/{m['assists']}, ADR {m['adr']}, HS {m.get('hs_pct')}%"]
    if m.get("scoreboard"):
        lines.append("Scoreboard: " + "; ".join(f"{'YOU ' if p['me'] else ''}{p['team']} {p['kills']}/{p['deaths']}/{p['assists']} "
                                                 f"ADR {p['adr']} HS {p.get('hs_pct')}% FK {p['fk']}" for p in m["scoreboard"]))
    for r in m.get("rounds") or []:
        kills = ", ".join(f"{k.get('weapon')} on {k.get('victim')} {k['t']}s from {k.get('area') or '?'}" + (" (HS)" if k.get("hs") else "")
                          for k in r.get("kills") or [])
        d = r.get("death")
        util = Counter(u["type"] for u in r.get("utility") or [])
        lines.append(f"R{r['n'] + 1} {r.get('side')} {'W' if r['won'] else 'L'} ({r.get('end')}), buy {r.get('buy')} vs {r.get('enemy_buy')} "
                     f"(you ${r.get('loadout')}, team avg ${r.get('team_loadout')}, enemy avg ${r.get('enemy_loadout')}): "
                     f"{kills or 'no kills'}; {r.get('damage')} dmg; "
                     + (f"died {d['t']}s to {d.get('by')} ({d.get('weapon')}) at {d.get('area') or '?'}" + (", traded" if r.get("traded") else "")
                        if d else "survived")
                     + (" [first kill]" if r.get("fk") else "") + (" [first death]" if r.get("fd") else "")
                     + (f"; utility: {', '.join(f'{v} {k}' for k, v in util.items())}" if util else "")
                     + (f"; bomb planted {r['plant'].get('site')} at {r['plant']['t']}s" if r.get("plant") else ""))
    return "\n".join(lines)
