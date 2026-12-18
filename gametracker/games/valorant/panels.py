"""VALORANT's dashboard panels, built from stored matches and snapshots (server side)."""
import statistics
from collections import Counter, defaultdict
from datetime import datetime

from ... import db
from . import content
from .content import GAME_ID, queue_name
from .stats import BUY_LABELS, pct, round_based, round_stats, standard, tone_pct
from .summary import CAREER_QUEUES

TITLE = "VALORANT competitive"


# Mode selector order; anything else follows, most played first.
MODE_ORDER = ("Competitive", "Premier", "Unrated", "Swiftplay", "Spike Rush", "Deathmatch", "Team Deathmatch",
              "Escalation", "Replication", "Ability Draft", "New Map", "Custom")
PANEL_MATCHES = 150


# Rank ticks for the career chart: the first division of each rank (today's numbering).
TIER_TICKS = {3: "Iron 1", 6: "Bronze 1", 9: "Silver 1", 12: "Gold 1", 15: "Platinum 1", 18: "Diamond 1", 21: "Ascendant 1",
              24: "Immortal 1", 27: "Radiant"}


def _wl_tone(win_pct):
    return {"text": f"{win_pct:g}%", "tone": "good" if win_pct > 50 else "bad" if win_pct < 50 else None}


def round_chip(r):
    """One square in a match's round strip."""
    d = r.get("death")
    tip = (f"Round {r['n'] + 1}, {r.get('side') or '?'}, {BUY_LABELS.get(r.get('buy'), r.get('buy') or '')}: "
           f"{'won' if r['won'] else 'lost'}, {len(r['kills'])} kill{'s' if len(r['kills']) != 1 else ''}"
           + (f", died to {d['by']} at {d.get('area') or '?'}" if d else ", survived"))
    return {"w": r["won"], "s": (r.get("side") or "?")[0], "t": tip}


def modes():
    counts = Counter((m["data"] or {}).get("queue") for m in db.matches(GAME_ID, PANEL_MATCHES))
    if not counts:
        return []
    rank = lambda q: MODE_ORDER.index(queue_name(q)) if queue_name(q) in MODE_ORDER else len(MODE_ORDER)
    out = [{"key": q, "label": queue_name(q), "count": n}
           for q, n in sorted(counts.items(), key=lambda t: (rank(t[0]), -t[1]))]
    default = "Competitive" if "Competitive" in counts else max(counts, key=counts.get)
    for m in out:
        m["default"] = m["key"] == default
    return out + [{"key": "all", "label": "All modes", "count": sum(counts.values())}]


def panels(mode=None):
    allm = [m["data"] for m in db.matches(GAME_ID, PANEL_MATCHES)]
    ms = allm if mode in (None, "all") else [m for m in allm if m.get("queue") == mode]
    panels = [_main_panel(ms, mode)]
    if mode in (None, "all", "Competitive"):  # all-time numbers are competitive only
        icons = {m["agent"]: m.get("agent_icon") for m in reversed(allm) if m.get("agent")}
        try:  # every agent's icon, for ones you haven't played lately
            icons = {a["name"]: a["icon"] for a in content.load()["agents"].values()} | icons
        except Exception:
            pass
        life, car = db.latest_snapshot(GAME_ID, "val_trackergg"), db.latest_snapshot(GAME_ID, "val_career")
        panels += [p for p in (_lifetime_panel(life, icons) if life else None,
                               _career_panel(car) if car else None) if p]
    st = round_stats(ms)
    if st:
        panels.append(_rounds_panel(st))
    return panels


