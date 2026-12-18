"""League of Legends dashboard panels and champion pages, built from stored matches (server side)."""
import re
import statistics
from collections import Counter, defaultdict
from urllib.parse import quote

from ... import db
from ..base import fmt_duration
from . import opgg
from .common import DIVISIONS, FULL_VERSION, GAME_ID, ROLE_NAMES, ROLES, TIERS, mmss, rank_text, skill_order

TITLE = "League of Legends"
ORDER = ("Ranked Solo/Duo", "Ranked Flex", "Normal Draft", "Quickplay", "Swiftplay", "Normal Blind", "Clash", "ARAM",
         "Arena", "Co-op vs AI", "Custom")
RANK_SERIES = {"RANKED_SOLO_5x5": "Solo/Duo", "RANKED_FLEX_SR": "Flex"}


def _matches(mode=None, limit=200):
    ms = [dict(r["data"], _id=r["id"]) for r in db.matches(GAME_ID, limit) if (r["data"] or {}).get("v", 0) >= FULL_VERSION]
    return ms if mode in (None, "all") else [m for m in ms if m.get("queue") == mode]


def _real(ms):
    return [m for m in ms if not m.get("remake")]


def _rift(ms):
    return [m for m in ms if m.get("map_id") == 11 and m.get("timeline")]


def modes():
    counts = Counter(m.get("queue") or "Unknown" for m in _matches())
    if len(counts) < 2:
        return []
    rank = lambda q: ORDER.index(q) if q in ORDER else len(ORDER)
    out = [{"key": q, "label": q, "count": n} for q, n in sorted(counts.items(), key=lambda t: (rank(t[0]), -t[1]))]
    return [{"key": "all", "label": "All modes", "count": sum(counts.values()), "default": True}] + out


def champ_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower()) or "unknown"


def champ_href(name):
    return f"#/hero/{quote(GAME_ID, safe='')}/{champ_key(name)}"


def _pct(n, d):
    return f"{round(100 * n / d)}%" if d else "–"


def _tone(n, d):
    return "good" if d and n * 2 > d else "bad" if d and n * 2 < d else None


def _avg(xs, fmt="{:.1f}"):
    xs = [x for x in xs if x is not None]
    return fmt.format(statistics.mean(xs)) if xs else "–"


def _signed(v, fmt="{:+,.0f}"):
    return fmt.format(v) if v is not None else "–"


def _result(m):
    if m.get("remake"):
        return {"text": "Remake", "tone": None}
    if m.get("round_based") is False and m.get("placement"):
        return {"text": f"#{m['placement']} of {m.get('players') or 8}", "tone": "good" if m["won"] else "bad"}
    lp = m.get("lp_change")
    return {"text": ("Win" if m["won"] else "Loss") + (f" {lp:+d} LP" if isinstance(lp, int) else ""),
            "tone": "good" if m["won"] else "bad"}


def _kda(ms):
    k, d, a = (sum(m[x] for m in ms) for x in ("kills", "deaths", "assists"))
    n = max(1, len(ms))
    return f"{k / n:.1f} / {d / n:.1f} / {a / n:.1f}", (k + a) / max(1, d)


def _match_rows(ms):
    return {"title": "Matches", "columns": ["When", "Mode", "Champion", "Role", "Result", "Length", "K / D / A", "CS", "Damage", "Vision"],
            "rows": [[{"ts": m["start"]}, m.get("queue"), {"text": m["champion"], "icon": m.get("champion_icon")},
                      m.get("role_name") or "–", _result(m), mmss(m["length_sec"]), f"{m['kills']} / {m['deaths']} / {m['assists']}",
                      f"{m['cs']} ({m.get('cs_min', 0)})", f"{m['damage']:,}", m.get("vision")] for m in ms],
            "links": [f"#/match/{m['_id']}" for m in ms]}


def panels(mode=None):
    ms = _matches(mode)
    out = [_overview(ms, mode)]
    real = _real(ms)
    rift = _rift(real)
    if rift:
        out.append(_early(rift[:40]))
    if any(m.get("deaths_at") is not None for m in real):
        out.append(_deaths(real[:40]))
    if rift:
        out.append(_objectives(rift[:40]))
    return out


