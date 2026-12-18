"""Tools for the coach agent, copied into its workspace as tracker_tools.py (see AGENTS.md there).

The database the agent sees is a read-only snapshot, so knowledge-base changes are queued in outbox/ and the tracker
applies them when the answer is sent. Web search goes through the Claude API key the agent runs with.
"""
import html
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox")
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")  # name lists, kept for a week


def _queue(op):
    os.makedirs(OUTBOX, exist_ok=True)
    with open(os.path.join(OUTBOX, f"{os.getpid()}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({**op, "ts": time.time()}) + "\n")


def save_note(game_id, topic, title, points, source_url=None, replaces=None):
    """Add a note to the player's guides knowledge base, or replace note id `replaces` with it.

    topic: what it's about (a hero, agent, map, mechanic, boss...). title: a short imperative.
    points: 2-4 short strings in your own words. source_url: the page or video it came from, if any."""
    if isinstance(points, str):
        points = [points]
    points = [" ".join(str(p).split()) for p in points or [] if str(p).strip()]
    if not (str(game_id).strip() and str(topic).strip() and str(title).strip() and points):
        raise ValueError("save_note needs game_id, topic, title and at least one point")
    if source_url and not str(source_url).startswith(("http://", "https://")):
        raise ValueError("source_url must be a web link")
    _queue({"op": "add", "game_id": str(game_id), "topic": str(topic), "title": str(title), "points": points[:6],
            "source": source_url or "", "replaces": int(replaces) if replaces else None})
    return "Queued: the note is saved when your answer is sent."


def delete_note(game_id, note_id):
    """Remove a note (wrong, outdated after a patch, or a duplicate)."""
    _queue({"op": "delete", "game_id": str(game_id), "note_id": int(note_id)})
    return "Queued: the note is removed when your answer is sent."


def read_video(game_id, url):
    """Have the tracker read a YouTube guide into the knowledge base. It runs after your answer and takes a minute."""
    if not re.search(r"(youtube\.com|youtu\.be)/", str(url)) and not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(url)):
        raise ValueError("read_video takes a YouTube link")
    _queue({"op": "read_video", "game_id": str(game_id), "url": str(url)})
    return "Queued: the tracker reads it after your answer."


def web_search(query, max_searches=3):
    """Search the web. Returns the findings as short bullets with the source link after each one."""
    if os.environ.get("GAMETRACKER_WEB_SEARCH") != "1":
        return "Web search is turned off in the tracker's Settings."
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return "Web search isn't available here: there's no API key in this environment."
    messages = [{"role": "user", "content": "Search the web for this and report what you find as short bullet points, "
                 "each followed by its source URL. Say plainly if the results don't answer it.\n\n" + str(query)}]
    body = {"model": os.environ.get("GAMETRACKER_SEARCH_MODEL") or "claude-haiku-5-5", "max_tokens": 4000,
            "tools": [{"type": "web_search_20260209", "name": "web_search", "max_uses": int(max_searches)}],
            "messages": messages}
    resp = {}
    for _ in range(4):  # the server-side search loop can pause; resume it where it stopped
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.load(r)
        except urllib.error.HTTPError as e:
            return f"Web search failed: HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"
        if resp.get("stop_reason") != "pause_turn":
            break
        body["messages"] = messages + [{"role": "assistant", "content": resp["content"]}]
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()
    urls = []
    for b in resp.get("content", []):
        for c in b.get("citations") or []:
            if c.get("url") and c["url"] not in urls:
                urls.append(c["url"])
    return (text or "No results.") + ("\n\nSources:\n" + "\n".join(urls[:10]) if urls else "")


OPGG = "https://mcp-api.op.gg/mcp"  # OP.GG's public MCP server
_OPGG_POSITIONS = {"top": "top", "jungle": "jungle", "jungler": "jungle", "mid": "mid", "middle": "mid", "adc": "adc",
                   "bot": "adc", "bottom": "adc", "support": "support", "utility": "support"}
_OPGG_STAND_IN = {"top": "DARIUS", "jungle": "LEE_SIN", "mid": "AHRI", "adc": "JINX", "support": "THRESH"}
_OPGG_FIELDS = [
    "data.summary.positions[].name", "data.summary.positions[].stats.{ban_rate,pick_rate,play,role_rate,win_rate}",
    "data.summary.positions[].stats.tier_data.{rank,tier}",
    "data.runes.{pick_rate,play,primary_page_name,primary_rune_names[],secondary_page_name,secondary_rune_names[],win}",
    "data.summoner_spells.{ids[],pick_rate,play,win}", "data.starter_items.{ids_names[],pick_rate,play,win}",
    "data.boots.{ids_names[],pick_rate,play,win}", "data.core_items.{ids_names[],pick_rate,play,win}",
    "data.last_items[].{ids_names[],pick_rate,play,win}", "data.skills.{order[],pick_rate,play,win}",
    "data.skill_masteries.{ids[],pick_rate,play,win}", "data.trends.win.{version}",
]


def _opgg_call(tool, args):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    req = urllib.request.Request(OPGG, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=40) as r:
        text = r.read().decode("utf-8", errors="replace")
    if text.lstrip().startswith(("event:", "data:")):
        text = next((ln[5:].strip() for ln in reversed(text.splitlines()) if ln.startswith("data:")), "{}")
    msg = json.loads(text)
    if msg.get("error"):
        raise ValueError(msg["error"].get("message") or "OP.GG returned an error")
    return [c.get("text") or "" for c in (msg.get("result") or {}).get("content") or [] if c.get("type") == "text"]


def opgg(champion, position, opponent=None):
    """League only: OP.GG's current numbers for a champion in a position (top, jungle, mid, adc, support), over
    Emerald+ ranked games: pick, win and ban rates, tier, and OP.GG's build (rune page, summoner spells as ids:
    4 Flash, 11 Smite, 14 Ignite, 12 Teleport, 6 Ghost, 3 Exhaust, 7 Heal, 21 Barrier, 1 Cleanse; starting items,
    boots, first three items, most finished items, skill order), each with its play and win counts. Also the
    champion's wins out of games against its 20 most common opponents. With `opponent`, also OP.GG's tip for that
    matchup, who has the lane and solo-kill advantage, and a play style. All players' numbers, not the player's own."""
    pos = _OPGG_POSITIONS.get(str(position).strip().lower())
    if not pos:
        raise ValueError("position is one of top, jungle, mid, adc, support")
    name = lambda c: re.sub(r"[^A-Z0-9]+", "_", str(c).upper()).strip("_")
    me = name(champion)
    vs = name(opponent) if opponent else _OPGG_STAND_IN[pos] if _OPGG_STAND_IN[pos] != me else "GRAVES"
    try:
        build = _opgg_call("lol_get_champion_analysis", {"game_mode": "ranked", "champion": me, "position": pos,
                                                          "tier": "emerald_plus", "desired_output_fields": _OPGG_FIELDS})
        guide = json.loads((_opgg_call("lol_get_lane_matchup_guide", {
            "position": pos, "my_champion": me, "opponent_champion": vs}) or ["{}"])[0])
    except urllib.error.URLError as e:
        return f"OP.GG couldn't be reached: {e}"
    except ValueError as e:
        return f"OP.GG: {e}"
    d = guide.get("data") or {}
    out = ["OP.GG's champion analysis (compact form: `class Name: fields` lines, then values in that field order):",
           build[0] if build else "(none)"]
    out += [t.split("?")[0] for t in build[1:]]  # its page, without tracking parameters
    out.append("Wins of games against its 20 most common opponents: " + json.dumps(
        [{"champion": c.get("champion_name"), "games": c.get("play"), "wins": c.get("win")} for c in d.get("counters") or []],
        ensure_ascii=False))
    if opponent:
        out.append("Matchup: " + json.dumps({
            "opponent": guide.get("opponent_champion"), "tip": d.get("opponent_champion_tip"),
            "lane_advantage": d.get("lane_advantage_champion"), "solo_kill_advantage": d.get("lane_solo_kill_advantage_champion"),
            "play_style": d.get("recommended_play_style")}, ensure_ascii=False))
    return "\n".join(out)


def _get(url, timeout=40, **params):
    """JSON from a GET request; parameters that are None are left out."""
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url + ("?" + q if q else ""), headers={
        "Accept": "application/json", "User-Agent": "game-tracker-coach"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _kept(name, fetch, force=False):
    """fetch()'s answer, kept in the workspace for a week; an older copy if fetching fails."""
    path = os.path.join(CACHE, name + ".json")
    old = None
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if not force and time.time() - os.path.getmtime(path) < 7 * 86400:
            return old
    except (OSError, ValueError):
        pass
    try:
        new = fetch()
    except Exception:
        if old is not None:
            return old
        raise
    os.makedirs(CACHE, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(new, f)
    os.replace(tmp, path)
    return new


def _key(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def _pct(a, b, digits=1):
    if not b:
        return None
    return round(100 * a / b, digits) if digits else round(100 * a / b)


def _failed(site, e):
    if isinstance(e, urllib.error.HTTPError):
        return f"{site}: HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"
    if isinstance(e, (urllib.error.URLError, TimeoutError, OSError)):
        return f"{site} couldn't be reached: {e}"
    return f"{site}: {e}"


def valorant_meta(map_name=None):
    """VALORANT only: OP.GG's agent statistics over all players' competitive games on the current patch (all ranks
    together: OP.GG doesn't split them by rank). For each agent: the share of teams that played it, its win rate,
    K/D, ACS, first kills and first deaths per 100 rounds, and headshot share. With map_name (a map in the current
    competitive rotation), the same on that map plus its 20 most played team compositions and their win rates."""
    args = {"map_id": _key(map_name)} if map_name else {}
    try:
        stats = json.loads((_opgg_call("valorant_list_agent_statistics", args) or ["{}"])[0])
        comps = json.loads((_opgg_call("valorant_list_agent_compositions_for_map", args) or ["{}"])[0]) if map_name else {}
        fetch = lambda: {a["agent_id"].upper(): a["name"]
                         for a in json.loads((_opgg_call("valorant_list_agents", {}) or ["[]"])[0])}
        names = _kept("valorant_agents", fetch)
        if any(a.get("characterId", "").upper() not in names for a in stats.get("data") or []):
            names = _kept("valorant_agents", fetch, force=True)  # a new agent
    except Exception as e:
        return _failed("OP.GG", e)
    meta, rows = stats.get("meta") or {}, stats.get("data") or []
    if not rows:
        return (f"OP.GG has no games on {map_name} this patch: it's outside the competitive rotation, or that isn't a "
                "map name. valorant_meta() without a map covers every map." if map_name else "OP.GG returned no agent statistics.")
    total = meta.get("totalGameCount") or sum(a.get("gameCount") or 0 for a in rows)  # agent picks: 5 per team
    out = [f"OP.GG, VALORANT competitive, all ranks, patch {meta.get('gameVersion')}"
           + (f", on {map_name}" if map_name else ", all maps")
           + f", {total:,} agent picks, updated {meta.get('lastUpdatedAt')}. https://op.gg/valorant/agents",
           "agent: share of teams playing it | won (games) | K/D | ACS | first kills / first deaths per 100 rounds | headshots"]
    for a in sorted(rows, key=lambda a: -(a.get("gameCount") or 0)):
        g, r = a.get("gameCount") or 0, a.get("rounds") or 0
        shots = (a.get("headShots") or 0) + (a.get("bodyShots") or 0) + (a.get("legShots") or 0)
        kd = round(a["kills"] / a["deaths"], 2) if a.get("deaths") else None
        out.append(f"{names.get(a.get('characterId', '').upper(), a.get('characterId'))}: {_pct(5 * g, total, 0)}% | "
                   f"{_pct(a.get('wins') or 0, g)}% ({g:,}) | {kd} | {round(a.get('acs') or 0)} | "
                   f"{_pct(a.get('firstKills') or 0, r)} / {_pct(a.get('firstDeaths') or 0, r)} | "
                   f"{_pct(a.get('headShots') or 0, shots, 0)}%")
    cm = comps.get("meta") or {}
    if comps.get("data"):
        out.append(f"Most played compositions on {map_name} (of {cm.get('totalPickCount') or 0:,} teams): "
                   "agents | share of teams | won")
        out += [f"{c.get('characterNames', '').replace('|', ', ')} | {_pct(c.get('pickCount') or 0, cm.get('totalPickCount'))}% | "
                f"{_pct(c.get('wins') or 0, c.get('pickCount'))}%" for c in comps["data"]]
    return "\n".join(out)


OVERFAST = "https://overfast-api.tekrop.fr"


def overwatch_meta(role=None, map_name=None, division=None, gamemode="competitive", region="americas", platform="pc"):
    """Overwatch only: Blizzard's own hero statistics (its Hero Stats page, read through OverFast API) over all
    players: each hero's pick rate, win rate and, in competitive, ban rate. role: tank, damage or support.
    map_name: e.g. "King's Row". division: bronze, silver, gold, platinum, emerald, diamond, master or grandmaster
    (competitive only). gamemode: competitive or quickplay. region: americas, europe or asia. platform: pc or console.
    The defaults are Blizzard's own (PC, Americas): pass the player's platform and region when you know them."""
    m = unicodedata.normalize("NFKD", str(map_name or "")).encode("ascii", "ignore").decode().lower().replace("'", "")
    params = {"platform": platform, "gamemode": gamemode, "region": region, "role": role and str(role).lower(),
              "map": re.sub(r"[^a-z0-9]+", "-", m).strip("-") or None,
              "competitive_division": division and str(division).lower()}
    try:
        rows = _get(f"{OVERFAST}/heroes/stats", **params)
        heroes = _kept("overwatch_heroes", lambda: {h["key"]: [h.get("name"), h.get("role")] for h in _get(f"{OVERFAST}/heroes")})
        if any(h.get("hero") not in heroes for h in rows or []):
            heroes = _kept("overwatch_heroes", lambda: {h["key"]: [h.get("name"), h.get("role")]
                                                        for h in _get(f"{OVERFAST}/heroes")}, force=True)
    except Exception as e:
        return _failed("OverFast", e)
    if not rows:
        return "Blizzard has no hero statistics for those filters."
    where = ", ".join(f"{k.replace('competitive_', '')} {v}" for k, v in params.items() if v)
    out = [f"Blizzard's hero statistics ({where}). https://overwatch.blizzard.com/en-us/rates/",
           "hero (role): picked | won" + (" | banned" if any(h.get("banrate") is not None for h in rows) else "")]
    for h in sorted(rows, key=lambda h: -(h.get("pickrate") or 0)):
        name, hrole = heroes.get(h.get("hero"), [h.get("hero"), None])
        out.append(f"{name} ({hrole}): {h.get('pickrate')}% | {h.get('winrate')}%"
                   + (f" | {h['banrate']}%" if h.get("banrate") is not None else ""))
    return "\n".join(out)


DEADLOCK = "https://api.deadlock-api.com/v1"


def _deadlock_names():
    def fetch():
        heroes = {str(h["id"]): h.get("name") for h in _get(f"{DEADLOCK}/assets/heroes", 60) if h.get("player_selectable")}
        items, abilities = {}, {}
        for i in _get(f"{DEADLOCK}/assets/items", 120):
            if i.get("type") == "upgrade":
                items[str(i["id"])] = [i.get("name"), i.get("item_tier"), i.get("item_slot_type"), i.get("cost")]
            elif i.get("type") == "ability":
                abilities[str(i["id"])] = i.get("name")
        ranks = {r.get("name"): r.get("tier") for r in _get(f"{DEADLOCK}/assets/ranks", 60)}
        return {"heroes": heroes, "items": items, "abilities": abilities, "ranks": ranks}
    return _kept("deadlock_names", fetch)


def _badge(rank, names, low):
    """A rank name ("Ritualist") or badge number (tier * 10 + subrank: 63 is Ritualist 3) -> badge number."""
    if rank is None or rank == "":
        return None
    if str(rank).strip().isdigit():
        return int(str(rank).strip())
    word = re.match(r"\s*([A-Za-z]+)\s*(\d)?", str(rank))
    tier = next((t for n, t in names["ranks"].items() if word and _key(n) == _key(word.group(1))), None)
    if tier is None:
        raise ValueError(f"unknown rank {rank!r}; ranks are " + ", ".join(names["ranks"]))
    return tier * 10 + int(word.group(2) or (1 if low else 6))


def deadlock_meta(hero=None, enemy=None, min_rank=None, max_rank=None, days=30):
    """Deadlock only: deadlock-api.com's statistics over all players' normal matches of the last `days` days.
    Without hero: every hero's pick, win and ban rates. With hero: that hero's line, the items its players buy (how
    often, at what minute on average, and how often they won when they bought it), which ability they max first, and
    its win rate laning against each enemy hero. With enemy as well: that lane matchup in detail. min_rank and
    max_rank: a rank name ("Ritualist", "Ritualist 3") or badge number (tier * 10 + subrank) to keep matches whose
    average rank is in that range; the player's own rank is in the tracker data."""
    try:
        names = _deadlock_names()
        lookup = {_key(n): i for i, n in names["heroes"].items()}
        lookup.update({_key(n)[3:]: i for i, n in names["heroes"].items() if _key(n).startswith("the")})

        def hero_id(h):
            if h is None:
                return None
            if str(h).isdigit():
                return str(h)
            if _key(h) not in lookup:
                raise ValueError(f"unknown hero {h!r}; heroes are " + ", ".join(sorted(names["heroes"].values())))
            return lookup[_key(h)]
        me, vs = hero_id(hero), hero_id(enemy)
        span = {"min_unix_timestamp": int(time.time() - float(days) * 86400),
                "min_average_badge": _badge(min_rank, names, True), "max_average_badge": _badge(max_rank, names, False)}
        heroes = _get(f"{DEADLOCK}/analytics/hero-stats", 60, **span)
        try:
            bans = {str(b["hero_id"]): _pct(b.get("bans") or 0, b.get("matches")) for b in
                    _get(f"{DEADLOCK}/analytics/hero-ban-stats", 60, **span)}
        except Exception:
            bans = {}
        if me:
            items = _get(f"{DEADLOCK}/analytics/item-stats", 90, hero_id=me, min_matches=50, **span)
            maxed = _get(f"{DEADLOCK}/analytics/ability-max-first-stats", 60, hero_id=me, **span)
            lanes = [c for c in _get(f"{DEADLOCK}/analytics/hero-counter-stats", 90, min_matches=100, **span)
                     if str(c.get("hero_id")) == me]
    except Exception as e:
        return _failed("deadlock-api", e)
    hname = lambda i: names["heroes"].get(str(i)) or f"hero {i}"
    games = sum(h.get("matches") or 0 for h in heroes) / 12  # twelve heroes a match, each at most once
    ranks = [f"average rank {r} or {w}" for r, w in ((min_rank, "above"), (max_rank, "below")) if r]
    out = [f"deadlock-api.com, normal matches of the last {days:g} days, {' and '.join(ranks) or 'all ranks'}, "
           f"{round(games):,} matches. https://deadlock-api.com"]
    rows = sorted(heroes, key=lambda h: -(h.get("matches") or 0))
    line = lambda h: (f"{hname(h['hero_id'])}: picked {_pct(h.get('matches') or 0, games)}% | won "
                      f"{_pct(h.get('wins') or 0, h.get('matches'))}% ({h.get('matches') or 0:,})"
                      + (f" | banned {bans[str(h['hero_id'])]}%" if str(h["hero_id"]) in bans else "")
                      + f" | K/D/A {round((h.get('total_kills') or 0) / max(h.get('matches') or 1, 1), 1)}/"
                      f"{round((h.get('total_deaths') or 0) / max(h.get('matches') or 1, 1), 1)}/"
                      f"{round((h.get('total_assists') or 0) / max(h.get('matches') or 1, 1), 1)}")
    if not me:
        out.append("hero: picked (share of matches) | won (matches) | banned | kills/deaths/assists a match")
        out += [line(h) for h in rows]
        return "\n".join(out)
    mine = next((h for h in rows if str(h.get("hero_id")) == me), None)
    if not mine:
        return out[0] + f"\nNo {hname(me)} matches in that range."
    by_win = sorted(rows, key=lambda h: -((h.get("wins") or 0) / max(h.get("matches") or 1, 1)))
    out.append(line(mine) + f" (win rate {by_win.index(mine) + 1} of {len(rows)} heroes)")
    n = mine.get("matches") or 0
    out.append(f"Items {hname(me)} players buy in at least 5% of matches: name (tier, slot, cost) | bought in | average "
               "minute | won when bought. Items bought late win more just because the winning side is richer: compare "
               "an item with others bought around the same minute and with the hero's own win rate above.")
    for i in sorted(items, key=lambda i: -(i.get("matches") or 0)):
        meta = names["items"].get(str(i.get("item_id")))
        if meta and (i.get("matches") or 0) >= 0.05 * n:
            out.append(f"{meta[0]} ({meta[1]}, {meta[2]}, {meta[3]}) | {_pct(i['matches'], n, 0)}% | "
                       f"{round((i.get('avg_buy_time_s') or 0) / 60)} | {_pct(i.get('wins') or 0, i['matches'])}%")
    total = sum(a.get("matches") or 0 for a in maxed)
    out.append("Ability maxed first: " + "; ".join(
        f"{names['abilities'].get(str(a['ability_id']), 'ability ' + str(a['ability_id'])) if a.get('ability_id') else 'none maxed'} "
        f"{_pct(a.get('matches') or 0, total, 0)}% of players, won {_pct(a.get('wins') or 0, a.get('matches'))}%"
        for a in sorted(maxed, key=lambda a: -(a.get("matches") or 0))))
    lanes.sort(key=lambda c: -((c.get("wins") or 0) / max(c.get("matches_played") or 1, 1)))
    out.append(f"{hname(me)}'s win rate laning against each enemy hero (same lane, 100+ matches), best first: "
               + "; ".join(
                   f"{hname(c.get('enemy_hero_id'))} {_pct(c.get('wins') or 0, c.get('matches_played'))}% "
                   f"({c.get('matches_played') or 0:,})" for c in lanes))
    if vs:
        c = next((c for c in lanes if str(c.get("enemy_hero_id")) == vs), None)
        if not c:
            out.append(f"{hname(me)} against {hname(vs)} in lane: under 100 matches in that range.")
        else:
            g = c.get("matches_played") or 1
            a = lambda k: round((c.get(k) or 0) / g, 1)
            out.append(f"{hname(me)} against {hname(vs)} in lane, a match on average ({hname(me)} / {hname(vs)}): "
                       f"won {_pct(c.get('wins') or 0, g)}% of {g:,}; kills {a('kills')} / {a('enemy_kills')}; deaths "
                       f"{a('deaths')} / {a('enemy_deaths')}; assists {a('assists')} / {a('enemy_assists')}; souls "
                       f"{round(a('networth'))} / {round(a('enemy_networth'))}; last hits {a('last_hits')} / "
                       f"{a('enemy_last_hits')}; denies {a('denies')} / {a('enemy_denies')}; objective damage "
                       f"{round(a('obj_damage'))} / {round(a('enemy_obj_damage'))}")
    return "\n".join(out)


def read_page(url, max_chars=20000):
    """A web page as plain text, without scripts, styles or tags."""
    if not str(url).startswith(("http://", "https://")):
        raise ValueError("read_page takes a web link")
    req = urllib.request.Request(str(url), headers={"User-Agent": "Mozilla/5.0 (personal game tracker coach)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(3_000_000).decode(r.headers.get_content_charset() or "utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style|noscript|svg)\b[^>]*>.*?</\1>", " ", raw)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", text).strip()[:max_chars]
