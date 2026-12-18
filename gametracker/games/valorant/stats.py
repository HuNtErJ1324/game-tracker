"""Numbers worked out from stored matches, shared by the dashboard panels and the coach text."""
from collections import Counter

ECON_QUEUES = ("Competitive", "Unrated", "Premier", "Swiftplay", "Custom")  # modes where buying matters


def standard(m):
    """Round-based game on a regular map (not Deathmatch, not arena modes like Ability Draft on Gauntlet)."""
    return round_based(m) and (bool(m.get("map_icon")) if "map_icon" in m else True)  # v1 rows predate map_icon


def round_based(m):
    """Whether a stored match is a normal round-based game (older rows lack the flag)."""
    if "round_based" in m:
        return m["round_based"]
    return m["queue"] not in ("Deathmatch", "Team Deathmatch") and bool((m.get("rounds_won") or 0) + (m.get("rounds_lost") or 0))


BUY_LABELS = {"pistol": "Pistol", "eco": "Eco", "half": "Half buy", "full": "Full buy",
              "anti": "Full vs their eco/half", "upset": "Eco/half vs their full"}


def pct(a, b):
    return f"{round(100 * a / b)}%" if b else "–"


def tone_pct(a, b):
    return {"text": pct(a, b), "tone": None if not b else "good" if a * 2 > b else "bad" if a * 2 < b else None}


def round_stats(ms, limit=20):
    """Aggregate per-round data from the last `limit` round-based matches that have it."""
    games = [m for m in ms if standard(m) and m.get("rounds")][:limit]
    rows = [(m, r) for m in games for r in m["rounds"]]
    if not rows:
        return None
    n = len(rows)
    died = [r for _, r in rows if r["death"]]

    def summary(rs):
        return {"rounds": len(rs), "won": sum(r["won"] for r in rs), "kills": sum(len(r["kills"]) for r in rs),
                "deaths": sum(1 for r in rs if r["death"]), "fk": sum(r["fk"] for r in rs), "fd": sum(r["fd"] for r in rs)}

    econ = [r for m, r in rows if m["queue"] in ECON_QUEUES]
    buys = {b: summary([r for r in econ if r["buy"] == b]) for b in ("pistol", "eco", "half", "full")}
    buys["anti"] = summary([r for r in econ if r["buy"] == "full" and r["enemy_buy"] in ("eco", "half")])
    buys["upset"] = summary([r for r in econ if r["buy"] in ("eco", "half") and r["enemy_buy"] == "full"])

    areas, weapons, maps = Counter(), Counter(), {}
    for m, r in rows:
        mp = maps.setdefault(m["map"], {"name": m["map"], "icon": m.get("map_icon"), "points": []})
        when = m["start"]
        for k in r["kills"]:
            weapons[k["weapon"]] += 1
            if k.get("x") is not None:
                mp["points"].append({"x": k["x"], "y": k["y"], "kind": "kill", "side": r["side"], "ts": when,
                                     "label": f"Round {r['n'] + 1} ({r['side']}): {k['weapon']} kill on {k['victim']} at "
                                              f"{k['t']}s, from {k.get('area') or '?'}"})
        d = r["death"]
        if d:
            areas[(m["map"], d.get("area") or "?", r["fd"])] += 1
            if d.get("x") is not None:
                mp["points"].append({"x": d["x"], "y": d["y"], "kind": "death", "side": r["side"], "ts": when, "first": r["fd"],
                                     "label": f"Round {r['n'] + 1} ({r['side']}): died to {d['by']} ({d['weapon']}) at "
                                              f"{d['t']}s, {d.get('area') or '?'}" + (", first death" if r["fd"] else "")
                                              + (", traded" if r["traded"] else "")})
    death_areas = Counter()
    first_at = Counter()
    for (mp, area, fd), c in areas.items():
        death_areas[(mp, area)] += c
        if fd:
            first_at[(mp, area)] += c
    return {
        "matches": len(games), "rounds": n,
        "kast": sum(r["kast"] for _, r in rows) / n, "fk": sum(r["fk"] for _, r in rows) / n,
        "fd": sum(r["fd"] for _, r in rows) / n, "traded": sum(r["traded"] for r in died) / len(died) if died else 0,
        "sides": {side: summary([r for _, r in rows if r["side"] == side]) for side in ("attack", "defense")},
        "buys": buys,
        "death_areas": [(mp, area, c, first_at[(mp, area)]) for (mp, area), c in death_areas.most_common(12)],
        "weapons": weapons.most_common(10), "total_kills": sum(weapons.values()),
        "map_points": sorted((v for v in maps.values() if v["icon"] and v["points"]), key=lambda v: -len(v["points"])),
    }