def _rank_tiles():
    tiles = []
    snap = db.latest_snapshot(GAME_ID, "lol_rank")
    for q in (snap["data"].get("queues") if snap else None) or []:
        games = q["wins"] + q["losses"]
        if q.get("tier"):
            value = rank_text(q["tier"], q.get("division"))
            sub = f"{q.get('lp') or 0} LP · {q['wins']}W {q['losses']}L ({_pct(q['wins'], games)})"
        else:
            value, sub = "Unranked", (f"{q['provisional']} placement games left" if q.get("provisional") else f"{q['wins']}W {q['losses']}L")
        tiles.append({"label": q.get("name") or q["queue"], "value": value, "sub": sub, "icon": q.get("crest")})
    return tiles


def _rank_history():
    series = {}
    for snap in reversed(db.snapshots(GAME_ID, "lol_rank", 400)):
        for q in snap["data"].get("queues") or []:
            name, v = RANK_SERIES.get(q.get("queue")), (snap["data"].get("values") or {}).get(q.get("queue"))
            if not name or v is None:
                continue
            pts = series.setdefault(name, [])
            if not pts or pts[-1]["v"] != v:
                pts.append({"ts": snap["ts"], "v": v, "label": rank_text(q["tier"], q.get("division"), q.get("lp"))})
    if not any(len(p) >= 2 for p in series.values()):
        return None
    ticks = [{"v": i * 400 + d * 100, "label": f"{t.title()} {div}"} for i, t in enumerate(TIERS[:7])
             for div, d in DIVISIONS.items()] + [{"v": 7 * 400, "label": "Master"}]
    return {"title": "Rank history", "line": True, "ticks": ticks,
            "series": [{"name": n, "group": n.lower(), "points": pts} for n, pts in series.items() if pts]}


def _overview(ms, mode):
    p = {"title": TITLE, "tiles": _rank_tiles(), "tables": [], "notes": [], "bars": []}
    hist = _rank_history()
    if hist:
        p["timeline"] = hist
    real = _real(ms)
    old = sum(1 for r in db.matches(GAME_ID, 500) if (r["data"] or {}).get("v", 0) < FULL_VERSION)
    if old:
        p["notes"].append((f"{old} older matches stored before the tracker read League matches in full are" if old != 1 else
                           "1 older match stored before the tracker read League matches in full is")
                          + " left out of these stats. Matches still in the League client's history (its last 20 or so) "
                          "are fetched again in full on the next sync.")
    if not real:
        p["notes"].append("No matches synced yet. They sync a couple of minutes after a match ends while the League client "
                          "is open (or press Sync with the client open).")
        return p
    n, wins = len(real), sum(1 for m in real if m["won"])
    minutes = sum(m["length_sec"] for m in real) / 60
    kda, ratio = _kda(real)
    rift = [m for m in real if m.get("map_id") == 11]
    p["tiles"] += [
        {"label": "Win rate", "value": _pct(wins, n), "sub": f"{wins} won of {n}", "tone": _tone(wins, n)},
        {"label": "K / D / A", "value": kda, "sub": f"{ratio:.2f} KDA"},
        {"label": "Kill participation", "value": _avg([m.get("kp") for m in real], "{:.0f}%")},
        {"label": "Damage / min", "value": f"{round(sum(m['damage'] for m in real) / max(1, minutes)):,}",
         "sub": f"{_avg([m.get('dmg_share') for m in real], '{:.0f}%')} of your team's"},
    ]
    if rift:
        rmin = sum(m["length_sec"] for m in rift) / 60
        p["tiles"] += [
            {"label": "CS / min", "value": f"{sum(m['cs'] for m in rift) / max(1, rmin):.1f}", "sub": "Summoner's Rift"},
            {"label": "Gold / min", "value": f"{round(sum(m['gold'] for m in rift) / max(1, rmin)):,}"},
            {"label": "Vision / min", "value": f"{sum(m.get('vision') or 0 for m in rift) / max(1, rmin):.2f}"},
        ]
    p["tiles"].append({"label": "Time in matches", "value": fmt_duration(minutes * 60)})

    champs = defaultdict(list)
    for m in real:
        champs[m["champion"]].append(m)
    p["tables"].append({"title": "Champions", "columns": ["Champion", "Games", "Win %", "K / D / A", "KDA", "CS / min", "Damage / min", "KP"],
                        "rows": [[{"text": c, "icon": g[0].get("champion_icon")}, len(g),
                                  {"text": _pct(sum(x["won"] for x in g), len(g)), "tone": _tone(sum(x["won"] for x in g), len(g))},
                                  _kda(g)[0], f"{_kda(g)[1]:.2f}", _avg([x.get("cs_min") for x in g]),
                                  f"{round(sum(x['damage'] for x in g) / max(1, sum(x['length_sec'] for x in g) / 60)):,}",
                                  _avg([x.get("kp") for x in g], "{:.0f}%")]
                                 for c, g in sorted(champs.items(), key=lambda t: -len(t[1]))[:15]],
                        "links": [champ_href(c) for c, _ in sorted(champs.items(), key=lambda t: -len(t[1]))[:15]],
                        "link_title": "Open champion"})
    roles = defaultdict(list)
    for m in real:
        if m.get("role"):
            roles[m["role"]].append(m)
    if len(roles) > 1:
        p["tables"].append({"title": "Roles", "columns": ["Role", "Games", "Win %", "K / D / A", "CS / min"], "rows": [
            [ROLE_NAMES[r], len(roles[r]), {"text": _pct(sum(x["won"] for x in roles[r]), len(roles[r])), "tone": _tone(sum(x["won"] for x in roles[r]), len(roles[r]))},
             _kda(roles[r])[0], _avg([x.get("cs_min") for x in roles[r]])] for r in ROLES if roles.get(r)]})
    p["tables"].append(_match_rows(ms[:25]))
    mastery = db.latest_snapshot(GAME_ID, "lol_mastery")
    if mastery and mode in (None, "all"):
        p["bars"].append({"title": "Champion mastery", "items": [
            {"label": c["champion"], "icon": c.get("icon"), "value": c["points"], "display": f"{c['points']:,}",
             "sub": f"level {c['level']}" if c.get("level") else None, "href": champ_href(c["champion"])}
            for c in mastery["data"].get("champions", [])[:10]]})
    p["notes"].append("Open a match for its map of every kill and death, the gold graph, your build and skill order, and the full scoreboard.")
    return p


