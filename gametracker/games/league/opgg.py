"""Advice from OP.GG (op.gg), the League stats site: its build for a champion in a role on the current patch (runes,
summoner spells, starting item, boots, first three items, skill order), how the champion does against its common
lane opponents, and OP.GG's tip for a matchup. Server side. The tips and the coach get it next to your own choices,
and champion pages show it.

It comes from OP.GG's public MCP server (https://mcp-api.op.gg/mcp, the interface OP.GG publishes for apps and AI
assistants), asked with plain JSON-RPC calls:
- `lol_get_champion_analysis`: the champion in a role over Emerald+ ranked games (the site's default), with OP.GG's
  pick for each part of the build. It answers in a compact form: `class Name: field,field` lines, then one
  expression of those classes (see `_decode`).
- `lol_get_lane_matchup_guide`: for a champion against one opponent, OP.GG's tip and who has the lane advantage, plus
  the champion's record against its 20 most common opponents (the same whichever opponent is asked about). Its item
  and rune lists change with the opponent asked about and their samples aren't stated, so they aren't used.
Only champion names and roles are sent, never your account. Answers are cached for half a day; when OP.GG can't be
reached, an older copy is used or the advice is left out.
"""
import ast
import json
import os
import re
import threading
import time
from collections import Counter

import requests

from ... import net
from ...config import CACHE_DIR
from .common import ROLE_NAMES, skill_order

URL = "https://mcp-api.op.gg/mcp"
SITE = "https://op.gg/lol/champions"
TIER, TIER_NAME = "emerald_plus", "Emerald+"
VERSION = 1         # of the cached champion records: bump when their shape changes
TTL = 12 * 3600     # an answer is used this long before OP.GG is asked again
RETRY = 900         # after a failed call, the same question waits this long; after OP.GG didn't answer, every one does
TIMEOUT = 12
MIN_GAMES = 100     # fewer games than this behind a build's win rate and it's noise
MATCHUP_GAMES = 30  # the same for one matchup (OP.GG lists a champion's 20 most common, at 30-150 games each)
POSITIONS = {"TOP": "top", "JUNGLE": "jungle", "MIDDLE": "mid", "BOTTOM": "adc", "UTILITY": "support"}
FIELDS = [
    "data.summary.average_stats.{ban_rate,pick_rate,play,win_rate,tier,rank}",
    "data.summary.positions[].name",
    "data.summary.positions[].stats.{ban_rate,pick_rate,play,role_rate,win_rate}",
    "data.summary.positions[].stats.tier_data.{rank,tier}",
    "data.summary.positions[].counters[].{champion_name,play,win}",
    "data.runes.{pick_rate,play,primary_page_name,primary_rune_names[],secondary_page_name,secondary_rune_names[],win}",
    "data.summoner_spells.{ids[],pick_rate,play,win}",
    "data.starter_items.{ids[],ids_names[],pick_rate,play,win}",
    "data.boots.{ids[],ids_names[],pick_rate,play,win}",
    "data.core_items.{ids[],ids_names[],pick_rate,play,win}",
    "data.last_items[].{ids[],ids_names[],pick_rate,play,win}",
    "data.skills.{order[],pick_rate,play,win}",
    "data.skill_masteries.{ids[],pick_rate,play,win}",
    "data.skill_masteries.builds[].{order[],pick_rate,play,win}",
    "data.trends.win.{version}",
]

_DIR = os.path.join(CACHE_DIR, "opgg")
_failed = {}       # what was asked -> when asking it last failed
_down_until = 0.0  # OP.GG didn't answer: nothing is asked until then, so a coach answer never waits on it twice


class OpggError(RuntimeError):
    pass


# ---------------- asking OP.GG ----------------

