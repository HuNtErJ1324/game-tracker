"""CS2's dashboard panels, built from stored matches and Steam's lifetime stats (server side)."""
from collections import Counter

from ... import db
from ..base import fmt_duration
from .common import GAME_ID, map_name
from .demo import weapon_name
from .matches import kills_in


def modes():
    counts = Counter((r["data"] or {}).get("queue") or "Unknown" for r in db.matches(GAME_ID, 150))
    if not counts:
        return []
    order = ("Premier", "Competitive", "Competitive / Premier", "Wingman", "Casual", "Deathmatch", "Arms Race")
    rank = lambda q: order.index(q) if q in order else len(order)
    out = [{"key": q, "label": q, "count": n} for q, n in sorted(counts.items(), key=lambda t: (rank(t[0]), -t[1]))]
    out[0]["default"] = True
    return out + [{"key": "all", "label": "All modes", "count": sum(counts.values())}]


def panels(mode=None):
    snap = db.latest_snapshot(GAME_ID, "cs2_lifetime")
    ms = [dict(r["data"], _id=r["id"]) for r in db.matches(GAME_ID, 150)]
    if mode not in (None, "all"):
        ms = [m for m in ms if (m.get("queue") or "Unknown") == mode]
    panels = [_lifetime_panel(snap["data"] if snap else None, ms)]
    if snap and mode not in (None, "all"):
        panels[0]["notes"].insert(0, f"Lifetime totals come from Steam and cover every mode; the tracked matches "
                                     f"below are {mode} only.")
    demos = [m for m in ms if m.get("source") == "demo"]
    if demos:
        panels.append(_maps_panel(demos))
    if ms:
        panels.append(_rounds_panel(ms))
    return panels


def _lifetime_panel(s, ms):
    p = {"title": "Counter-Strike 2", "tiles": [], "tables": [], "notes": [], "bars": []}
    if s:
        k, d = s.get("total_kills", 0), s.get("total_deaths", 0)
        rounds = s.get("total_rounds_played", 0)
        shots, hits = s.get("total_shots_fired", 0), s.get("total_shots_hit", 0)
        p["tiles"] += [
            {"label": "K/D", "value": f"{k / max(1, d):.2f}", "sub": f"{k:,} kills, {d:,} deaths"},
            {"label": "Headshot %", "value": f"{100 * s.get('total_kills_headshot', 0) / max(1, k):.1f}%"},
            {"label": "Damage / round", "value": round(s.get("total_damage_done", 0) / max(1, rounds)), "sub": f"{rounds:,} rounds"},
            {"label": "Accuracy", "value": f"{100 * hits / max(1, shots):.1f}%", "sub": f"{hits:,} / {shots:,} shots hit"},
            {"label": "Round win rate", "value": f"{100 * s.get('total_wins', 0) / max(1, rounds):.0f}%", "sub": f"{s.get('total_mvps', 0)} MVPs"},
            {"label": "Time in matches", "value": fmt_duration(s.get("total_time_played", 0))},
        ]
        weapons = []
        for key, val in s.items():
            if key.startswith("total_kills_") and key not in ("total_kills_headshot", "total_kills_enemy_weapon",
                                                              "total_kills_enemy_blinded", "total_kills_knife_fight",
                                                              "total_kills_against_zoomed_sniper") and val:
                w = key[len("total_kills_"):]
                fired, hit = s.get(f"total_shots_{w}"), s.get(f"total_hits_{w}")
                weapons.append((w, val, fired, hit))
        weapons.sort(key=lambda t: -t[1])
        if weapons:
            p["bars"].append({"title": "Kills by weapon (lifetime)", "items": [
                {"label": weapon_name(w), "value": v,
                 "display": f"{v:,}", "sub": f"{100 * h / f:.0f}% accuracy" if f and h else None}
                for w, v, f, h in weapons[:12]]})
        maps = []
        for key, val in s.items():
            if key.startswith("total_rounds_map_") and val:
                mp = key[len("total_rounds_map_"):]
                maps.append((map_name(mp), val, s.get(f"total_wins_map_{mp}", 0)))
        maps.sort(key=lambda t: -t[1])
        if maps:
            p["tables"].append({"title": "Maps (lifetime)", "columns": ["Map", "Rounds", "Rounds won", "Win %"], "rows": [
                [n, r, w, {"text": f"{100 * w // max(1, r)}%", "tone": "good" if w * 2 > r else "bad"}] for n, r, w in maps]})
        if s.get("last_match_kills") is not None:
            p["notes"].append(f"Last match per Steam: {s.get('last_match_kills')}/{s.get('last_match_deaths')} K/D, "
                              f"{s.get('last_match_wins')} rounds won, {s.get('last_match_damage')} damage, "
                              f"{s.get('last_match_mvps', 0)} MVPs.")
    else:
        p["notes"].append("No lifetime stats yet. They come from Steam's local stats cache and sync after you play.")
    if ms:
        p["tables"].append({"title": "Tracked matches", "columns": ["When", "Source", "Mode", "Map", "Result", "Rounds", "K/D/A", "ADR", "HS%", "MVPs"],
                            "rows": [[{"ts": m["start"]}, {"text": "Demo" if m.get("source") == "demo" else "Live"}, m["queue"], m["map"],
                                      {"text": ("Win" if m["won"] else "Loss" if m["won"] is False else "Unfinished" if m.get("partial") else "Draw")
                                               + (f" {m['rounds_won']}-{m['rounds_lost']}" if m.get("rounds_won") is not None else ""),
                                       "tone": "good" if m["won"] else "bad" if m["won"] is False else None},
                                      {"strip": [{"w": r["won"], "s": (r.get("side") or "?")[:1], "t": f"Round {r['n'] + 1}, {r.get('side') or '?'}: {'won' if r['won'] else 'lost'}, {kills_in(r)} kills"} for r in m["rounds"]]},
                                      f"{m['kills']}/{m['deaths']}/{m['assists']}", m["adr"],
                                      f"{m['hs_pct']}%" if m.get("hs_pct") is not None else "–", m.get("mvps", 0)] for m in ms[:20]],
                            "links": [f"#/match/{m['_id']}" for m in ms[:20]]})
    else:
        p["notes"].append("Match-by-match tracking uses CS2's official Game State Integration. The tracker installed its "
                          "config in CS2's cfg folder; it takes effect the next time CS2 starts.")
    if any(m.get("source") == "gsi" for m in ms[:20]) or not ms:
        p["notes"].append("For round maps, heatmaps and full scoreboards, download the match in CS2 (Watch > Your Matches). "
                          "The tracker reads new demos automatically.")
    return p


