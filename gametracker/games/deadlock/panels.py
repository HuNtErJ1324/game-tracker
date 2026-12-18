"""Deadlock's dashboard panels, built from stored matches (server side)."""
from collections import Counter

from ... import db
from ..base import fmt_duration
from .common import GAME_ID, mmss

TITLE = "Deadlock"
ORDER = ("Ranked", "Unranked", "Placement", "Street Brawl", "Hero Labs", "Bot match", "Private lobby")


def _matches(mode=None, limit=150):
    ms = [dict(r["data"], _id=r["id"]) for r in db.matches(GAME_ID, limit)]
    return ms if mode in (None, "all") else [m for m in ms if m.get("queue") == mode]


def modes():
    counts = Counter(m.get("queue") or "Unknown" for m in _matches())
    if len(counts) < 2:
        return []
    rank = lambda q: ORDER.index(q) if q in ORDER else len(ORDER)
    out = [{"key": q, "label": q, "count": n} for q, n in sorted(counts.items(), key=lambda t: (rank(t[0]), -t[1]))]
    return [{"key": "all", "label": "All modes", "count": sum(counts.values()), "default": True}] + out


def panels(mode=None):
    ms = _matches(mode)
    out = [_overview(ms)]
    if ms:
        out.append(_fights_panel(ms[:30]))
    if any(m.get("replay") for m in ms):
        out.append(_replay_panel([m for m in ms[:30] if m.get("replay")]))
    return out


def _pct(n, d):
    return f"{100 * n // max(1, d)}%"


def _result(m):
    return {"text": "Win" if m["won"] else "Loss", "tone": "good" if m["won"] else "bad"}


def _overview(ms):
    p = {"title": TITLE, "tiles": [], "tables": [], "notes": [], "bars": []}
    rank = db.latest_snapshot(GAME_ID, "dl_rank")
    if rank and rank["data"].get("name"):
        p["tiles"].append({"label": "Rank", "value": rank["data"]["name"], "icon": rank["data"].get("icon")})
    if not ms:
        p["notes"] += [
            "No Deadlock matches yet. They sync a few minutes after you finish one, from deadlock-api.com.",
            "If a match doesn't show up, open it once in Deadlock (Profile > Match History): Steam then keeps its "
            "address on this PC and the tracker picks it up from there."]
        return p
    n, wins = len(ms), sum(1 for m in ms if m["won"])
    k, d, a = (sum(m[x] for m in ms) for x in ("kills", "deaths", "assists"))
    minutes = sum(m["length_sec"] for m in ms) / 60
    p["tiles"] += [
        {"label": "Win rate", "value": _pct(wins, n), "sub": f"{wins} won of {n}", "tone": "good" if wins * 2 > n else "bad" if wins * 2 < n else None},
        {"label": "K / D / A", "value": f"{k / n:.1f} / {d / n:.1f} / {a / n:.1f}", "sub": f"{(k + a) / max(1, d):.2f} KDA"},
        {"label": "Souls / min", "value": f"{round(sum(m['souls'] for m in ms) / max(1, minutes)):,}"},
        {"label": "Hero damage / min", "value": f"{round(sum(m['player_damage'] for m in ms) / max(1, minutes)):,}"},
        {"label": "Deaths / 10 min", "value": f"{10 * d / max(1, minutes):.1f}"},
        {"label": "Time in matches", "value": fmt_duration(minutes * 60)},
    ]
    heroes = {}
    for m in ms:
        h = heroes.setdefault(m["hero"], {"icon": m.get("hero_icon"), "n": 0, "w": 0, "k": 0, "d": 0, "a": 0, "souls": 0, "sec": 0})
        h["n"] += 1
        h["w"] += bool(m["won"])
        for key, src in (("k", "kills"), ("d", "deaths"), ("a", "assists"), ("souls", "souls"), ("sec", "length_sec")):
            h[key] += m[src]
    p["tables"].append({"title": "Heroes", "columns": ["Hero", "Matches", "Win %", "K / D / A", "KDA", "Souls / min"], "rows": [
        [{"text": name, "icon": h["icon"]}, h["n"], {"text": _pct(h["w"], h["n"]), "tone": "good" if h["w"] * 2 > h["n"] else "bad" if h["w"] * 2 < h["n"] else None},
         f"{h['k'] / h['n']:.1f} / {h['d'] / h['n']:.1f} / {h['a'] / h['n']:.1f}", f"{(h['k'] + h['a']) / max(1, h['d']):.2f}",
         f"{round(60 * h['souls'] / max(1, h['sec'])):,}"]
        for name, h in sorted(heroes.items(), key=lambda t: -t[1]["n"])]})
    shown = ms[:25]
    p["tables"].append({
        "title": "Matches", "columns": ["When", "Mode", "Hero", "Result", "Length", "K / D / A", "Souls", "Souls / min", "Hero damage", "Replay"],
        "rows": [[{"ts": m["start"]}, m.get("queue"), {"text": m["hero"], "icon": m.get("hero_icon")}, _result(m), mmss(m["length_sec"]),
                  f"{m['kills']} / {m['deaths']} / {m['assists']}", f"{m['souls']:,}", f"{m['spm']:,}", f"{m['player_damage']:,}",
                  "Read" if m.get("replay") else "–"] for m in shown],
        "links": [f"#/match/{m['_id']}" for m in shown]})
    bought = Counter()
    icons = {}
    for m in ms:
        for b in m.get("build") or []:
            bought[b["name"]] += 1
            icons[b["name"]] = b.get("icon")
    p["bars"].append({"title": "Items you buy most", "items": [
        {"label": name, "icon": icons[name], "value": c, "display": f"{c} of {n} matches"} for name, c in bought.most_common(10)]})
    p["notes"].append("Open a match for its top-down replay, soul graph, build order and every death.")
    return p