def _call(tool, args):
    """One MCP tool call; returns the answer's text parts."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    r = net.http.post(URL, json=body, timeout=TIMEOUT, headers={"Accept": "application/json, text/event-stream"})
    r.raise_for_status()
    text = r.text
    if "text/event-stream" in r.headers.get("content-type", ""):  # the server may send its one answer as an event
        text = next((ln[5:].strip() for ln in reversed(text.splitlines()) if ln.startswith("data:")), "{}")
    msg = json.loads(text)
    if msg.get("error"):
        raise OpggError(msg["error"].get("message") or "OP.GG returned an error")
    res = msg.get("result") or {}
    texts = [c.get("text") or "" for c in res.get("content") or [] if c.get("type") == "text"]
    if res.get("isError"):
        raise OpggError(" ".join(texts)[:200] or "OP.GG returned an error")
    return texts


def _decode(text):
    """OP.GG's compact answer -> plain dicts and lists. It looks like
        class Data: summary,runes
        class Runes: primary_page_name,play
        <blank line>
        LolGetChampionAnalysis(Data(Summary(...),Runes("Domination",266)))
    Calls take their class's fields in order. The expression is parsed, never run."""
    head, _, body = text.strip().partition("\n\n")
    fields = {}
    for ln in head.splitlines():
        m = re.match(r"\s*class (\w+):\s*(.*)", ln)
        if m:
            fields[m.group(1)] = [f.strip() for f in m.group(2).split(",")]
    consts = {"null": None, "None": None, "true": True, "True": True, "false": False, "False": False}

    def val(n):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, (ast.List, ast.Tuple)):
            return [val(x) for x in n.elts]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -val(n.operand)
        if isinstance(n, ast.Name) and n.id in consts:
            return consts[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            return dict(zip(fields.get(n.func.id, []), (val(a) for a in n.args)))
        raise ValueError(f"OP.GG's answer has an unexpected {type(n).__name__}")
    return val(ast.parse(body.strip(), mode="eval").body)


def _name(champion):
    """A champion as OP.GG's tools take it: "Kai'Sa" -> KAI_SA, "Nunu & Willump" -> NUNU_WILLUMP."""
    return re.sub(r"[^A-Z0-9]+", "_", (champion or "").upper()).strip("_")


def _static():
    try:
        from . import content
        return content.load()
    except Exception:
        return {}


def page(champion, position):
    """OP.GG's build page. Its addresses use Data Dragon's champion id in lower case (Wukong -> monkeyking)."""
    ids = {c["name"]: c["id"] for c in (_static().get("champions") or {}).values()}
    return f"{SITE}/{(ids.get(champion) or re.sub(r'[^A-Za-z0-9]', '', champion or '')).lower()}/build/{position}"


def _path(kind, *parts):
    return os.path.join(_DIR, f"{kind}_{'_'.join(_name(p) or 'X' for p in parts)}.json")


def _load(path):
    """(cached data, its age in seconds), or (None, None)."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), time.time() - os.path.getmtime(path)
    except (OSError, ValueError):
        return None, None


def _save(path, data):
    os.makedirs(_DIR, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"  # the tips thread and a page can write at once
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _ask(key, tool, args):
    """A tool call that's skipped for a while after it failed. Returns its text parts or None."""
    global _down_until
    now = time.time()
    if now < _down_until or now - _failed.get(key, 0) < RETRY:
        return None
    try:
        return _call(tool, args)
    except Exception as e:  # unreachable, an unknown champion (a brand-new one), or an answer in a new shape
        _failed[key] = now
        if isinstance(e, requests.RequestException):
            _down_until = now + RETRY
        print(f"[opgg] {' '.join(map(str, key))}: {type(e).__name__}: {e}")
        return None


def _rate(e):
    return e["win"] / e["play"] if (e or {}).get("play") else None


def _choice(e, names=None):
    if not (e or {}).get("play"):
        return None
    return {"ids": [str(i) for i in e.get("ids") or []], "names": names or [str(x) for x in e.get("ids_names") or []],
            "games": e["play"], "win": _rate(e), "pick": e.get("pick_rate")}


def _analysis(champion, position):
    """OP.GG's champion analysis, decoded into the shape the rest of this module reads; None when it has none."""
    key = ("analysis", champion, position)
    texts = _ask(key, "lol_get_champion_analysis", {
        "game_mode": "ranked", "champion": _name(champion), "position": position, "tier": TIER, "desired_output_fields": FIELDS})
    if not texts:
        return None
    try:
        d = (_decode(texts[0]) or {}).get("data") or {}
    except (SyntaxError, ValueError) as e:
        _failed[key] = time.time()
        print(f"[opgg] {champion} {position}: couldn't read the answer: {e}")
        return None
    if not (d.get("core_items") or d.get("runes")):
        return None
    summary = d.get("summary") or {}
    pos = next((p for p in summary.get("positions") or [] if (p.get("name") or "").lower() == position), None)
    stats = dict(summary.get("average_stats") or {}, **{k: v for k, v in ((pos or {}).get("stats") or {}).items() if v is not None})
    tier = stats.get("tier_data") or {}
    spells = _static().get("spells") or {}
    sp = d.get("summoner_spells") or {}
    r = d.get("runes") or {}
    sm = d.get("skill_masteries") or {}
    return {
        "v": VERSION, "champion": champion, "position": position,
        "patch": ((d.get("trends") or {}).get("win") or {}).get("version"),
        "url": page(champion, position), "fetched": time.time(), "tier_name": TIER_NAME,
        "games": stats.get("play"), "win": stats.get("win_rate"), "pick": stats.get("pick_rate"), "ban": stats.get("ban_rate"),
        "tier": tier.get("tier", stats.get("tier")), "rank": tier.get("rank", stats.get("rank")),
        "runes": {"keystone": (r.get("primary_rune_names") or ["?"])[0], "tree": r.get("primary_page_name"),
                  "primary": r.get("primary_rune_names") or [], "secondary_tree": r.get("secondary_page_name"),
                  "secondary": r.get("secondary_rune_names") or [], "games": r.get("play"), "win": _rate(r),
                  "pick": r.get("pick_rate")} if r.get("play") else None,
        "spells": _choice(sp, [(spells.get(str(i)) or {}).get("name") or f"Spell {i}" for i in sp.get("ids") or []]),
        "starter": _choice(d.get("starter_items")), "boots": _choice(d.get("boots")), "core": _choice(d.get("core_items")),
        "items": [x for x in (_choice(e) for e in d.get("last_items") or []) if x],
        "max": {"order": " > ".join(sm.get("ids") or []), "games": sm["play"], "win": _rate(sm), "pick": sm.get("pick_rate")}
        if sm.get("play") else None,
        "levels": [{"order": " ".join(e.get("order") or []), "games": e["play"], "win": _rate(e), "pick": e.get("pick_rate")}
                   for e in sm.get("builds") or [] if e.get("play")][:3],
        "worst": [{"champion": c["champion_name"], "games": c["play"], "win": _rate(c)}
                  for c in (pos or {}).get("counters") or [] if c.get("play")],
    }


def _guide(champion, position, opponent):
    """OP.GG's lane matchup guide: caches what it says about the matchup and the champion's matchup list."""
    texts = _ask(("guide", champion, position, opponent), "lol_get_lane_matchup_guide", {
        "position": position, "my_champion": _name(champion), "opponent_champion": _name(opponent)})
    if not texts:
        return None
    try:
        d = (json.loads(texts[0]) or {}).get("data") or {}
    except ValueError:
        return None
    vs = {c["champion_name"]: {"games": c["play"], "win": _rate(c)} for c in d.get("counters") or []
          if c.get("champion_name") and c.get("play")}
    if vs:
        _save(_path("vs", champion, position), vs)
    mu = {"opponent": opponent, "tip": d.get("opponent_champion_tip"), "lane_advantage": d.get("lane_advantage_champion"),
          "solo_kill_advantage": d.get("lane_solo_kill_advantage_champion"), "play_style": d.get("recommended_play_style")}
    _save(_path("mu", champion, position, opponent), mu)
    return mu


def champion(name, role, opponents=()):
    """OP.GG's numbers for a champion in a role (Riot's TOP/JUNGLE/MIDDLE/BOTTOM/UTILITY), or None when it has none
    or can't be reached. `vs` (its record against its common opponents) comes from a matchup guide: when none is
    cached, one is asked for against the first of `opponents` (the champions you faced on it)."""
    pos = POSITIONS.get(role)
    if not pos or not name:
        return None
    c, age = _load(_path("champ", name, pos))
    if c and c.get("v") != VERSION:
        c = None
    if not c or age >= TTL:
        fresh = _analysis(name, pos)
        if fresh:
            _save(_path("champ", name, pos), fresh)
        c = fresh or c  # an older copy beats nothing
    if not c:
        return None
    vs, age = _load(_path("vs", name, pos))
    first = next((o for o in opponents if o and o != name), None)
    if (not vs or age >= TTL) and first:
        _guide(name, pos, first)
        vs, _ = _load(_path("vs", name, pos))
    return dict(c, vs=vs or {})


def matchup(name, role, opponent):
    """(OP.GG's numbers for your champion, what it says about the matchup: opponent, tip, lane_advantage,
    solo_kill_advantage, play_style). Either can be None."""
    pos = POSITIONS.get(role)
    if not pos or not name or not opponent or opponent == name:
        return champion(name, role), None
    mu, age = _load(_path("mu", name, pos, opponent))
    if not mu or age >= TTL:
        mu = _guide(name, pos, opponent) or mu
    return champion(name, role, [opponent]), mu


def cached_links():
    """OP.GG pages for every champion the cache has, without asking OP.GG (for the tips' allowed links)."""
    out = []
    try:
        for f in os.listdir(_DIR):
            if f.startswith("champ_"):
                d, _ = _load(os.path.join(_DIR, f))
                if d and d.get("url"):
                    out.append(d["url"])
    except OSError:
        pass
    return out


# ---------------- your choices next to OP.GG's ----------------

def mine(m):
    """What you picked in one match, in the terms OP.GG counts."""
    build = m.get("build") or []
    first = lambda kind: next((b for b in build if b.get("kind") == kind), None)
    levels = [s["key"] for s in m.get("skills") or []][:3]
    return {"keystone": (m.get("keystone") or {}).get("name"), "secondary_tree": (m.get("secondary") or {}).get("name"),
            "runes": m.get("runes") or [], "spells": [s["name"] for s in m.get("spells") or []],
            "starter": first("starter"), "boots": first("boots"),
            "core": [b for b in build if b.get("kind") == "completed"][:3], "max": skill_order(m),
            "levels": " ".join(levels) if len(levels) == 3 else None}


def _starter_name(c):
    """OP.GG's starting item without the potions that come with it."""
    names = (c.get("starter") or {}).get("names") or ["?"]
    return next((n for n in names if "Potion" not in n), names[0])


# Each part of a build: its label, where its numbers are, OP.GG's pick as text and yours in one match as text (None
# when unknown). Yours is OP.GG's when the two texts are equal.
PARTS = (
    ("Runes", "runes", lambda c: c["runes"] and f"{c['runes']['keystone']} + {c['runes']['secondary_tree']}",
     lambda x: x["keystone"] and f"{x['keystone']} + {x['secondary_tree']}"),
    ("Summoner spells", "spells", lambda c: c["spells"] and " + ".join(sorted(c["spells"]["names"])),
     lambda x: x["spells"] and " + ".join(sorted(x["spells"]))),
    ("Starting item", "starter", lambda c: c["starter"] and _starter_name(c), lambda x: x["starter"] and x["starter"]["name"]),
    ("Boots", "boots", lambda c: c["boots"] and c["boots"]["names"][0], lambda x: x["boots"] and x["boots"]["name"]),
    ("First three items", "core", lambda c: c["core"] and " > ".join(c["core"]["names"]),
     lambda x: " > ".join(b["name"] for b in x["core"]) if len(x["core"]) == 3 else None),
    ("Skill max order", "max", lambda c: c["max"] and c["max"]["order"], lambda x: x["max"]),
    ("First three levels", "levels", lambda c: c["levels"] and " ".join(c["levels"][0]["order"].split()[:3]),
     lambda x: x["levels"]),
)


def _part_stats(c, key):
    v = c.get(key)
    return (v[0] if v else None) if key == "levels" else v


def _pct(x):
    return f"{round(100 * x)}%" if isinstance(x, (int, float)) else "?"


def _stats(r):
    """'picked in 32% of games, 52% won (215 games)'."""
    return f"picked in {_pct(r['pick'])} of games, {_pct(r['win'])} won ({r['games']:,} games)" if r else ""


def _source(c):
    return (f"OP.GG (op.gg, the League stats site), {c.get('tier_name') or TIER_NAME} ranked games on "
            + (f"patch {c['patch']}" if c.get("patch") else "the current patch"))


def _role(position):
    return next((r for r, p in POSITIONS.items() if p == position), None)


def _overall(c):
    name = f"{c['champion']} {ROLE_NAMES.get(_role(c['position']), c['position'])}"
    bits = [f"tier {c['tier']}" + (f" (#{c['rank']} in the role)" if c.get("rank") else "")] if c.get("tier") else []
    if c.get("win") is not None:
        bits.append(f"{_pct(c['win'])} won over {c['games']:,} games" if c.get("games") else f"{_pct(c['win'])} won")
    if c.get("pick") is not None:
        bits.append(f"picked in {_pct(c['pick'])} of games, banned in {_pct(c.get('ban'))}")
    return f"{name} on OP.GG: " + ", ".join(bits) + f". Page: {c['url']}"


def _build_lines(c):
    """OP.GG's build, one part a line, with how often it's played and won."""
    out = []
    for label, key, theirs, _ in PARTS:
        v = theirs(c)
        if not v:
            continue
        if key == "levels":
            out.append("Skill order, level by level: " + "; ".join(f"{lv['order']} {_stats(lv)}" for lv in c["levels"][:2]))
            continue
        extra = ""
        if key == "runes":
            r = c["runes"]
            extra = f" (full page: {', '.join(r['primary'])}; {', '.join(r['secondary'])})"
        elif key == "starter" and len(c["starter"]["names"]) > 1:
            extra = f" ({' + '.join(c['starter']['names'])})"
        out.append(f"{label}: {v}{extra} {_stats(c.get(key))}".rstrip())
    if c.get("items"):
        out.append("Most finished items: " + ", ".join(f"{i['names'][0]} in {_pct(i['pick'])} of games ({_pct(i['win'])} won)"
                                                       for i in c["items"]))
    return out


def _hardest(c, n=3):
    """(win rate, opponent, games) for the champion's hardest common matchups."""
    hard = sorted((v["win"], k, v["games"]) for k, v in (c.get("vs") or {}).items()
                  if v["games"] >= MATCHUP_GAMES and v["win"] < 0.48)
    if not hard:
        hard = sorted((w["win"], w["champion"], w["games"]) for w in c.get("worst") or [] if w["win"] is not None)
    return hard[:n]


def _same_page(r, me):
    return r["primary"] == me["runes"][:4] and sorted(r["secondary"]) == sorted(me["runes"][4:6])


def _same_tree(r, me):
    return r["keystone"] == me["keystone"] and r["secondary_tree"] == me["secondary_tree"]


def match_lines(m):
    """For the coach's match focus: OP.GG's build for your champion and what it says about this matchup, next to what
    you did."""
    if m.get("map_id") != 11 or m.get("remake") or not POSITIONS.get(m.get("role")):
        return []
    opp = (m.get("opponent") or {}).get("champion")
    c, mu = matchup(m["champion"], m["role"], opp)
    if not c:
        return []
    out = [f"{_source(c)} (all players' numbers, not yours), against what you did this match:", "- " + _overall(c)]
    if opp:
        vs = c["vs"].get(opp)
        line = (f"- Against {opp}: {c['champion']} won {_pct(vs['win'])} of {vs['games']:,} games on OP.GG" if vs
                else f"- Against {opp}: OP.GG gives no win rate for it (it lists {c['champion']}'s 20 most common matchups)")
        if mu:
            side = lambda v: "neither side" if (v or "").upper() == "EVEN" else v
            if mu.get("lane_advantage"):
                line += f"; it gives the lane advantage to {side(mu['lane_advantage'])}"
            if mu.get("solo_kill_advantage"):
                line += f" and the solo-kill advantage to {side(mu['solo_kill_advantage'])}"
            if mu.get("play_style"):
                line += f"; suggested play style: {mu['play_style']}"
            if mu.get("tip"):
                line += f'. OP.GG\'s tip for it: "{mu["tip"]}"'
        out.append(line)
    me = mine(m)
    out.append("- OP.GG's build next to yours this match:")
    for label, key, theirs, yours in PARTS:
        t, y = theirs(c), yours(me)
        if not t or not y:
            continue
        st = _part_stats(c, key)
        out.append(f"  {label}: yours {y}; " + ("the same as OP.GG's" if y == t else f"OP.GG's {t}")
                   + (f", {_stats(st)}" if st else ""))
    if me["runes"] and c["runes"] and _same_tree(c["runes"], me) and not _same_page(c["runes"], me):
        out.append(f"  Your full rune page: {', '.join(me['runes'])}; OP.GG's: {', '.join(c['runes']['primary'] + c['runes']['secondary'])}")
    if c.get("items"):
        out.append("  OP.GG's most finished items: " + ", ".join(f"{i['names'][0]} in {_pct(i['pick'])} of games" for i in c["items"]))
    return out


def history_lines(rows):
    """For the coach's summary of you: OP.GG's build for the champions you play most on Summoner's Rift, next to what
    you pick on them, and their matchups."""
    rift = [m for m in rows if m.get("map_id") == 11 and not m.get("remake") and POSITIONS.get(m.get("role"))]
    out = []
    for i, ((name, role), n) in enumerate(Counter((m["champion"], m["role"]) for m in rift).most_common(3)):
        if i and n < 2:
            break  # past your main, one game on a champion isn't a pool worth comparing
        ms = [m for m in rift if (m["champion"], m["role"]) == (name, role)]
        faced = Counter((m.get("opponent") or {}).get("champion") for m in ms)
        faced.pop(None, None)
        c = champion(name, role, [o for o, _ in faced.most_common(1)])
        if not c:
            continue
        if not out:
            out.append(f"{_source(c)} for the champions you play most (all players' numbers, to compare your picks with):")
        wins = sum(1 for m in ms if m["won"])
        out.append(f"- {name} {ROLE_NAMES[role]}, {n} of your last {len(rows)} games ({wins} won). " + _overall(c))
        out.append("  OP.GG's build (its pick for each part):")
        out += ["    " + ln for ln in _build_lines(c)]
        me = [mine(m) for m in ms]
        yours = []
        for label, _, theirs, pick in PARTS:
            got = Counter(v for v in (pick(x) for x in me) if v)
            if got:
                t = theirs(c)
                yours.append(f"{label.lower()} " + ", ".join(f"{v} {k}" + (" (OP.GG's)" if v == t else "") for v, k in got.most_common(3)))
        if yours:
            out.append(f"  Yours on {name} (games each): " + "; ".join(yours))
        if faced:
            out.append(f"  {name}'s OP.GG win rate against the opponents you faced on it (OP.GG lists its 20 most common "
                       f"matchups): " + ", ".join(
                f"{o} {_pct(c['vs'][o]['win'])} ({c['vs'][o]['games']} games)" if o in c["vs"] else f"{o} (not listed)"
                for o, _ in faced.most_common(8)))
        hard = _hardest(c)
        if hard:
            out.append(f"  {name}'s hardest common matchups on OP.GG: " + ", ".join(f"{k} {_pct(w)} ({g} games)" for w, k, g in hard))
    return out


# ---------------- the champion page's panel ----------------

def panel(name, ms):
    """'OP.GG on <champion>': its build next to yours, for the champion page. None when there's nothing to show."""
    rift = [m for m in ms if m.get("map_id") == 11 and not m.get("remake") and POSITIONS.get(m.get("role"))]
    if not rift:
        return None
    role = Counter(m["role"] for m in rift).most_common(1)[0][0]
    ms = [m for m in rift if m["role"] == role]
    title = f"OP.GG on {name} {ROLE_NAMES[role]}"
    faced = Counter((m.get("opponent") or {}).get("champion") for m in ms)
    faced.pop(None, None)
    c = champion(name, role, [o for o, _ in faced.most_common(1)])
    if not c:
        return {"title": title, "notes": ["OP.GG couldn't be reached just now. Its numbers show up here once it can."]}
    me = [mine(m) for m in ms]
    n = len(ms)
    p = {"title": title, "link": {"text": "Open on OP.GG", "url": c["url"]}, "tiles": [], "tables": [], "notes": []}
    if c.get("tier"):
        p["tiles"].append({"label": "OP.GG tier", "value": f"Tier {c['tier']}", "sub": f"#{c['rank']} in the role" if c.get("rank") else None})
    if c.get("win") is not None:
        p["tiles"].append({"label": "Win rate", "value": _pct(c["win"]), "sub": f"{c['games']:,} games" if c.get("games") else None})
    if c.get("pick") is not None:
        p["tiles"].append({"label": "Pick / ban", "value": f"{_pct(c['pick'])} / {_pct(c.get('ban'))}"})
    rows = []
    for label, key, theirs, pick in PARTS:
        t = theirs(c)
        if not t:
            continue
        st = _part_stats(c, key)
        got = Counter(v for v in (pick(x) for x in me) if v)
        fav, k = got.most_common(1)[0] if got else (None, 0)
        rows.append([label, t, {"text": f"{_pct(st['pick'])} / {_pct(st['win'])}", "tone": _tone(st, MIN_GAMES)} if st else "",
                     "–" if not fav else f"Same, {k} of {n}" if fav == t else f"{fav}, {k} of {n}"])
    if rows:
        p["tables"].append({"title": "OP.GG's build next to yours",
                            "columns": ["", "OP.GG's pick", "Picked / won on OP.GG", "Yours most often"], "rows": rows})
    if faced:
        rows = []
        for o, k in faced.most_common(12):
            vs = c["vs"].get(o)
            won = sum(1 for m in ms if (m.get("opponent") or {}).get("champion") == o and m["won"])
            rows.append([o, {"text": _pct(vs["win"]), "tone": _tone(vs, MATCHUP_GAMES)} if vs else "–",
                         f"{vs['games']:,}" if vs else "not listed", f"{won} of {k}"])
        p["tables"].append({"title": "Against your lane opponents",
                            "columns": ["Opponent", f"{name}'s OP.GG win %", "OP.GG games", "You won"], "rows": rows})
    hard = _hardest(c, 5)
    if hard:
        p["tables"].append({"title": f"{name}'s hardest common matchups on OP.GG", "columns": ["Opponent", "Win %", "OP.GG games"],
                            "rows": [[k, {"text": _pct(w), "tone": "bad" if g >= MATCHUP_GAMES else None}, g] for w, k, g in hard]})
    p["notes"].append(f"OP.GG's numbers are {c.get('tier_name') or TIER_NAME} ranked games on "
                      + (f"patch {c['patch']}" if c.get("patch") else "the current patch")
                      + f", as of {time.strftime('%b %d %H:%M', time.localtime(c['fetched']))}. Its matchup list covers "
                        f"{name}'s 20 most common opponents. Yours: your {n} {name} {ROLE_NAMES[role]} games here.")
    return p


def _tone(r, floor):
    """good / bad for a win rate clearly above or below even, when enough games stand behind it."""
    w = (r or {}).get("win")
    if w is None or (r.get("games") or 0) < floor:
        return None
    return "good" if w > 0.52 else "bad" if w < 0.48 else None