def _rounds_panel(ms):
    rows = [(m, r) for m in ms[:20] for r in m.get("rounds") or []]
    p = {"title": "CS2 rounds", "tiles": [], "tables": [], "notes": []}

    def summary(rs):
        return {"rounds": len(rs), "won": sum(r["won"] for r in rs), "kills": sum(kills_in(r) for r in rs),
                "deaths": sum(not r["survived"] for r in rs), "dmg": sum(r["damage"] for r in rs)}

    n = len(rows)
    multi = sum(1 for _, r in rows if kills_in(r) >= 2)
    p["tiles"] += [
        {"label": "Survived", "value": f"{100 * sum(r['survived'] for _, r in rows) // max(1, n)}%", "sub": f"of {n} rounds"},
        {"label": "Multi-kill rounds", "value": multi, "sub": f"{sum(1 for _, r in rows if kills_in(r) >= 3)} with 3+"},
        {"label": "Rounds with no damage", "value": f"{100 * sum(1 for _, r in rows if not r['damage']) // max(1, n)}%"},
    ]
    sides = {s: summary([r for _, r in rows if r.get("side") == s]) for s in ("ct", "t")}
    p["tables"].append({"title": "By side", "columns": ["Side", "Rounds", "Win %", "Kills / round", "Survived", "ADR"], "rows": [
        [{"ct": "CT", "t": "T"}[s], v["rounds"], f"{100 * v['won'] // max(1, v['rounds'])}%", f"{v['kills'] / max(1, v['rounds']):.2f}",
         f"{100 * (v['rounds'] - v['deaths']) // max(1, v['rounds'])}%", round(v["dmg"] / max(1, v["rounds"]))]
        for s, v in sides.items() if v["rounds"]]})
    econ = [r for m, r in rows if m["queue"] in ("Competitive", "Premier", "Wingman", "Casual", "Competitive / Premier")]
    buys = {b: summary([r for r in econ if r.get("buy") == b]) for b in ("pistol", "eco", "half", "full")}
    p["tables"].append({"title": "By your buy", "columns": ["Buy", "Rounds", "Win %", "K/D", "ADR"], "rows": [
        [{"pistol": "Pistol round", "eco": "Eco (under $1,500)", "half": "Half buy", "full": "Full buy ($3,700+)"}[b], v["rounds"],
         f"{100 * v['won'] // max(1, v['rounds'])}%", f"{v['kills'] / max(1, v['deaths']):.2f}", round(v["dmg"] / max(1, v["rounds"]))]
        for b, v in buys.items() if v["rounds"]]})
    ends = Counter(r.get("end") for _, r in rows if r.get("end"))
    p["tables"].append({"title": "How rounds ended", "columns": ["Ending", "Rounds", "You won"], "rows": [
        [e.capitalize(), c, sum(1 for _, r in rows if r.get("end") == e and r["won"])] for e, c in ends.most_common()]})
    p["notes"].append(f"From {n} rounds across {min(20, len(ms))} tracked matches.")
    return p