def _main_panel(ms, mode=None):
    rank = db.latest_snapshot(GAME_ID, "val_rank") if mode in (None, "all", "Competitive") else None
    p = {"title": "VALORANT, all modes" if mode == "all" else TITLE if mode is None else f"VALORANT {queue_name(mode)}",
         "tiles": [], "tables": [], "notes": []}
    if rank:
        r = rank["data"]
        p["tiles"].append({"label": "Rank", "value": r["rank"], "icon": r.get("icon"),
                           "sub": f"{r['rr']} RR" if r.get("rr") is not None else None})
        if r.get("season_games"):
            p["tiles"].append({"label": "Season", "value": f"{r['season_wins']}W / {r['season_games']}G",
                               "sub": f"{100 * r['season_wins'] // max(1, r['season_games'])}% win rate"})
    if not ms:
        p["notes"].append("No matches synced yet. Open the Riot Client and press Sync.")
        return p
    core = [m for m in ms if standard(m)]  # deathmatch and arena modes would skew ACS, ADR and K/D
    recent = core[:20]
    if recent:
        decided = [m for m in recent if m["won"] is not None]
        wins = sum(1 for m in decided if m["won"])
        k, d, a = (sum(m[x] for m in recent) for x in ("kills", "deaths", "assists"))
        hs = [m["hs_pct"] for m in recent if m.get("hs_pct") is not None]
        p["tiles"] += [
            {"label": f"Win rate (last {len(recent)})", "value": f"{100 * wins // max(1, len(decided))}%",
             "sub": f"{wins}W {len(decided) - wins}L" + (f" {len(recent) - len(decided)}D" if len(recent) > len(decided) else "")},
            {"label": "K/D", "value": f"{k / max(1, d):.2f}", "sub": f"{k}/{d}/{a} K/D/A"},
            {"label": "Avg ACS", "value": round(statistics.mean(m["acs"] for m in recent)),
             "sub": f"ADR {round(statistics.mean(m['adr'] for m in recent))}"},
            {"label": "Headshot %", "value": f"{statistics.mean(hs):.1f}%" if hs else "–"},
        ]
        if mode in (None, "all"):
            p["notes"].append("Win rate, K/D, ACS and headshot % count standard round-based games only "
                              "(not Deathmatch or arena modes). Pick a mode above to see those on their own.")
    elif ms:
        _casual(p, ms)
        return _recent_table(p, ms)
    agents = defaultdict(list)
    for m in core:
        agents[m["agent"]].append(m)
    p["tables"].append({"title": "Agents", "columns": ["Agent", "Games", "Win %", "K/D", "ACS"], "rows": [
        [{"text": n, "icon": g[0].get("agent_icon")}, len(g),
         f"{100 * sum(1 for x in g if x['won']) // len(g)}%",
         f"{sum(x['kills'] for x in g) / max(1, sum(x['deaths'] for x in g)):.2f}",
         round(statistics.mean(x["acs"] for x in g))]
        for n, g in sorted(agents.items(), key=lambda t: -len(t[1]))[:8]]})
    maps = defaultdict(list)
    for m in core:
        maps[m["map"]].append(m)
    p["tables"].append({"title": "Maps", "columns": ["Map", "Games", "Win %"], "rows": [
        [n, len(g), {"text": f"{100 * sum(1 for x in g if x['won']) // len(g)}%",
                     "tone": "good" if sum(1 for x in g if x["won"]) * 2 > len(g) else "bad"}]
        for n, g in sorted(maps.items(), key=lambda t: -len(t[1]))]})
    return _recent_table(p, ms)


