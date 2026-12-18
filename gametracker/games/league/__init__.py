"""League of Legends: ranks and LP, every match in full with its timeline, champion mastery, what the game showed
while you played, and what replays you download add.

    common.py   ids, queues, roles, ranks, and where things are on Summoner's Rift
    content.py  names and icons of champions, items, spells and runes (Riot's Data Dragon)
    lcu.py      the League client's local API: profile, ranks, mastery, match history (gaming PC)
    live.py     the in-game Live Client Data API: the Now Playing card and a per-match live log (gaming PC)
    replay.py   replays you downloaded in the client (.rofl): Riot's roles, level and death times, end-of-game extras
    moves.py    everyone's movement, and every minion and jungle monster, from a replay's packets
    inventory.py  everyone's item purchases from a replay's packets
    summary.py  a match record + its timeline (+ the live log) -> the stored match and everyone's positions
    panels.py   dashboard panels (server)
    opgg.py     OP.GG's builds, runes, skill orders and matchups for your champions, next to yours (server)
    coach.py    text for the coach (server)
"""
import json
import os
import threading
import time

from ... import db, net
from ...config import DATA_DIR
from ..providers.riot import RiotGame
from . import coach, common, panels

PER_SYNC = 10            # matches fetched in full per sync
REPLAYS_PER_SYNC = 3     # replays read per sync for matches stored before
FRESH_TIMELINE = 1800    # a match younger than this without a timeline is tried again later instead of stored
ASK_GAP = 300            # seconds between the syncs that replays you downloaded ask for