def _fights_panel(ms):
    p = {"title": "Deadlock deaths and fights", "tiles": [], "tables": [], "notes": []}
    deaths = [(m, d) for m in ms for d in m.get("deaths_at") or []]
    fights = [(m, f) for m in ms for f in m.get("fights") or []]
    joined = [f for _, f in fights if f["you"]["there"]]
    alone = [d for _, d in deaths if d.get("fight") is None and not d.get("allies")]
    outnumbered = [d for _, d in deaths if d.get("enemies", 0) > d.get("allies", 0) + 1]
    nd = max(1, len(deaths))
    p["tiles"] += [
        {"label": "Deaths with no ally near", "value": _pct(len(alone), nd), "sub": f"{len(alone)} of {len(deaths)}, outside team fights",
         "tone": "bad" if len(alone) * 3 > nd else None},
        {"label": "Deaths while outnumbered", "value": _pct(len(outnumbered), nd), "sub": "enemies nearby beat allies plus you"},
        {"label": "Team fights joined", "value": _pct(len(joined), len(fights)), "sub": f"{len(joined)} of {len(fights)}"},
        {"label": "Fights won when you're there", "value": _pct(sum(1 for f in joined if f["enemy_deaths"] > f["ally_deaths"]), len(joined)),
         "sub": "more of them died than of you"},
        {"label": "Time dead", "value": _pct(sum(d.get("respawn") or 0 for _, d in deaths), sum(m["length_sec"] for m in ms))},
    ]
    points = []
    for m, d in deaths:
        points.append({"x": d["x"], "y": d["y"], "kind": "death", "side": m.get("side"), "ts": m["start"],
                       "label": f"{m['hero']}, {mmss(d['t'])}: killed by {d['by']}, {d.get('where') or ''} "
                                f"({d.get('allies', 0)} allies and {d.get('enemies', 0)} enemies nearby)"})
    for m in ms:
        for k in m.get("kills_at") or []:
            points.append({"x": k["x"], "y": k["y"], "kind": "kill", "side": m.get("side"), "ts": m["start"],
                           "label": f"{m['hero']}, {mmss(k['t'])}: killed {k['victim']}, {k.get('where') or ''}"})
    icon = next((m.get("map_icon") for m in ms if m.get("map_icon")), None)
    if icon and points:
        p["death_map"] = {"maps": [{"name": "The map", "icon": icon, "points": points}], "heat": True,
                          "sides": [["Hidden King", "As Hidden King"], ["Archmother", "As Archmother"]]}
    killers = Counter(d["by"] for _, d in deaths)
    icons = {d["by"]: d.get("by_icon") for _, d in deaths}
    faced = Counter(l["hero"] for m in ms for l in m.get("scoreboard") or [] if l["team"] == "enemy")
    p["tables"].append({"title": "Who kills you", "columns": ["Hero", "Deaths to them", "Matches against", "Per match"], "rows": [
        [{"text": h, "icon": icons.get(h)}, c, faced.get(h, 0), f"{c / max(1, faced.get(h, 0)):.1f}"] for h, c in killers.most_common(10)]})
    when = Counter(min(4, d["t"] // 600) for _, d in deaths)
    played = Counter()
    for m in ms:
        for b in range(5):
            played[b] += max(0, min(m["length_sec"], (b + 1) * 600 if b < 4 else 10 ** 9) - b * 600)
    p["tables"].append({"title": "When you die", "columns": ["Stage", "Deaths", "Per 10 min played"], "rows": [
        [("0 to 10 min", "10 to 20 min", "20 to 30 min", "30 to 40 min", "After 40 min")[b], when.get(b, 0),
         f"{600 * when.get(b, 0) / played[b]:.1f}"] for b in range(5) if played[b] > 0]})
    p["notes"].append(f"From {len(ms)} matches. A team fight is three or more deaths close together; nearby means within "
                      f"about 2,000 units two seconds before the death.")
    return p


def _replay_panel(ms):
    p = {"title": "Deadlock replays", "tiles": [], "tables": [], "notes": [], "bars": []}
    casts, taken, sources = Counter(), Counter(), Counter()
    silent = total = 0
    for m in ms:
        r = m["replay"]
        for c in r.get("casts") or []:
            casts[c["name"]] += c["n"]
        for t in r.get("taken") or []:
            taken[t["hero"]] += t["damage"]
        for s in r.get("sources") or []:
            sources[s["name"]] += s["damage"]
        for d in (r.get("deaths") or {}).values():
            total += 1
            silent += not d.get("casts")
    minutes = max(1, sum(m["length_sec"] for m in ms) / 60)
    p["tiles"] += [
        {"label": "Replays read", "value": len(ms)},
        {"label": "Deaths with nothing used", "value": _pct(silent, total), "sub": f"{silent} of {total}: no ability or item in the last 10 s",
         "tone": "bad" if silent * 3 > max(1, total) else None},
        {"label": "Abilities and items used / min", "value": f"{sum(casts.values()) / minutes:.1f}"},
    ]
    p["bars"] += [
        {"title": "What your hero damage comes from", "items": [{"label": n, "value": v, "display": f"{v:,}"} for n, v in sources.most_common(8)]},
        {"title": "What you use most", "items": [{"label": n, "value": v, "display": f"{v / len(ms):.0f} per match"} for n, v in casts.most_common(8)]},
        {"title": "Who damages you most", "items": [{"label": n, "value": v, "display": f"{v:,}"} for n, v in taken.most_common(8)]},
    ]
    p["notes"].append("From the replay files of your recent matches, which the tracker downloads from Valve, reads and deletes.")
    return p