def _maps_panel(demos):
    p = {"title": "CS2 maps", "tiles": [], "tables": [], "notes": []}
    rows = [(m, r) for m in demos[:20] for r in m.get("rounds") or []]
    n = len(rows)
    deaths = [r for _, r in rows if r.get("death")]
    p["tiles"] += [
        {"label": "KAST", "value": f"{100 * sum(1 for _, r in rows if r.get('kast')) // max(1, n)}%", "sub": "kill, assist, survive or trade"},
        {"label": "First kills", "value": f"{100 * sum(1 for _, r in rows if r.get('fk')) // max(1, n)}%", "sub": "of rounds you opened"},
        {"label": "First deaths", "value": f"{100 * sum(1 for _, r in rows if r.get('fd')) // max(1, n)}%", "sub": "of rounds you died first"},
        {"label": "Deaths traded", "value": f"{100 * sum(1 for r in deaths if r.get('traded')) // max(1, len(deaths))}%", "sub": "avenged within 5 s"},
    ]
    maps, areas, nades = {}, Counter(), Counter()
    first_at = Counter()
    for m, r in rows:
        mp = maps.setdefault(m["map"], {"name": m["map"], "icon": m.get("map_icon"), "points": []})
        side = r.get("side")
        for k in r.get("kills") or []:
            if k.get("x") is not None:
                mp["points"].append({"x": k["x"], "y": k["y"], "kind": "kill", "side": side, "ts": m["start"], "lower": k.get("lower"),
                                     "label": f"Round {r['n'] + 1} ({(side or '?').upper()}): {k.get('weapon')} kill on {k.get('victim')} "
                                              f"at {k['t']}s, from {k.get('area') or '?'}"})
        d = r.get("death")
        if d:
            areas[(m["map"], d.get("area") or "?")] += 1
            if r.get("fd"):
                first_at[(m["map"], d.get("area") or "?")] += 1
            if d.get("x") is not None:
                mp["points"].append({"x": d["x"], "y": d["y"], "kind": "death", "side": side, "ts": m["start"], "first": r.get("fd"),
                                     "lower": d.get("lower"),
                                     "label": f"Round {r['n'] + 1} ({(side or '?').upper()}): died to {d.get('by')} ({d.get('weapon')}) "
                                              f"at {d['t']}s, {d.get('area') or '?'}" + (", first death" if r.get("fd") else "")})
        for u in r.get("utility") or []:
            nades[(m["map"], u["type"])] += 1
            if u.get("x") is not None:
                mp["points"].append({"x": u["x"], "y": u["y"], "kind": "utility", "side": side, "ts": m["start"], "lower": u.get("lower"),
                                     "label": f"Round {r['n'] + 1} ({(side or '?').upper()}): {u['type']} at {u['t']}s"})
    p["death_map"] = {"maps": sorted((v for v in maps.values() if v["icon"] and v["points"]), key=lambda v: -len(v["points"])),
                      "sides": [["ct", "CT"], ["t", "T"]], "heat": True}
    p["tables"].append({"title": "Where you die", "columns": ["Map", "Callout", "Deaths", "Died first there"],
                        "rows": [[mp, area, c, first_at[(mp, area)]] for (mp, area), c in areas.most_common(12)]})
    per_map = Counter(m["map"] for m, _ in rows)
    if nades:
        p["tables"].append({"title": "Your utility per round", "columns": ["Map", "Smokes", "Flashes", "HE", "Molotovs"],
                            "rows": [[mp, *[f"{nades[(mp, t)] / max(1, per_map[mp]):.2f}" for t in ("smoke", "flash", "he", "molotov")]]
                                     for mp in per_map]})
    p["notes"].append(f"From {len(demos)} downloaded demo{'s' if len(demos) != 1 else ''} ({n} rounds).")
    return p