def _casual(p, ms):
    """Modes without rounds (Deathmatch, Team Deathmatch, arenas): no ACS or ADR, placement or team result instead."""
    recent = ms[:20]
    k, d, a = (sum(m[x] for m in recent) for x in ("kills", "deaths", "assists"))
    decided = [m for m in recent if m.get("won") is not None]
    if decided:
        wins = sum(1 for m in decided if m["won"])
        p["tiles"].append({"label": f"Win rate (last {len(decided)})", "value": f"{100 * wins // len(decided)}%",
                           "sub": f"{wins}W {len(decided) - wins}L"})
    else:
        places = [m["placement"] for m in recent if m.get("placement")]
        if places:
            p["tiles"].append({"label": f"Avg placement (last {len(places)})", "value": f"#{statistics.mean(places):.1f}",
                               "sub": f"of {round(statistics.mean(m['players'] for m in recent if m.get('players')))} players, "
                                      f"{sum(1 for x in places if x == 1)} first places"})
    hs = [m["hs_pct"] for m in recent if m.get("hs_pct") is not None]
    p["tiles"] += [
        {"label": "K/D", "value": f"{k / max(1, d):.2f}", "sub": f"{k}/{d}/{a} K/D/A"},
        {"label": "Kills per game", "value": f"{k / len(recent):.1f}", "sub": f"{len(recent)} games"},
    ] + ([{"label": "Headshot %", "value": f"{statistics.mean(hs):.1f}%"}] if hs else [])  # Riot has no hit data for Deathmatch
    team = any(m.get("won") is not None for m in ms)
    result_col = "Win %" if team else "Avg place"
    res = lambda g: (f"{100 * sum(1 for x in g if x.get('won')) // len(g)}%" if team
                     else f"#{statistics.mean(x['placement'] for x in g):.1f}")
    for key, title in (("agent", "Agents"), ("map", "Maps")):
        groups = defaultdict(list)
        for m in ms:
            groups[m[key]].append(m)
        p["tables"].append({"title": title, "columns": [title[:-1], "Games", "K/D", "Kills / game", result_col], "rows": [
            [{"text": n, "icon": g[0].get("agent_icon")} if key == "agent" else n, len(g),
             f"{sum(x['kills'] for x in g) / max(1, sum(x['deaths'] for x in g)):.2f}",
             f"{sum(x['kills'] for x in g) / len(g):.1f}", res(g)]
            for n, g in sorted(groups.items(), key=lambda t: -len(t[1]))[:10]]})


def _recent_table(p, ms):
    def result(m):
        if not round_based(m):
            return {"text": f"#{m['placement']} of {m['players']}", "tone": "good" if m["placement"] == 1 else None}
        return {"text": ("Win" if m["won"] else "Loss" if m["won"] is False else "Draw")
                + (f" {m['rounds_won']}-{m['rounds_lost']}" if m.get("rounds_won") is not None else ""),
                "tone": "good" if m["won"] else "bad" if m["won"] is False else None}

    p["tables"].append({"title": "Recent matches", "columns":
                        ["When", "Mode", "Map", "Agent", "Result", "Rounds", "K/D/A", "ACS", "HS%", "RR"], "rows": [
        [{"ts": m["start"]}, m["queue"], m["map"], {"text": m["agent"], "icon": m.get("agent_icon")}, result(m),
         {"strip": [round_chip(r) for r in m.get("rounds") or []]} if m.get("rounds") else "",
         f"{m['kills']}/{m['deaths']}/{m['assists']}", m["acs"] if round_based(m) else "–",
         f"{m['hs_pct']}%" if m.get("hs_pct") is not None else "–",
         {"text": f"{m['rr_change']:+d}" if m.get("rr_change") is not None else "",
          "tone": "good" if (m.get("rr_change") or 0) > 0 else "bad" if (m.get("rr_change") or 0) < 0 else None}]
        for m in ms[:20]],
        "links": [f"#/match/val:{m['match_id']}" for m in ms[:20]]})
    return p


def _career_panel(snap):
    d = snap["data"]
    comp = d["queues"].get("competitive") or []
    if not comp:
        return None
    games, wins = sum(r["games"] for r in comp), sum(r["wins"] for r in comp)
    peak = max(comp, key=lambda r: (r.get("peak_tier") or 0, r["start"] or 0))
    p = {"title": "VALORANT career, every act", "tiles": [
        {"label": "Competitive games", "value": f"{games:,}", "sub": f"{wins:,} wins, {100 * wins / games:.1f}%"},
        {"label": "Acts played", "value": len(comp), "sub": f"since {comp[0]['act']}"},
        {"label": "Peak rank", "value": peak["peak_rank"], "icon": None, "sub": f"in {peak['act']}"},
    ], "tables": [], "notes": []}
    for q, rows in d["queues"].items():
        if q != "competitive":
            g, w = sum(r["games"] for r in rows), sum(r["wins"] for r in rows)
            p["tiles"].append({"label": CAREER_QUEUES[q], "value": f"{g:,} games", "sub": f"{pct(w, g)} won"})
    ranked = [r for r in comp if r.get("tier") and r.get("start")]
    if len(ranked) >= 2:
        names = {r["tier"]: r["rank"] for r in comp if r.get("tier")}
        p["timeline"] = {"title": "Rank at the end of each act", "line": True, "series": [{"name": "Final rank", "group": "rank", "points": [
            {"ts": r["start"], "v": r["tier"], "label": f"{r['act']}, {r['rank']} ({r['games']} games, {pct(r['wins'], r['games'])} won)"}
            for r in ranked]}], "ticks": [{"v": t, "label": names.get(t) or TIER_TICKS[t]} for t in TIER_TICKS]}
    p["tables"].append({"title": "Every act", "columns": ["Act", "Final rank", "Peak", "RR", "Games", "Win %"], "rows": [
        # RR above 100 only exists at Immortal and up (Episode 1 reported other numbers here)
        [r["act"], {"text": r["rank"], "icon": r.get("icon")}, r["peak_rank"],
         r["rr"] if r.get("tier") and r.get("rr") is not None and (r["rr"] <= 100 or r["tier"] >= 24) else "–", r["games"],
         tone_pct(r["wins"], r["games"])] for r in reversed(comp)]})
    p["notes"].append("From Riot's own record of every act you played: games, wins and rank. Riot keeps only your last 25 "
                      "matches in full, so detailed stats for older games come from tracker.gg above.")
    return p


