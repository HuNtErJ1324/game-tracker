"""VALORANT: rank, every match round by round, saved replays, and the evidence the improvement reviews use.

    api.py          Riot's services, through the Riot Client's own login (gaming PC)
    content.py      queues, and names/icons of maps, agents, ranks, weapons
    summary.py      Riot's raw responses -> the stored match, rank and career records
    rounds.py       the per-round part of a match summary
    evidence.py     what the PC saw: inputs, ability timing, video frames; when to record
    keybinds.py     your VALORANT keybinds, so key presses are read as what they do in your game
    tracks.py       where everyone was at each kill, plant and defuse: the round replay on the match page
    replay_file.py  reader for saved .vrf replays
    movement.py     everyone's movement inside a replay (builds whose scramble is known)
    find_build.py   works out a new build's scramble from one of its replays (`python -m gametracker valorant-patch`)
    replay.py       a replay lined up with its match: all ten players' utility
    paths.py        a replay's movement per player and round: exact positions for the round replay and the coach
    stats.py        numbers from stored matches, shared by panels and coach text
    panels.py       dashboard panels (server)
    coach.py        text for the coach (server)
"""
import json
import os

from ... import db
from ...config import CACHE_DIR
from ..providers.riot import RiotGame
from . import coach, content, panels


class Valorant(RiotGame):
    product = content.PRODUCT
    key = "valorant"
    title = panels.TITLE
    name = "VALORANT"
    competitive = True
    exe_names = ("VALORANT-Win64-Shipping.exe",)  # the Riot Client lives in the same folder
    sync_delays = (45, 240)
    sync_while_playing = True
    reads_inputs = True
    records_matches = True
    death_reviews = True
    kept_match_fields = ("video", "replay")  # a re-download after the recording is gone keeps its frames' summary,
    match_view = "valorant"                  # and what a saved replay added
    data_notes = (
        "Snapshot kinds: `val_rank`, `val_career` (Riot's record of every VALORANT act per queue: {queues: {competitive: "
        "[{act, start, games, wins, tier, rank, peak_rank, rr}], unrated, swiftplay, premier}}), `val_trackergg` (lifetime "
        "competitive stats imported from tracker.gg, covering years of matches the tracker never saw: overall, attack, "
        "defense, roles, agents, maps with best agents, loadouts, weapons).\n"
        "VALORANT match `data` has queue, map, agent, K/D/A, acs, adr, hs_pct, rr_change, won, `rounds` (per round: side, "
        "won, end, buy, enemy_buy, loadout, team_loadout, enemy_loadout, weapon, kills[{t,weapon,victim,area,x,y}], "
        "death{t,by,weapon,area,x,y,kx,ky}, fk, fd, traded, kast, plant, feed[...]) and `scoreboard` (every player's "
        "line). Rounds may have `abilities` [{k: c|q|e|x, t: seconds after the barriers dropped, negative = buy phase}] "
        "from the player's key presses (read through their own VALORANT keybinds), and the match an `abilities` summary "
        "(names and keys per slot, check per slot: riot casts vs timed casts and status exact|close|off|unrecorded, where "
        "unrecorded means that ability's key wasn't being read when the match was played; first_s, buy_phase, "
        "deaths_no_util (null when an ability was unrecorded), ult_rounds).\n"
        "A VALORANT match whose replay the player saved also has `replay.rounds[]` (n = the round index): `utility` for "
        "all ten players [{t, agent, who: me|ally|enemy (when both teams run the agent this is worked out from whose "
        "abilities were active at that instant; null if that wasn't clear), what: Riot's internal name for the object "
        "such as \"WorldSmoke\" or \"TripWire\", kind: placed (where it landed or was set) | thrown (where it was thrown "
        "from, so about where that player stood) | unit (a drone or bot), dur: seconds it lasted or null if it stayed "
        "until the round ended, x, y, area}], `ults` [{t, agent, who}], `drops` (weapons dropped after the barriers "
        "fell: t, x, y, area) and `orbs` (ult orbs: x, y, area, taken: t or null). t is seconds after the barriers "
        "dropped (negative = buy phase) and x, y, area are on the same map scale as kills. `replay.paths` says whether "
        "everyone's movement was read from it (\"exact\") or why not (an unknown game patch, say). The replay gives no "
        "aim, health or damage: don't infer them from it.\n"
        "Snapshot `val_tracks:<match id>` (the match id without `val:`; matches still in Riot's recent history, and "
        "older ones whose saved replay was read) holds "
        "where all ten players stood at every kill, plant and defuse, which the match page's round replay animates: "
        "{players: [{name, agent, team: ally|enemy, me}], m: minimap units per metre, spawn: {attack|defense: [x, y]}, "
        "areas: [callout names], rounds: [{n, won, side, result, end, pos: [[t, player index, x, y, view degrees on the "
        "minimap or null, index into areas]], kills: [[t, killer index or -1, victim index, weapon, x, y]], plant {t, p, "
        "site, at: [x, y]}, defuse {t, p, at}, eco: per player [weapon, shields, loadout value, credits left], dmg: damage "
        "each player dealt that round}]}. x, y are 0-1000 on the minimap (the kills' x, y times 1000); t is seconds after "
        "the barriers dropped. Positions are exact only at those instants: the page draws the movement in between, it "
        "isn't recorded, unless the match's replay was read for movement (below). A replay's thrown items whose `who` "
        "is wrong (both teams on one agent) show up as places that player couldn't have reached from these positions.\n"
        "Snapshot `val_paths:<match id>` is everyone's exact movement, read from a saved replay: {hz: samples a second, "
        "t0: seconds after the barriers dropped of each round's first sample, agents: the players in val_tracks order, "
        "has: per player whether the replay could be matched to them (false: no movement for them), matched: how many "
        "were, areas: [callout names], rounds: [{n, s: sample count, d: packed positions and facing (only the match "
        "page reads these), routes: per player [[t, index into areas], ...]: where they stood when the barriers dropped, "
        "then each callout area they moved into and stayed in for at least 1.5 s, until they died (and again after a "
        "revive) or the round was decided}]}.")

    # ---------------- gaming PC ----------------

    def sync(self, game, sink):
        from . import api, evidence, replay, summary, tracks
        c = api.Client()
        static = content.load()
        mmr = c.get(f"/mmr/v1/players/{c.puuid}")
        updates = c.get(f"/mmr/v1/players/{c.puuid}/competitiveupdates?startIndex=0&endIndex=20&queue=competitive")
        rr_info = {m["MatchID"]: m for m in updates.get("Matches") or []}
        sink.snapshot(self.game_id, "val_rank", summary.rank(mmr, static))
        sink.snapshot(self.game_id, "val_career", summary.career(mmr, static))  # stored only when it changes
        known = sink.known_matches(self.game_id, min_v=summary.MATCH_VERSION)  # older summaries lack round data: refetch
        history = c.get(f"/match-history/v1/history/{c.puuid}?startIndex=0&endIndex=25").get("History") or []
        new = 0
        have = set(known)
        fresh = {}  # match details fetched below, reused for the round replays
        for h in history:
            mid = f"val:{h['MatchID']}"
            if mid in known:
                continue
            if new >= 10:  # stay well under rate limits; the rest come next sync
                break
            details = c.get(f"/match-details/v1/matches/{h['MatchID']}")
            try:  # the newest raw match, kept locally to check Riot's field names against
                with open(os.path.join(CACHE_DIR, "val_last_match.json"), "w", encoding="utf-8") as f:
                    json.dump(details, f)
            except OSError:
                pass
            names = c.names(p["subject"] for p in details.get("players") or [])
            s = summary.summarize(details, c.puuid, rr_info, static, names=names)
            if not s:
                continue
            evidence.add(s, details, c.puuid, static)
            if (s.get("video") or {}).get("status") == "pending":
                continue  # its recording is still being saved; the next sync picks the match up
            sink.match(mid, self.game_id, s["start"], s)
            have.add(mid)
            fresh[h["MatchID"]] = (details, names)
            new += 1
        msgs = [f"{new} new match{'es' if new != 1 else ''}"]
        try:
            msgs += [m for m in [tracks.sync(c, static, sink, self.game_id, history, have, fresh)] if m]
        except Exception as e:  # the round replay is an extra: never fail the match sync over it
            print(f"[valorant] round replay sync failed: {type(e).__name__}: {e}")
        try:
            msgs += replay.sync_saved(c, static, sink, have)
        except Exception as e:  # replays are an extra: never fail the match sync over one
            print(f"[valorant] replay sync failed: {type(e).__name__}: {e}")
        return "; ".join(msgs)

    def recording_state(self, game):
        from . import evidence
        return evidence.recording_state()

    def input_keys(self):
        from . import keybinds
        return keybinds.input_keys()

    # ---------------- server ----------------

    def modes(self, game):
        return panels.modes()

    def panel(self, game, mode=None):
        return panels.panels(mode)

    def routes(self):
        return {"/valmap/": content.minimap_path}

    def match_extra(self, match_id, data):
        mid = data.get("match_id")
        snap = db.latest_snapshot(self.game_id, f"val_tracks:{mid}") if mid else None
        if not snap:
            return None
        moves = db.latest_snapshot(self.game_id, f"val_paths:{mid}")
        return {"tracks": snap["data"], **({"paths": moves["data"]} if moves else {})}

    def coach_context(self, game):
        return coach.coach_context()

    def match_context(self, data):
        return coach.match_context(data, self.match_extra(None, data))


PLUGIN = Valorant()
