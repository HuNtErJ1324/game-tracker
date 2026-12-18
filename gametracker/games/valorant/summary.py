"""Riot's raw responses turned into the records the tracker stores: a match summary, the rank, the career."""
from collections import Counter

from .content import NON_ROUND_QUEUES, QUEUES
from .rounds import extract_rounds, round_starts

MATCH_VERSION = 8  # bump when the stored summary gains fields; older matches get re-fetched (8: abilities read through your keybinds)


def rank(mmr, content):
    """The current competitive rank, from Riot's MMR record."""
    tiers = content["tiers"]
    latest = (mmr.get("LatestCompetitiveUpdate") or {})
    seasonal = ((mmr.get("QueueSkills") or {}).get("competitive") or {}).get("SeasonalInfoBySeasonID") or {}
    cur = seasonal.get(latest.get("SeasonID")) or {}
    tier = latest.get("TierAfterUpdate") or cur.get("CompetitiveTier") or 0
    return {
        "tier": tier, "rank": tiers.get(tier, {}).get("name", "Unranked"), "icon": tiers.get(tier, {}).get("icon"),
        "rr": latest.get("RankedRatingAfterUpdate", cur.get("RankedRating")),
        "season_wins": cur.get("NumberOfWinsWithPlacements", cur.get("NumberOfWins")),
        "season_games": cur.get("NumberOfGames"), "leaderboard": cur.get("LeaderboardRank"),
    }


CAREER_QUEUES = {"competitive": "Competitive", "premier": "Premier", "unrated": "Unrated", "swiftplay": "Swiftplay"}


def career(mmr, content):
    """Riot's record of every act you played, per queue: games and wins, plus final and peak rank in Competitive.
    (Riot keeps only your last 25 matches, but these totals go back to your first act.) Old acts use today's rank
    names, which match up to Diamond; Riot renumbered the ranks above it when Ascendant was added."""
    tiers, acts = content["tiers"], content.get("acts") or {}
    queues = {}
    for q in CAREER_QUEUES:
        rows = []
        for sid, s in (((mmr.get("QueueSkills") or {}).get(q) or {}).get("SeasonalInfoBySeasonID") or {}).items():
            s = s or {}
            if not s.get("NumberOfGames"):
                continue
            act = acts.get(sid.lower(), {})
            row = {"act": act.get("label") or sid[:8], "start": act.get("start"), "games": s["NumberOfGames"],
                   "wins": s.get("NumberOfWinsWithPlacements") or s.get("NumberOfWins") or 0}
            if q == "competitive":
                tier = s.get("CompetitiveTier") or 0
                peak = max([int(t) for t, n in (s.get("WinsByTier") or {}).items() if n and str(t).isdigit()] + [tier])
                row.update(tier=tier, rank=tiers.get(tier, {}).get("name", "Unranked"), icon=tiers.get(tier, {}).get("icon"),
                           peak_tier=peak, peak_rank=tiers.get(peak, {}).get("name", "Unranked"), rr=s.get("RankedRating"),
                           leaderboard=s.get("LeaderboardRank") or None)
            rows.append(row)
        rows.sort(key=lambda r: r["start"] or 0)
        if rows:
            queues[q] = rows
    return {"queues": queues}