def _lifetime_panel(snap, icons):
    d = snap["data"]
    o = d.get("overall") or {}
    when = datetime.fromtimestamp(d.get("imported") or snap["ts"])
    p = {"title": "Lifetime competitive (tracker.gg)", "tiles": [
        {"label": "Matches", "value": o.get("Matches Played", "–"), "sub": f"{o.get('Time Played', '')} played"},
        {"label": "Win rate", "value": o.get("Win %", "–"), "sub": f"{o.get('Wins')}W {o.get('Losses')}L"},
        {"label": "K/D", "value": o.get("K/D Ratio", "–"), "sub": f"KAD {o.get('KAD Ratio')}"},
        {"label": "ACS", "value": o.get("ACS", "–"), "sub": f"ADR {o.get('Damage/Round')}"},
        {"label": "Headshot %", "value": o.get("Headshot %", "–"), "sub": f"KAST {o.get('KAST')}"},
        {"label": "First bloods", "value": o.get("First Bloods", "–"), "sub": f"{o.get('First Deaths')} first deaths"},
        {"label": "Clutches", "value": o.get("Clutches", "–"), "sub": f"{o.get('Clutches (1v1)')} were 1v1s"},
        {"label": "Peak rank", "value": o.get("Peak Rating", "–"), "sub": f"now {o.get('Rating')}" if o.get("Rating") else None},
    ], "tables": [], "notes": []}
    p["tables"].append({"title": "Agents", "columns": ["Agent", "Matches", "Hours", "Win %", "K/D", "ACS", "ADR", "DDΔ", "HS %", "KAST"],
                        "rows": [[{"text": x["agent"], "icon": icons.get(x["agent"])}, x["matches"], f"{x['hours']:g}", _wl_tone(x["win_pct"]),
                                  f"{x['kd']:.2f}", x["acs"], x["adr"], f"{x['ddd']:+g}", f"{x['hs_pct']}%", f"{x['kast']}%"]
                                 for x in (d.get("agents") or [])[:14]]})
    p["tables"].append({"title": "Maps", "columns": ["Map", "W–L", "Win %", "K/D", "ACS", "Your best agents there"],
                        "rows": [[x["map"], f"{x['wins']}–{x['losses']}", _wl_tone(x["win_pct"]), f"{x['kd']:.2f}", x["acs"],
                                  ", ".join(f"{t['agent']} {t['win_pct']:g}%" for t in x.get("top_agents") or [])]
                                 for x in d.get("maps") or []]})
    sides = [(n, d.get(k) or {}) for n, k in (("Attack", "attack"), ("Defense", "defense"))]
    p["tables"].append({"title": "By side", "columns": ["Side", "Rounds", "Round win %", "ACS", "ADR", "K/D", "KAST", "First bloods", "First deaths"],
                        "rows": [[n, s.get("Rounds Played"), s.get("Round Win %"), s.get("ACS"), s.get("Damage/Round"), s.get("K/D Ratio"),
                                  s.get("KAST"), s.get("First Bloods"), s.get("First Deaths")] for n, s in sides if s]})
    p["tables"].append({"title": "By your buy", "columns": ["Buy", "Spent", "K/D", "ACS", "ADR", "KAST", "Kills", "Deaths"],
                        "rows": [[x["loadout"], x["range"], f"{x['kd']:.2f}", x["acs"], x["adr"], f"{x['kast']}%", f"{x['kills']:,}", f"{x['deaths']:,}"]
                                 for x in d.get("loadouts") or []]})
    p["tables"].append({"title": "Roles", "columns": ["Role", "W–L", "Win %", "KDA", "Kills / deaths / assists"],
                        "rows": [[x["role"], f"{x['wins']}–{x['losses']}", _wl_tone(x["win_pct"]), x["kda"], x["kda_totals"]]
                                 for x in d.get("roles") or []]})
    p["tables"].append({"title": "Weapons", "columns": ["Weapon", "Type", "Kills", "Kills / match", "Headshot %"],
                        "rows": [[x["weapon"], x["kind"], f"{x['kills']:,}", x["kills_per_match"], f"{x['hs_pct']:g}%" if x.get("hs_pct") is not None else "–"]
                                 for x in (d.get("weapons") or [])[:12]]})
    p["notes"].append(f"Your competitive record across every act, imported from tracker.gg on {when:%b} {when.day}, {when.year}. "
                      "It doesn't update on its own: ask for a re-import when you want newer numbers.")
    return p


