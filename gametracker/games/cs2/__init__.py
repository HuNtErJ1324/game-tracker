"""Counter-Strike 2: lifetime stats from Steam, live per-round tracking, and downloaded demos.

    common.py   ids, mode and map names, the cfg folder
    gsi.py      live tracking through Valve's Game State Integration (gaming PC)
    demo.py     a downloaded demo (.dem) -> a match record with positions (gaming PC)
    tracks.py   a demo's movement, grenades and bomb -> the round replay on the match page (gaming PC)
    matches.py  the two kinds of stored match, and merging a demo with its live-tracked copy
    radar.py    radar images for the map views (server)
    panels.py   dashboard panels (server)
    coach.py    text for the coach (server)
"""
import os

from ... import capture, db
from ...config import DATA_DIR
from ..providers.steam import SteamGame, active_account
from . import coach, common, matches, panels, radar

REPLAY_MODES = {"competitive", "premier", "scrimcomp2v2", "casual"}  # modes whose deaths get video evidence
GSI_LAG = 0.3  # GSI reports a death up to ~0.6 s late (throttle + buffer in its cfg)
# HUD regions for video frames, in units of the frame height (see capture.py). Not yet checked against a recording.
HUD = {"minimap": ("left", 0.0, 0.0, 0.34, 0.34), "feed": ("right", 0.52, 0.06, 0.52, 0.22)}


class CS2(SteamGame):
    appid = common.APPID
    key = "cs2"
    title = name = "Counter-Strike 2"
    competitive = True
    sync_delays = (10, 120)
    sync_while_playing = True
    reads_inputs = True
    death_reviews = True
    kept_match_fields = ("video",)
    match_view = "cs2"
    data_notes = (
        "Snapshot kind `cs2_lifetime` (Steam's lifetime CS2 stats: total_kills, total_kills_<weapon>, "
        "total_rounds_map_<map>, last_match_*, ...).\n"
        "CS2 matches (game `steam:730`, from Game State Integration) have map, queue, score, K/D/A, adr, hs_pct, mvps "
        "and `rounds` (side ct/t, won, end, buy, money, loadout, kills, hs, damage, survived). CS2 matches with "
        "`source: \"demo\"` (ids `cs2demo:...`) come from downloaded demos and have positions like VALORANT: "
        "rounds[].kills/death with x, y (0..1 on the radar) and `area` (callout), `utility` (smoke/flash/he/molotov "
        "landing spots), `feed`, team/enemy loadouts, plus a full `scoreboard`. Snapshot kind "
        "`cs2_tracks:<match id>` is a demo's packed movement for the match page's round replay: not useful to read.")

    # ---------------- gaming PC ----------------

    def start(self):
        from . import gsi
        return "live tracking: " + gsi.start(DATA_DIR, on_death=self._died)

    def _died(self, match_id, round_n, t, mode):
        """GSI just showed your death: with video evidence on, save the Instant Replay that covers it."""
        cap = capture.active()
        if cap and mode in REPLAY_MODES:
            cap.save_death_replay(self.game_id, match_id, round_n, t - GSI_LAG, hud=HUD, label="CS2")

    def sync(self, game, sink):
        from . import gsi
        msgs = []
        if gsi.collector:
            gsi.collector.flush_stale()
            done = gsi.collector.take()
            for m in done:
                sink.match(f"cs2:{int(m['start'])}", self.game_id, m["start"], m)
            msgs.append(f"{len(done)} new match{'es' if len(done) != 1 else ''} from live tracking")
        msgs += self._sync_demos(sink)
        stats = self.named_stats()
        if stats:
            sink.snapshot(self.game_id, "cs2_lifetime", stats)
            msgs.append(f"{stats.get('total_kills', 0):,} lifetime kills")
        return "; ".join(msgs) or "no CS2 stats on this PC yet"

    def _sync_demos(self, sink):
        from . import demo
        state = os.path.join(DATA_DIR, "cs2_demos.json")
        paths, done = demo.pending(state)
        if not paths:
            return []
        try:
            import demoparser2  # noqa: F401
        except ImportError:
            return [f"{len(paths)} demo(s) waiting: demoparser2 isn't installed yet (restart the tracker)"]
        sid64, _ = active_account()
        if not sid64:
            return [f"{len(paths)} demo(s) waiting: sign in to Steam so the tracker knows which player is you"]
        maps = demo.map_data()
        stored = sink.known_matches(self.game_id, min_v=demo.MATCH_VERSION)
        ok, bad = [], []
        for path in paths:
            mid = demo.demo_id(path)
            try:
                m, moves = demo.parse(path, sid64, maps)
                if mid not in stored:  # read again for its movement: the stored match keeps what was merged into it
                    sink.match(mid, self.game_id, m["start"], m)
                if moves:
                    sink.snapshot(self.game_id, f"cs2_tracks:{mid}", moves)
                ok.append(mid)
            except demo.NotInDemo:
                bad.append(mid)  # someone else's match (or another Steam account's)
            except Exception as e:
                print(f"[cs2] couldn't read demo {os.path.basename(path)}: {type(e).__name__}: {e}")
                bad.append(mid)  # don't retry a broken demo forever
        demo.mark_done(state, done, ok + bad)
        return [f"{len(ok)} demo{'s' if len(ok) != 1 else ''} read" + (f", {len(bad)} unreadable" if bad else "")]

    def live(self, game):
        from . import gsi
        return gsi.collector.live if gsi.collector else None

    # ---------------- server ----------------

    def server_start(self):
        radar.ensure_async()

    def routes(self):
        return {"/radar/": radar.path_for}

    def modes(self, game):
        return panels.modes()

    def panel(self, game, mode=None):
        return panels.panels(mode)

    def match_extra(self, match_id, data):
        snap = db.latest_snapshot(self.game_id, f"cs2_tracks:{match_id}") if data.get("source") == "demo" else None
        return {"tracks": snap["data"]} if snap else None

    def coach_context(self, game):
        return coach.coach_context()

    def match_context(self, data):
        return coach.match_context(data)

    def matches_ingested(self, ingested):
        matches.merge_demo_matches()  # a parsed demo replaces the live-tracked copy (and finds its video frames)


PLUGIN = CS2()