def _early(ms):
    p = {"title": "League early game", "tiles": [], "tables": [], "notes": [], "bars": []}
    at = lambda m, k, f: ((m.get("at") or {}).get(k) or {}).get(f)
    laned = [m for m in ms if at(m, "15", "gd") is not None]
    early_deaths = [sum(1 for d in m.get("deaths_at") or [] if d["t"] < 600) for m in ms]
    p["tiles"] += [
        {"label": "CS at 10 min", "value": _avg([at(m, "10", "cs") for m in ms], "{:.0f}"),
         "sub": f"opponents {_avg([at(m, '10', 'opp_cs') for m in ms], '{:.0f}')}"},
        {"label": "Gold lead at 15", "value": _avg([at(m, "15", "gd") for m in laned], "{:+,.0f}"),
         "sub": f"ahead in {_pct(sum(1 for m in laned if at(m, '15', 'gd') > 0), len(laned))} of {len(laned)} games",
         "tone": "good" if laned and statistics.mean(at(m, "15", "gd") for m in laned) > 0 else "bad" if laned else None},
        {"label": "CS lead at 10", "value": _avg([at(m, "10", "csd") for m in ms], "{:+.1f}")},
        {"label": "XP lead at 10", "value": _avg([at(m, "10", "xpd") for m in ms], "{:+,.0f}")},
        {"label": "Deaths before 10 min", "value": f"{statistics.mean(early_deaths):.1f}" if early_deaths else "–",
         "sub": "per game", "tone": "bad" if early_deaths and statistics.mean(early_deaths) >= 1.5 else None},
        {"label": "First blood", "value": _pct(sum(1 for m in ms if m.get("first_blood")), len(ms)), "sub": "got it or helped"},
        {"label": "Solo kills", "value": f"{sum(sum(1 for k in m.get('kills_at') or [] if k.get('solo')) for m in ms) / len(ms):.1f}", "sub": "per game"},
    ]
    jungle = [m for m in ms if m.get("role") == "JUNGLE"]
    if jungle:
        ganks = [sum(1 for e in (m.get("kills_at") or []) + (m.get("assists_at") or []) if e["t"] < 840 and "lane" in (e.get("where") or ""))
                 for m in jungle]
        starts = Counter(_first_side(m) for m in jungle)
        starts.pop(None, None)
        took = sum(1 for m in jungle for o in m.get("objectives") or [] if o["kind"] in ("dragon", "grubs", "herald") and o["team"] == "ally" and o["t"] < 1200)
        lost = sum(1 for m in jungle for o in m.get("objectives") or [] if o["kind"] in ("dragon", "grubs", "herald") and o["team"] == "enemy" and o["t"] < 1200)
        p["tiles"] += [
            {"label": "Jungle CS at 10", "value": _avg([at(m, "10", "jungle") for m in jungle], "{:.0f}"), "sub": f"{len(jungle)} jungle games"},
            {"label": "Ganks that worked", "value": f"{statistics.mean(ganks):.1f}", "sub": "lane kills or assists before 14 min, per game"},
            {"label": "Early objectives", "value": f"{took / len(jungle):.1f} : {lost / len(jungle):.1f}",
             "sub": "drakes, grubs, heralds before 20 min per game, yours : theirs",
             "tone": "good" if took > lost else "bad" if took < lost else None},
        ]
        if starts:
            p["tiles"].append({"label": "First clear starts", "value": starts.most_common(1)[0][0].title() + " side",
                               "sub": ", ".join(f"{s} {n}" for s, n in starts.most_common())})
    vs = defaultdict(list)
    for m in laned:
        vs[(m["champion"], (m.get("opponent") or {}).get("champion"))].append(m)
    if vs:
        rows = sorted(vs.items(), key=lambda t: -len(t[1]))[:12]
        p["tables"].append({"title": "Lane matchups", "columns": ["You", "Against", "Games", "Win %", "Gold lead at 15", "CS lead at 10", "XP lead at 10"], "rows": [
            [{"text": me, "icon": g[0].get("champion_icon")}, {"text": them or "?", "icon": (g[0].get("opponent") or {}).get("icon")}, len(g),
             {"text": _pct(sum(x["won"] for x in g), len(g)), "tone": _tone(sum(x["won"] for x in g), len(g))},
             _avg([at(x, "15", "gd") for x in g], "{:+,.0f}"), _avg([at(x, "10", "csd") for x in g], "{:+.1f}"),
             _avg([at(x, "10", "xpd") for x in g], "{:+,.0f}")] for (me, them), g in rows]})
    p["notes"].append(f"From {len(ms)} Summoner's Rift games. Leads are against the enemy in your role (worked out from where "
                      f"everyone spent the first ten minutes), from Riot's minute-by-minute timeline.")
    return p