def _rounds_panel(st):
    p = {"title": "VALORANT rounds", "tiles": [], "tables": [], "notes": []}
    sides = st["sides"]
    p["tiles"] += [
        {"label": "KAST", "value": pct(st["kast"], 1), "sub": "rounds with a kill, assist, survival or trade"},
        {"label": "First kills", "value": pct(st["fk"], 1), "sub": "of rounds you opened"},
        {"label": "First deaths", "value": pct(st["fd"], 1), "sub": "of rounds you died first"},
        {"label": "Deaths traded", "value": pct(st["traded"], 1), "sub": "avenged within 5 s"},
        {"label": "Attack", "value": pct(sides["attack"]["won"], sides["attack"]["rounds"]),
         "sub": f"{sides['attack']['won']}/{sides['attack']['rounds']} rounds won"},
        {"label": "Defense", "value": pct(sides["defense"]["won"], sides["defense"]["rounds"]),
         "sub": f"{sides['defense']['won']}/{sides['defense']['rounds']} rounds won"},
    ]
    p["death_map"] = {"maps": st["map_points"]}
    p["tables"].append({"title": "By side", "columns": ["Side", "Rounds", "Win %", "Kills / round", "Deaths / round", "First kills", "First deaths"],
                        "rows": [[side.title(), v["rounds"], tone_pct(v["won"], v["rounds"]),
                                  f"{v['kills'] / max(1, v['rounds']):.2f}", f"{v['deaths'] / max(1, v['rounds']):.2f}", v["fk"], v["fd"]]
                                 for side, v in sides.items() if v["rounds"]]})
    p["tables"].append({"title": "By buy (your team vs theirs)", "columns": ["Buy", "Rounds", "Win %", "K/D"],
                        "rows": [[BUY_LABELS[b], v["rounds"], tone_pct(v["won"], v["rounds"]), f"{v['kills'] / max(1, v['deaths']):.2f}"]
                                 for b, v in st["buys"].items() if v["rounds"]]})
    p["tables"].append({"title": "Where you die", "columns": ["Map", "Area", "Deaths", "Died first there"],
                        "rows": [[mp, area, n, fd] for mp, area, n, fd in st["death_areas"]]})
    p["tables"].append({"title": "Kills by weapon", "columns": ["Weapon", "Kills", "Share"],
                        "rows": [[w, n, pct(n, st["total_kills"])] for w, n in st["weapons"]]})
    p["notes"].append(f"From {st['rounds']} rounds across your last {st['matches']} matches on standard maps. "
                      "Buy breakdowns use Competitive, Unrated, Premier and Swiftplay only.")
    return p
