"""Deadlock: every match in full, a top-down replay of it, and what its replay file adds.

    common.py   ids, queue names, map coordinates
    api.py      where match data comes from: deadlock-api.com and Steam's HTTP cache (gaming PC)
    content.py  names and icons of heroes, items and ranks; the map
    summary.py  Valve's post-match record -> the stored match and everyone's movement
    replay.py   a replay file -> damage and ability use around your deaths and the fights (gaming PC)
    panels.py   dashboard panels (server)
    coach.py    text for the coach (server)
"""
import json
import os
import threading
import time

from ... import db, net
from ...config import DATA_DIR
from ..providers.steam import SteamGame, active_account
from . import coach, common, panels

PER_SYNC = 5            # new matches fetched per sync: stays far under deadlock-api's limits
META_TRIES = 40         # syncs a match's record is asked for before giving up on it
REPLAYS_PER_SYNC = 2    # replay files read per sync (each is a few hundred megabytes to download)
REPLAY_DAYS = 14        # Valve drops replays after a few weeks: older matches aren't tried
REPLAY_TRIES = 6


class Deadlock(SteamGame):
    appid = common.APPID
    key = "deadlock"
    title = name = "Deadlock"
    competitive = True
    sync_delays = (60, 600, 1800)  # deadlock-api needs a while to pick a finished match up
    sync_while_playing = True
    kept_match_fields = ("replay",)
    match_view = "deadlock"
    data_notes = (
        "Deadlock matches (game `steam:1422450`, ids `dl:<match id>`, from Valve's post-match record) have queue, won, "
        "hero, lane (by colour), K/D/A, souls (net worth), spm (souls per minute), last_hits, denies, level, "
        "player_damage, obj_damage, healing, taken, accuracy; `build` (items in purchase order: t seconds, name, tier, "
        "slot weapon|vitality|spirit, cost, sold), `abilities` (points spent: t, name, n), `timeline` (every 3 min: "
        "your souls/kills/deaths/damage and both teams' souls), `deaths_at` (t, by, where, allies and enemies nearby "
        "2 s before, respawn seconds, fight index or null, x/y 0..1 on the minimap), `kills_at`, `fights` (3+ deaths "
        "close together: t0, t1, where, ally_deaths, enemy_deaths, you{kills, died, there}), `objectives` (t, name, "
        "lane, lost = it was your team's), `mid_boss`, and `scoreboard` (all 12 players with final items). A match "
        "whose replay file was read also has `replay`: `casts` (abilities and active items you used, with counts), "
        "`sources` (what your hero damage came from), `dealt`/`taken` (hero damage by opponent), `deaths` (keyed by the "
        "death's t: who damaged you in the 10 s before, what you dealt and cast) and `fights` (keyed by index: your "
        "damage dealt/taken, each team's damage, your casts). Snapshot kinds: `dl_rank`, and `dl_tracks:<match id>` "
        "(packed movement of all players for the match page: not useful to read).")

    def __init__(self):
        self._lock = threading.Lock()
        self._state = None
        self._replays_running = False

    # ---------------- gaming PC ----------------

    def _load_state(self):
        if self._state is None:
            try:
                with open(os.path.join(DATA_DIR, "deadlock.json"), encoding="utf-8") as f:
                    self._state = json.load(f)
            except (OSError, ValueError):
                self._state = {}
            for key in ("salts", "replays"):  # {match id: ...}; "not_mine": matches opened in the game but not played
                self._state.setdefault(key, {})
            self._state.setdefault("not_mine", [])
        return self._state

    def _save_state(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = os.path.join(DATA_DIR, "deadlock.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._state, f)
        os.replace(tmp, os.path.join(DATA_DIR, "deadlock.json"))

    def sync(self, game, sink):
        from . import api, content, summary
        _, account = active_account()
        if not account:
            raise net.Unavailable("Sign in to Steam so the tracker knows which Deadlock account is yours.")
        static = content.load()
        with self._lock:
            state = self._load_state()
            scanned = time.time()
            since = state.get("cache_scanned", 0) if state.get("cache_scan") == api.CACHE_SCAN else 0
            for mid, found in api.cached_matches(since).items():
                state["salts"].setdefault(str(mid), {}).update(found)
            state["cache_scanned"] = scanned - 120  # files still being written then are read again next time
            state["cache_scan"] = api.CACHE_SCAN
            candidates = {int(m) for m in state["salts"]} - set(state["not_mine"])
        try:
            history = api.match_history(account)
        except api.NotReady:
            history = []
        candidates |= {h["match_id"] for h in history[:40]}
        known = set(sink.known_matches(self.game_id, min_v=common.MATCH_VERSION))
        new, waiting, fresh = 0, 0, {}
        for mid in sorted(candidates, reverse=True):
            if common.match_id(mid) in known:
                continue
            if new >= PER_SYNC:
                break
            tries = state.setdefault("meta_tries", {})
            if tries.get(str(mid), 0) >= META_TRIES:
                continue  # deadlock-api never got this one
            try:
                meta = api.metadata(mid)
            except api.NotReady:
                tries[str(mid)] = tries.get(str(mid), 0) + 1
                waiting += 1
                continue
            if meta.get("match_id") != mid:
                continue
            got = summary.summarize(meta, account, static, api.names(p.get("account_id") for p in meta.get("players") or []))
            if not got:
                with self._lock:
                    state["not_mine"].append(mid)  # a match you watched, or another account's
                continue
            match, tracks = got
            sink.snapshot(self.game_id, f"dl_tracks:{mid}", tracks)
            sink.match(common.match_id(mid), self.game_id, match["start"], match)
            fresh[mid] = match
            with self._lock:
                state["replays"].setdefault(str(mid), {"start": match["start"], "tries": 0})
            new += 1
        try:
            r = api.rank(account)
            if r.get("badge"):
                name, icon = content.badge(static, r["badge"])
                sink.snapshot(self.game_id, "dl_rank", {"badge": r["badge"], "name": name, "icon": icon})
        except net.Unavailable:
            pass
        with self._lock:
            self._save_state()
        msgs = [f"{new} new match{'es' if new != 1 else ''}"]
        if waiting:
            msgs.append(f"{waiting} not on deadlock-api yet")
        if not new and not known and not waiting:
            msgs = ["no matches found yet: deadlock-api has none for this account. Open a match in Deadlock "
                    "(Profile > Match History) and it is picked up from Steam's cache"]
        msgs += self._queue_replays(sink, account, static, fresh)
        return "; ".join(msgs)

    def _queue_replays(self, sink, account, static, fresh):
        """Read the replay files of recent matches in the background (a download can take minutes)."""
        if not sink.can_patch:
            return []
        try:
            import boon  # noqa: F401
        except ImportError:
            return ["replays waiting: boon-deadlock isn't installed yet (restart the tracker)"]
        with self._lock:
            cutoff = time.time() - REPLAY_DAYS * 86400
            todo = [int(mid) for mid, r in self._load_state()["replays"].items()
                    if not r.get("status") and r.get("tries", 0) < REPLAY_TRIES and (r.get("start") or 0) > cutoff]
            if not todo or self._replays_running:
                return []
            self._replays_running = True
        jobs = sorted(todo, reverse=True)[:REPLAYS_PER_SYNC]
        threading.Thread(target=self._read_replays, args=(sink, account, static, jobs, fresh), daemon=True,
                         name="deadlock-replays").start()
        return [f"reading {len(jobs)} replay{'s' if len(jobs) != 1 else ''}"]

    def _read_replays(self, sink, account, static, jobs, fresh):
        from . import api, replay, summary
        try:
            for mid in jobs:
                status, temp = None, None
                try:
                    match = fresh.get(mid)
                    if not match:  # summarized by an earlier run: build it again
                        match = (summary.summarize(api.metadata(mid), account, static) or (None,))[0]
                    if not match:
                        status = "none"
                        continue
                    path = replay.local(mid)
                    if not path:
                        with self._lock:
                            s = dict(self._state["salts"].get(str(mid)) or {})
                        if s.get("dem") and s.get("cluster"):
                            address = replay.url(mid, s["cluster"], s["dem"])
                        else:
                            got = api.salts(mid)
                            address = got.get("demo_url") or (got.get("replay_salt") and got.get("cluster_id") and
                                                              replay.url(mid, got["cluster_id"], got["replay_salt"]))
                        if not address:
                            raise api.NotReady("no replay salt yet")
                        path = temp = replay.fetch(address, os.path.join(DATA_DIR, "deadlock_replays"), mid)
                    sink.patch(common.match_id(mid), self.game_id, {"replay": replay.read(path, match, static)})
                    status = "done"
                    print(f"[deadlock] read the replay of match {mid}")
                except replay.NoReplay:
                    status = "none"
                except net.Unavailable:
                    pass  # not available yet: counted as a try below
                except Exception as e:
                    print(f"[deadlock] couldn't read the replay of match {mid}: {type(e).__name__}: {e}")
                finally:
                    if temp:
                        replay._remove(temp)
                    with self._lock:
                        r = self._state["replays"].setdefault(str(mid), {})
                        r["tries"] = r.get("tries", 0) + 1
                        if status:
                            r["status"] = status
                        self._save_state()
        finally:
            self._replays_running = False

    # ---------------- server ----------------

    def modes(self, game):
        return panels.modes()

    def panel(self, game, mode=None):
        return panels.panels(mode)

    def match_extra(self, match_id, data):
        snap = db.latest_snapshot(self.game_id, f"dl_tracks:{data.get('match_id')}")
        return {"tracks": snap["data"]} if snap else None

    def coach_context(self, game):
        return coach.coach_context()

    def match_context(self, data):
        return coach.match_context(data)


PLUGIN = Deadlock()