def _first_side(m):
    """Which side of your jungle you were on at 2 and 3 minutes (from the match's per-minute positions)."""
    for minute, place in m.get("path") or []:
        if minute in (2, 3) and place.startswith("your jungle"):
            return "top" if "top side" in place else "bot"
    return None


def _deaths(ms):
    p = {"title": "League deaths and fights", "tiles": [], "tables": [], "notes": []}
    deaths = [(m, d) for m in ms for d in m.get("deaths_at") or []]
    fights = [(m, f) for m in ms for f in m.get("fights") or []]
    joined = [f for _, f in fights if f["you"]["there"]]
    alone = [d for _, d in deaths if not d.get("allies")]
    outnumbered = [d for _, d in deaths if d.get("enemies", 0) >= d.get("allies", 0) + 3]
    nd = max(1, len(deaths))
    p["tiles"] += [
        {"label": "Deaths per game", "value": f"{len(deaths) / max(1, len(ms)):.1f}"},
        {"label": "Deaths with no ally in the fight", "value": _pct(len(alone), len(deaths)), "sub": f"{len(alone)} of {len(deaths)}",
         "tone": "bad" if len(alone) * 2 > nd else None},
        {"label": "Deaths to three or more", "value": _pct(len(outnumbered), len(deaths)), "sub": "more enemies took part than allies, by 3+"},
        {"label": "Team fights joined", "value": _pct(len(joined), len(fights)), "sub": f"{len(joined)} of {len(fights)}"},
        {"label": "Fights won when you're in them", "value": _pct(sum(1 for f in joined if f["enemy_deaths"] > f["ally_deaths"]), len(joined)),
         "sub": "more of them died than of you"},
    ]
    with_live = [m for m in ms if m.get("live")]
    golds = [d["gold"] for _, d in deaths if d.get("gold") is not None]
    if with_live:
        p["tiles"] += [
            {"label": "Gold unspent when you die", "value": _avg(golds, "{:,.0f}"), "sub": f"over {len(golds)} deaths",
             "tone": "bad" if golds and statistics.mean(golds) >= 1200 else None},
            {"label": "Time alive on 1,500+ gold", "value": mmss(statistics.mean(m["live"]["banked_sec"] for m in with_live)),
             "sub": "per game: a back you could have taken"},
            {"label": "Time dead", "value": _pct(sum(m["live"].get("dead_sec") or 0 for m in with_live), sum(m["length_sec"] for m in with_live))},
        ]
    points = []
    for m, d in deaths:
        if d.get("x") is not None:
            points.append({"x": d["x"], "y": d["y"], "kind": "death", "side": m.get("side"), "ts": m["start"],
                           "label": f"{m['champion']}, {mmss(d['t'])}: killed by {d['by']}"
                                    + (f" with {', '.join(d['helpers'])}" if d.get("helpers") else "") + f", {d.get('where') or ''}"})
    for m in ms:
        for k in m.get("kills_at") or []:
            if k.get("x") is not None:
                points.append({"x": k["x"], "y": k["y"], "kind": "kill", "side": m.get("side"), "ts": m["start"],
                               "label": f"{m['champion']}, {mmss(k['t'])}: killed {k['victim']}{' (solo)' if k.get('solo') else ''}, {k.get('where') or ''}"})
    icon = next((m.get("map_icon") for m in ms if m.get("map_id") == 11 and m.get("map_icon")), None)
    if icon and points:
        p["death_map"] = {"maps": [{"name": "Summoner's Rift", "icon": icon, "points": points}], "heat": True,
                          "sides": [["Blue", "On Blue side"], ["Red", "On Red side"]]}
    killers = Counter(d["by"] for _, d in deaths)
    icons = {d["by"]: d.get("by_icon") for _, d in deaths}
    faced = Counter(l["champion"] for m in ms for l in m.get("scoreboard") or [] if l["team"] == "enemy")
    p["tables"].append({"title": "Who kills you", "columns": ["Champion", "Deaths to them", "Games against", "Per game"], "rows": [
        [{"text": c, "icon": icons.get(c)}, k, faced.get(c, 0), f"{k / max(1, faced.get(c, 0)):.1f}"] for c, k in killers.most_common(10)]})
    places = Counter(_place(d.get("where")) for _, d in deaths)
    p["tables"].append({"title": "Where you die", "columns": ["Place", "Deaths", "Share"], "rows": [
        [w, c, _pct(c, len(deaths))] for w, c in places.most_common(8)]})
    when = Counter(min(3, d["t"] // 600) for _, d in deaths)
    played = Counter()
    for m in ms:
        for b in range(4):
            played[b] += max(0, min(m["length_sec"], (b + 1) * 600 if b < 3 else 10 ** 9) - b * 600)
    p["tables"].append({"title": "When you die", "columns": ["Stage", "Deaths", "Per 10 min played"], "rows": [
        [("0 to 10 min", "10 to 20 min", "20 to 30 min", "After 30 min")[b], when.get(b, 0), f"{600 * when.get(b, 0) / played[b]:.1f}"]
        for b in range(4) if played[b] > 0]})
    p["notes"].append(f"From {len(ms)} games. A team fight is three or more kills close together. Allies in the fight are your "
                      f"teammates who killed, died or assisted within 15 seconds and a short distance of your death."
                      + (" Gold and time dead come from the game's live feed, read while you played." if with_live else ""))
    return p


def _place(w):
    """Group the map's places into a few: own/enemy jungle, each lane, river, base."""
    w = w or "unknown"
    if "jungle" in w:
        return "Your jungle" if w.startswith("your") else "Enemy jungle"
    if "river" in w or "pit" in w:
        return "River and pits"
    if "base" in w:
        return w[0].upper() + w[1:]
    return w[0].upper() + w[1:]


def _objectives(ms):
    p = {"title": "League objectives and vision", "tiles": [], "tables": [], "notes": [], "bars": []}
    n = len(ms)
    minutes = sum(m["length_sec"] for m in ms) / 60

    def share(kind):
        ours = sum(1 for m in ms for o in m.get("objectives") or [] if o["kind"] == kind and o["team"] == "ally")
        theirs = sum(1 for m in ms for o in m.get("objectives") or [] if o["kind"] == kind and o["team"] == "enemy")
        return ours, theirs

    for kind, label in (("dragon", "Dragons"), ("grubs", "Voidgrubs"), ("herald", "Rift Heralds"), ("baron", "Barons"), ("tower", "Towers")):
        ours, theirs = share(kind)
        if ours or theirs:
            p["tiles"].append({"label": f"{label} per game", "value": f"{ours / n:.1f} : {theirs / n:.1f}",
                               "sub": f"yours : theirs, {_pct(ours, ours + theirs)} of them", "tone": _tone(ours, ours + theirs)})
    team_epic = [o for m in ms for o in m.get("objectives") or [] if o["team"] == "ally" and o["kind"] in ("dragon", "baron", "herald", "grubs", "atakhan")]
    p["tiles"] += [
        {"label": "Epic monsters you helped take", "value": _pct(sum(1 for o in team_epic if o["you"]), len(team_epic)),
         "sub": "of the ones your team took"},
        {"label": "Vision score / min", "value": f"{sum(m.get('vision') or 0 for m in ms) / max(1, minutes):.2f}"},
        {"label": "Wards placed", "value": f"{sum(m.get('wards') or 0 for m in ms) / n:.1f}", "sub": "per game"},
        {"label": "Control wards bought", "value": f"{sum(m.get('control_wards') or 0 for m in ms) / n:.1f}", "sub": "per game"},
        {"label": "Wards cleared", "value": f"{sum(m.get('wards_killed') or 0 for m in ms) / n:.1f}", "sub": "per game"},
    ]
    after = [f for m in ms for f in m.get("fights") or [] if f["enemy_deaths"] > f["ally_deaths"]]
    if after:
        p["tiles"].append({"label": "Won fights turned into objectives", "value": _pct(sum(1 for f in after if (f.get("then") or {}).get("team") == "ally"), len(after)),
                           "sub": "your team took something within a minute"})
    items = Counter()
    icons = {}
    for m in ms:
        for b in m.get("build") or []:
            if b.get("kind") in ("completed", "boots"):
                items[b["name"]] += 1
                icons[b["name"]] = b.get("icon")
    p["bars"].append({"title": "Items you finish most", "items": [
        {"label": name, "icon": icons[name], "value": c, "display": f"{c} of {n} games"} for name, c in items.most_common(10)]})
    firsts = [m["first_item"] for m in ms if m.get("first_item")]
    if firsts:
        p["tiles"].append({"label": "First item finished", "value": mmss(statistics.median(firsts)), "sub": "median"})
    return p


# ---------------- champion pages ----------------

def champion_page(key):
    ms = [m for m in _real(_matches(limit=400)) if champ_key(m["champion"]) == key]
    if not ms:
        return None
    name, icon = ms[0]["champion"], ms[0].get("champion_icon")
    n, wins = len(ms), sum(1 for m in ms if m["won"])
    kda, ratio = _kda(ms)
    at = lambda m, k, f: ((m.get("at") or {}).get(k) or {}).get(f)
    facts = [{"v": str(n), "l": "Games"}, {"v": _pct(wins, n), "l": "Win rate", "tone": _tone(wins, n)},
             {"v": kda, "l": "K / D / A"}, {"v": f"{ratio:.2f}", "l": "KDA"},
             {"v": _avg([m.get("cs_min") for m in ms]), "l": "CS / min"},
             {"v": _avg([at(m, "15", "gd") for m in ms], "{:+,.0f}"), "l": "Gold lead at 15"}]
    mastery = db.latest_snapshot(GAME_ID, "lol_mastery")
    mrow = next((c for c in (mastery["data"].get("champions") if mastery else []) if champ_key(c["champion"]) == key), None)
    if mrow:
        facts.append({"v": f"{mrow['points']:,}", "l": f"Mastery, level {mrow.get('level')}"})
    panels = []
    p = {"title": f"{name}: how you play it", "tiles": [], "tables": [], "notes": [], "bars": []}
    roles = Counter(m.get("role_name") for m in ms if m.get("role_name"))
    if roles:
        p["tiles"].append({"label": "Role", "value": roles.most_common(1)[0][0], "sub": ", ".join(f"{r} {c}" for r, c in roles.most_common())})
    p["tiles"] += [
        {"label": "Damage / min", "value": f"{round(sum(m['damage'] for m in ms) / max(1, sum(m['length_sec'] for m in ms) / 60)):,}"},
        {"label": "Kill participation", "value": _avg([m.get("kp") for m in ms], "{:.0f}%")},
        {"label": "Deaths before 10 min", "value": f"{statistics.mean(sum(1 for d in m.get('deaths_at') or [] if d['t'] < 600) for m in ms):.1f}"},
        {"label": "First item finished", "value": mmss(statistics.median([m["first_item"] for m in ms if m.get("first_item")])) if any(m.get("first_item") for m in ms) else "–"},
    ]
    orders = Counter(skill_order(m) for m in ms)
    orders.pop(None, None)
    if orders:
        o, c = orders.most_common(1)[0]
        p["tiles"].append({"label": "Skill order", "value": o, "sub": f"{c} of {n} games"})
    keystones = defaultdict(list)
    for m in ms:
        if m.get("keystone"):
            keystones[(m["keystone"]["name"], (m.get("secondary") or {}).get("name"))].append(m)
    if keystones:
        p["tables"].append({"title": "Runes", "columns": ["Keystone", "Secondary", "Games", "Win %"], "rows": [
            [{"text": k, "icon": g[0]["keystone"].get("icon")}, {"text": s or "?", "icon": (g[0].get("secondary") or {}).get("icon")}, len(g),
             {"text": _pct(sum(x["won"] for x in g), len(g)), "tone": _tone(sum(x["won"] for x in g), len(g))}]
            for (k, s), g in sorted(keystones.items(), key=lambda t: -len(t[1]))]})
    builds = defaultdict(list)
    for m in ms:
        core = [b["name"] for b in m.get("build") or [] if b.get("kind") == "completed"][:3]
        if core:
            builds[tuple(core)].append(m)
    if builds:
        p["tables"].append({"title": "Core builds (first three finished items)", "columns": ["Items", "Games", "Win %"], "rows": [
            [" > ".join(b), len(g), {"text": _pct(sum(x["won"] for x in g), len(g)), "tone": _tone(sum(x["won"] for x in g), len(g))}]
            for b, g in sorted(builds.items(), key=lambda t: -len(t[1]))[:8]]})
    vs = defaultdict(list)
    for m in ms:
        if m.get("opponent"):
            vs[m["opponent"]["champion"]].append(m)
    if vs:
        p["tables"].append({"title": "Against", "columns": ["Lane opponent", "Games", "Win %", "Gold lead at 15", "CS lead at 10"], "rows": [
            [{"text": c, "icon": g[0]["opponent"].get("icon")}, len(g), {"text": _pct(sum(x["won"] for x in g), len(g)), "tone": _tone(sum(x["won"] for x in g), len(g))},
             _avg([at(x, "15", "gd") for x in g], "{:+,.0f}"), _avg([at(x, "10", "csd") for x in g], "{:+.1f}")]
            for c, g in sorted(vs.items(), key=lambda t: -len(t[1]))[:12]]})
    items = Counter(b["name"] for m in ms for b in m.get("build") or [] if b.get("kind") in ("completed", "boots"))
    icons = {b["name"]: b.get("icon") for m in ms for b in m.get("build") or []}
    p["bars"].append({"title": "Items you finish", "items": [{"label": i, "icon": icons.get(i), "value": c, "display": f"{c} of {n}"} for i, c in items.most_common(10)]})
    panels.append(p)
    try:
        advice = opgg.panel(name, ms)
    except Exception as e:  # OP.GG's side panel never keeps the page from showing
        print(f"[opgg] panel: {type(e).__name__}: {e}")
        advice = None
    if advice:
        panels.append(advice)
    panels.append({"title": "Matches", "tables": [_match_rows(ms[:30])]})
    return {"title": name, "icon": icon, "sub": "Champion", "facts": facts, "panels": panels}