class League(RiotGame):
    product = common.PRODUCT
    key = "league"
    title = name = "League of Legends"
    competitive = True
    exe_names = ("League of Legends.exe",)  # the client and lobby live in the same folder
    sync_delays = (90, 420, 1500)  # the client lists a match at once; its timeline can take a few minutes
    sync_while_playing = True
    match_view = "league"
    kept_match_fields = ("live", "lp_change")  # a match fetched again keeps what only the first sync could know
    data_notes = (
        "League matches (game `riot:league_of_legends`, ids `lol:<game id>`, `v` >= 2; older rows are a stub; `v` 3 adds "
        "everyone's purchases, stats, minutes and path, kill_feed and the replay's routes) have queue, "
        "queue_id, map, mode, patch, won, remake (an early surrender: not a real game), side (Blue/Red), champion, role "
        "(TOP/JUNGLE/MIDDLE/BOTTOM/UTILITY, inferred from where each player spent minutes 2-10, Smite and farm, or "
        "Riot's own when a replay was read: role_from 'riot'; role_name is the word), opponent (the enemy in the same role), K/D/A, cs, cs_min, jungle_cs, gold, gpm, damage "
        "(to champions), dpm, dmg_share (% of your team's), taken, mitigated, healing, obj_damage, vision, vision_min, "
        "wards, wards_killed, control_wards, kp (kill participation %), lp_change (ranked only, when one match came "
        "between two rank reads), spells, keystone, runes, items, `build` (every purchase: t seconds, name, gold, kind "
        "completed|boots|component|starter|consumable|trinket, sold: t; build_from 'replay' = exact, from a downloaded "
        "replay's item packets, consumables left out, or 'live' = the live log's 2 s samples), `opp_build` (your lane "
        "opponent's purchases, same form), `builds_from` (where everyone's purchases came from: replay or live), `skills` (skill points in order: t, key Q/W/E/R, "
        "level), `timeline` (every minute: t, your gold/cs/xp/level/jungle cs, both teams' total gold as ally/enemy, "
        "and your lane opponent's opp_gold/opp_cs/opp_xp), `at` (at minutes 5/10/15/20: your cs/gold/xp, the "
        "opponent's, and csd/gd/xpd = yours minus theirs, team_gd), `path` (where you were each minute: [minute, "
        "place]), `deaths_at` (t, by, helpers, where, x/y 0..1 on the minimap, enemies = killer + assists, allies = "
        "your allies who took part in a kill close by within 15 s, fight index or null, level; gold = unspent gold when the live log exists, "
        "dead = seconds dead when the live log or a replay has it), `kills_at` (t, victim, where, solo, fight), `assists_at`, "
        "`fights` (3+ kills close together: t0, t1, where, ally_deaths, enemy_deaths, you {kills, assists, died, there}, "
        "then: the objective either team took within 60 s), `objectives` (t, kind dragon|baron|herald|grubs|atakhan|"
        "tower|inhibitor, name, team ally|enemy = who took it, you = you got it or helped, by = the champion who got it), "
        "`kill_feed` (every champion kill in the match: t, killer and victim participant ids (killer 0 = a tower, minion or "
        "monster), assists [ids], where, fight index or null; ids are the scoreboard's pid), `teams` (ally/enemy: kills, "
        "gold, towers, dragons, barons, heralds, grubs, inhibitors, bans) and `scoreboard` (all ten: role, K/D/A, cs, "
        "gold, damage, vision, wards, kp, dmg_share, items, spells, keystone, first_item = seconds to their first "
        "completed item; from v 3 also pid, runes (all six), physical/magic/true_damage to champions, physical/magic/"
        "true_taken, turret_damage, turrets, inhibitors, gold_spent, largest_crit, longest_life, spree, largest_multikill, "
        "units_healed, cc_total, multikills, firsts; build = their purchases like `build`; minutes = their gold/cs/xp/level "
        "at each of `timeline.t`; path = where they were each minute [minute, place]). Arena matches have round_based false, placement and players (teams). A match played while "
        "the tracker ran has `live` from the game's own live feed: banked_sec (seconds alive with 1,500+ gold unspent), "
        "peak_gold, dead_sec, steals, aces, your_multikills. A match whose replay you downloaded in the client has "
        "`replay` (patch, file, checked = how the packet data was checked, riot_roles, `you` = casts {Q,W,E,R,D,F}, "
        "pings {kind: n}, control_wards placed, own_jungle / enemy_jungle monsters killed, plates, time_dead, "
        "epic_damage, shielded, healed_allies, cc_on_champions, stolen, taken_from_champions, items_bought, "
        "consumables, disconnected; levels [[level, t]] and opp_levels for your lane opponent; level_race [{level 2/3/"
        "6/11/16, you, opp: seconds}]; death_timers [[t, seconds dead]]; players: all ten's lv6, time_dead, pings, "
        "control_wards, enemy_jungle, plates, epic_damage, longest_death (from v 3 also everything `you` has: casts, "
        "ping_kinds, own_jungle, shielded, healed_allies, cc_on_champions, stolen, taken_from_champions, items_bought, "
        "consumables, disconnected, and levels [[level, t]], death_timers); when the replay's movement was read and agrees "
        "with Riot's positions: movement true, route [[t, place]] = where you went, a new entry each time you moved to "
        "a new part of the map (such as mid lane, river (bot side), enemy jungle (top side), your base, or dead), and opp_route, your lane opponent's for the first 15 "
        "minutes; routes {pid: route} = everyone's, the whole match (v 3); camps [[t, camp, champion nearest it then, that champion's team]] = every jungle camp taken, when its "
        "last monster died, camps named from your side such as 'your blue buff', 'enemy raptors', 'bot-side scuttle "
        "crab') and enemy_jungle_cs. Snapshot kinds: `lol_rank` (queues: tier, division, lp, "
        "wins, losses), `lol_mastery` (champion mastery points), and `lol_tracks:<game id>` (everyone's position each "
        "minute, and every half second as `paths` with every minion and monster as `mobs` when a replay's movement was "
        "read, for the match page: not useful to read).")

    def __init__(self):
        self._lock = threading.Lock()
        self._recorder = None
        self._replay_dir = None  # the client's replay folder, as the last sync found it
        self._tried = set()      # replays (game id, key) a sync has already tried, so they don't ask again
        self._asked = 0.0

    # ---------------- gaming PC ----------------

    def _state(self):
        try:
            with open(os.path.join(DATA_DIR, "league.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_state(self, state):
        os.makedirs(DATA_DIR, exist_ok=True)
        path = os.path.join(DATA_DIR, "league.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(path + ".tmp", path)

    def sync(self, game, sink):
        from . import content, lcu
        c = lcu.Client(game.get("install_dir"))
        me = c.me()
        puuid = me.get("puuid")
        try:
            static = content.load()
        except Exception as e:
            raise net.Unavailable(f"Riot's Data Dragon can't be reached for champion and item names ({type(e).__name__}).")
        now = time.time()
        rank = self._rank(c, me, static)
        sink.snapshot(self.game_id, "lol_rank", rank)
        mastery = self._mastery(c, static)
        if mastery:
            sink.snapshot(self.game_id, "lol_mastery", {"champions": mastery})

        with self._lock:
            state = self._state()
            prev = state.get("ranks") or {}  # {queue: [rank value, when it was read]}
            lps = state.get("lp") or {}      # {game id: LP change}, from the client's notification after each ranked match
            note = c.lp_change()
            if note:
                lps[str(note["game_id"])] = note["delta"]
                lps = dict(list(lps.items())[-40:])
            known = set(sink.known_matches(self.game_id, min_v=common.MATCH_VERSION))
            try:
                history = c.history()
            except lcu.NotFound:
                raise net.Unavailable("The League client's match history isn't available yet; try again shortly.")
            todo = [h for h in history if common.match_id(h.get("gameId")) not in known
                    and (h.get("gameMode") or "").upper() not in common.SKIPPED_MODES]
            reps = self._replays_waiting(c)  # {game id: (path, key)} replays you downloaded and the tracker hasn't read
            new_ranked = {}  # ranked matches that ended after that queue's rank was last read
            for h in todo:
                q = common.RANKED_QUEUES.get(h.get("queueId"))
                if q and q in prev and (h.get("gameCreation") or 0) / 1000 + (h.get("gameDuration") or 0) > prev[q][1]:
                    new_ranked.setdefault(q, []).append(h.get("gameId"))
            stored, waiting, done = 0, 0, set()
            for h in todo[:PER_SYNC]:
                gid = h.get("gameId")
                try:
                    g = c.game(gid)
                except lcu.NotFound:
                    continue
                tl = c.timeline(gid)
                start = (g.get("gameCreation") or 0) / 1000
                if not tl and now - start - (g.get("gameDuration") or 0) < FRESH_TIMELINE:
                    waiting += 1
                    continue
                q = common.RANKED_QUEUES.get(g.get("queueId"))
                lp = lps.get(str(gid))
                if lp is None and q and new_ranked.get(q) == [gid] and q in rank["values"]:
                    lp = rank["values"][q] - prev[q][0]  # the only match since the last reading
                rep = self._read_replay(gid, reps.pop(gid, None), g, tl)
                got = self._summarize(g, tl, puuid, static, lp, rep)
                done.add(gid)
                if not got:
                    continue
                self._store(sink, gid, *got)
                stored += 1
            for q, v in rank["values"].items():  # a queue with a match still to store keeps its old reading
                if not set(new_ranked.get(q) or []) - done:
                    prev[q] = [v, now]
            state["ranks"], state["lp"] = prev, lps
            self._save_state(state)
            # replays of matches stored before (or older than the client's match history): the match again, with them
            later = {h.get("gameId") for h in todo}  # these come with their match when it's stored
            self._tried |= {(g, r[1]) for g, r in reps.items() if g in later}
            read = self._sync_replays(c, sink, puuid, static, lps, {g: r for g, r in reps.items() if g not in later})
        msgs = [f"{stored} new match{'es' if stored != 1 else ''}"]
        if waiting:
            msgs.append(f"{waiting} waiting for Riot's timeline")
        if len(todo) > PER_SYNC:
            msgs.append(f"{len(todo) - PER_SYNC} more next sync")
        msgs += read
        solo = next((q for q in rank["queues"] if q["queue"] == "RANKED_SOLO_5x5"), None)
        if solo and solo.get("tier"):
            msgs.append(f"Solo/Duo {common.rank_text(solo['tier'], solo['division'], solo['lp'])}")
        return "; ".join(msgs)

    def _summarize(self, g, tl, puuid, static, lp, rep):
        from . import content, live, summary
        start = (g.get("gameCreation") or 0) / 1000
        champ = content.champion(static, next((p.get("championId") for p in g.get("participants") or []
                                               if _is_me(g, p, puuid)), None))
        return summary.summarize(g, tl, puuid, static, live=live.find(g.get("gameId"), start, champ), lp_change=lp,
                                 replay=rep)

    def _store(self, sink, gid, match, tracks):
        if tracks:
            sink.snapshot(self.game_id, f"lol_tracks:{gid}", tracks)
        sink.match(common.match_id(gid), self.game_id, match["start"], match)

    # ---------------- replays you downloaded (see replay.py) ----------------

    def wants_sync(self, game):
        """A replay you downloaded that no sync has tried yet asks for one, while the League client is open and the
        game isn't showing anything (a match or a replay: replays are read after those). Otherwise replays are read
        at the syncs after each match."""
        from . import live, replay
        if time.time() - self._asked < ASK_GAP or not replay.available():
            return False
        if not os.path.exists(os.path.join(game.get("install_dir") or "", "lockfile")):
            return False  # the client isn't open
        new = {(gid, key) for gid, _, key in replay.pending(None, self._replay_dir or replay.folder(None))} - self._tried
        if not new or live.fetch(timeout=0.3):
            return False
        self._asked = time.time()
        return "replay downloaded"

    def _replays_waiting(self, c):
        from . import live, replay
        try:
            if not replay.available() or live.fetch(timeout=0.5):
                return {}  # no zstd yet (restart the tracker), or a match is on: replays wait until it's over
            self._replay_dir = replay.folder(c)
            return {gid: (path, key) for gid, path, key in replay.pending(c, self._replay_dir)}
        except Exception as e:
            print(f"[league] replays: {type(e).__name__}: {e}")
            return {}

    def _read_replay(self, gid, item, g, tl):
        """What a replay adds to its match, or None. A replay that can't be used is noted and not tried again (until
        the file changes); one that can't be opened right now is tried again next sync."""
        from . import replay
        if not item:
            return None
        path, key = item
        self._tried.add((gid, key))
        try:
            rep = replay.read(path, g, tl)
        except OSError as e:
            print(f"[league] replay {gid} can't be read right now ({e}); trying again next sync")
            return None
        except replay.BadReplay as e:
            print(f"[league] replay {gid} left out: {e}")
            rep = None
        except Exception as e:
            print(f"[league] couldn't read replay {gid}: {type(e).__name__}: {e}")
            rep = None
        replay.mark(gid, key)
        if rep:
            rep["file"] = os.path.basename(path)
            print(f"[league] replay {gid}: {'; '.join(rep['checked'].values()) or 'the stats block only'}")
        return rep

    def _sync_replays(self, c, sink, puuid, static, lps, reps):
        """Replays of matches already stored, or older than the client's match history: each match again, with what
        its replay adds. A few a sync; the rest wait."""
        from . import lcu, replay
        ok = bad = 0
        for gid, (path, key) in list(reps.items())[:REPLAYS_PER_SYNC]:
            self._tried.add((gid, key))  # one that can't be read now waits for the syncs after a match
            try:
                g = c.game(gid)
                tl = c.timeline(gid)
            except lcu.NotFound:
                print(f"[league] replay {gid}: the client has no record of its match, so it was left out")
                replay.mark(gid, key)
                bad += 1
                continue
            except Exception as e:
                print(f"[league] replay {gid}: the client didn't answer ({type(e).__name__}); trying again next sync")
                break
            if not tl and time.time() - (g.get("gameCreation") or 0) / 1000 < FRESH_TIMELINE + 3600:
                continue  # its timeline may still come
            rep = self._read_replay(gid, (path, key), g, tl)
            got = self._summarize(g, tl, puuid, static, lps.get(str(gid)), rep) if rep else None
            if not got:
                if rep:
                    print(f"[league] replay {gid}: you didn't play in that match, so it was left out")
                bad += 1
                continue
            self._store(sink, gid, *got)
            ok += 1
        if not ok and not bad:
            return []
        return [f"{ok} replay{'s' if ok != 1 else ''} read" + (f", {bad} left out" if bad else "")]

    @staticmethod
    def _rank(c, me, static):
        from . import content
        ranked = c.ranked() or {}
        queues, values = [], {}
        for q in ranked.get("queues") or []:
            tier = q.get("tier") if q.get("tier") not in (None, "", "NONE") else None
            row = {"queue": q.get("queueType"), "name": common.RANKED_NAMES.get(q.get("queueType"), q.get("queueType")),
                   "tier": tier, "division": q.get("division") if q.get("division") not in ("NA", "") else None,
                   "lp": q.get("leaguePoints"), "wins": q.get("wins") or 0, "losses": q.get("losses") or 0,
                   "crest": content.crest(tier), "provisional": q.get("provisionalGamesRemaining") or 0,
                   "previous": q.get("previousSeasonEndTier") if q.get("previousSeasonEndTier") not in (None, "", "NONE") else None}
            if not tier and not row["wins"] and not row["losses"] and not row["provisional"]:
                continue
            v = common.rank_value(tier, row["division"], row["lp"])
            if v is not None:
                values[row["queue"]] = v
            queues.append(row)
        name = f"{me.get('gameName') or me.get('displayName')}#{me.get('tagLine') or ''}"
        icon = me.get("profileIconId")
        return {"name": name, "level": me.get("summonerLevel"), "queues": queues, "values": values,
                "icon": f"{content.CDN}/{static['version']}/img/profileicon/{icon}.png" if icon else None}

    @staticmethod
    def _mastery(c, static):
        from . import content
        rows = c.mastery()
        if isinstance(rows, dict):  # some client versions wrap the list
            rows = rows.get("masteries") or rows.get("champions") or []
        out = []
        for r in sorted(rows or [], key=lambda r: -(r.get("championPoints") or 0))[:40]:
            ch = content.champion(static, r.get("championId"))
            out.append({"champion": ch["name"], "icon": ch["icon"], "level": r.get("championLevel"),
                        "points": r.get("championPoints") or 0, "last_played": (r.get("lastPlayTime") or 0) / 1000 or None})
        return out

    def playing(self, game, pids):
        """Watching a replay or spectating starts the game too: that isn't play."""
        from . import live
        watching = live.watching(pids, game.get("install_dir"))
        return None if watching is None else not watching

    def live(self, game):
        from . import live
        with self._lock:
            if not self._recorder:
                self._recorder = live.Recorder()
        self._recorder.ensure(game.get("install_dir"))
        return live.card(self._recorder.last or live.fetch())

    # ---------------- server ----------------

    def modes(self, game):
        return panels.modes()

    def panel(self, game, mode=None):
        return panels.panels(mode)

    def detail(self, game, key):
        return panels.champion_page(key)  # a champion's page (linked from the Champions table)

    def match_extra(self, match_id, data):
        snap = db.latest_snapshot(self.game_id, f"lol_tracks:{data.get('match_id')}") if data.get("match_id") else None
        return {"tracks": snap["data"]} if snap else None

    def coach_context(self, game):
        return coach.coach_context()

    def match_context(self, data):
        return coach.match_context(data)

    def reference_links(self, game):
        from . import opgg
        return opgg.cached_links()


def _is_me(g, p, puuid):
    pid = p.get("participantId")
    return any(i.get("participantId") == pid and (i.get("player") or {}).get("puuid") == puuid
               for i in g.get("participantIdentities") or [])


PLUGIN = League()