def summarize(d, puuid, rr_info, content, names=None):
    names = names or {}
    agents, tiers = content["agents"], content["tiers"]
    info = d["matchInfo"]
    mapinfo = content["maps"].get(info.get("mapId")) or {}
    players = d.get("players") or []
    me = next((p for p in players if p["subject"] == puuid), None)
    if not me:
        return None
    st = me.get("stats") or {}
    queue = info.get("queueID") or info.get("queueId") or ""
    rounds = st.get("roundsPlayed") or len(d.get("roundResults") or [])
    is_rounds = queue not in NON_ROUND_QUEUES and rounds > 0
    dmg = hs = bs = ls = 0
    first_kills = 0
    for rr in d.get("roundResults") or []:
        for ps in rr.get("playerStats") or []:
            if ps.get("subject") == puuid:
                for dm in ps.get("damage") or []:
                    dmg += dm.get("damage", 0)
                    hs += dm.get("headshots", 0)
                    bs += dm.get("bodyshots", 0)
                    ls += dm.get("legshots", 0)
        kills = sorted((k for ps in rr.get("playerStats") or [] for k in ps.get("kills") or []),
                       key=lambda k: k.get("roundTime", 0))
        if kills and kills[0].get("killer") == puuid:
            first_kills += 1
    teams = {t["teamId"]: t for t in d.get("teams") or []}
    mine = teams.get(me.get("teamId"), {})
    other = next((t for tid, t in teams.items() if tid != me.get("teamId")), {})
    by_score = sorted(players, key=lambda p: (p.get("stats") or {}).get("score", 0), reverse=True)
    rr = rr_info.get(info["matchId"], {})
    agent = agents.get((me.get("characterId") or "").lower(), {})
    tier = rr.get("TierAfterUpdate") or me.get("competitiveTier") or 0
    won = mine.get("won")
    if is_rounds and mine and other and mine.get("roundsWon") == other.get("roundsWon"):
        won = None  # draw
    if queue == "deathmatch":
        won = None  # free-for-all: placement is the result
    s = {
        "match_id": info["matchId"],
        "start": info.get("gameStartMillis", 0) / 1000,
        "length_sec": info.get("gameLengthMillis", 0) / 1000,
        "queue": QUEUES.get(queue, queue.title()),
        "ranked": bool(info.get("isRanked")),
        "v": MATCH_VERSION,
        "map": mapinfo.get("displayName") or (info.get("mapId") or "?").rsplit("/", 1)[-1],
        "map_icon": mapinfo.get("displayIcon") if mapinfo.get("xMultiplier") else None,
        "map_splash": mapinfo.get("splash"),
        "agent": agent.get("name", "?"), "agent_icon": agent.get("icon"),
        "kills": st.get("kills", 0), "deaths": st.get("deaths", 0), "assists": st.get("assists", 0),
        "round_based": is_rounds,
        "acs": round(st.get("score", 0) / rounds) if is_rounds else None,
        "adr": round(dmg / rounds) if is_rounds else None,
        "hs_pct": round(100 * hs / (hs + bs + ls), 1) if hs + bs + ls else None,
        "first_kills": first_kills,
        "won": won,
        "rounds_won": mine.get("roundsWon") if is_rounds else None,
        "rounds_lost": other.get("roundsWon") if is_rounds else None,
        "placement": by_score.index(me) + 1, "players": len(players),
        "rr_change": rr.get("RankedRatingEarned"), "rank": tiers.get(tier, {}).get("name") if tier else None,
        "name": names.get(puuid) or f"{me.get('gameName', '')}#{me.get('tagLine', '')}",
        "rounds": extract_rounds(d, puuid, mapinfo, content) if is_rounds else [],
        "scoreboard": _scoreboard(d, puuid, content, rounds, is_rounds, names),
    }
    for n, gt0 in round_starts(d).items():  # when each round's barriers dropped (game time, ms)
        if 0 <= n < len(s["rounds"]) and s["rounds"][n]["n"] == n:
            s["rounds"][n]["gt0"] = gt0
    return s


def _scoreboard(d, puuid, content, rounds, is_rounds, names=None):
    names = names or {}
    """Every player's line: agent, rank, K/D/A, ACS, ADR, HS%, first kills; marked ally/enemy/party."""
    agents, tiers = content["agents"], content["tiers"]
    dmg, hs, shots, fk = Counter(), Counter(), Counter(), Counter()
    for r in d.get("roundResults") or []:
        kills = sorted((k for ps in r.get("playerStats") or [] for k in ps.get("kills") or []),
                       key=lambda k: k.get("roundTime", 0))
        if kills:
            fk[kills[0].get("killer")] += 1
        for ps in r.get("playerStats") or []:
            for dm in ps.get("damage") or []:
                sid = ps.get("subject")
                dmg[sid] += dm.get("damage", 0)
                hs[sid] += dm.get("headshots", 0)
                shots[sid] += dm.get("headshots", 0) + dm.get("bodyshots", 0) + dm.get("legshots", 0)
    players = d.get("players") or []
    me = next(p for p in players if p["subject"] == puuid)
    out = []
    for p in players:
        sid, st = p["subject"], p.get("stats") or {}
        agent = agents.get((p.get("characterId") or "").lower(), {})
        tier = p.get("competitiveTier") or 0
        out.append({
            "name": names.get(sid) or (f"{p['gameName']}#{p.get('tagLine') or ''}" if p.get("gameName") else None),
            "me": sid == puuid,
            "team": "ally" if p.get("teamId") == me.get("teamId") else "enemy",
            "party": sid != puuid and bool(p.get("partyId")) and p.get("partyId") == me.get("partyId"),
            "agent": agent.get("name", "?"), "agent_icon": agent.get("icon"),
            "rank": tiers.get(tier, {}).get("name") if tier else None,
            "rank_icon": tiers.get(tier, {}).get("icon") if tier else None,
            "kills": st.get("kills", 0), "deaths": st.get("deaths", 0), "assists": st.get("assists", 0),
            "score": st.get("score", 0),
            "acs": round(st.get("score", 0) / rounds) if is_rounds and rounds else None,
            "adr": round(dmg[sid] / rounds) if is_rounds and rounds else None,
            "hs_pct": round(100 * hs[sid] / shots[sid], 1) if shots[sid] else None,
            "fk": fk[sid],
        })
    out.sort(key=lambda x: -x["score"])
    return out
