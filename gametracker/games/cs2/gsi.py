"""Live per-round tracking through Valve's official Game State Integration (GSI), on the gaming PC.

CS2 POSTs its game state to a local URL listed in a cfg file in csgo/cfg. This installs that file once (CS2 reads it
at launch) and listens on 127.0.0.1. GSI shows your money, equipment value, round kills/headshots/damage, health,
side, round results and score, but never player positions.
"""
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .common import MODES, cfg_dir, map_name

GSI_PORT = 3727
GSI_CFG = "gamestate_integration_gametracker.cfg"


REASONS = {"elimination": "eliminated", "bomb": "bomb exploded", "defuse": "bomb defused", "time": "time ran out",
           "surrender": "surrender"}


def buy_of(equip):
    if equip is None:
        return None
    return "eco" if equip < 1500 else "half" if equip < 3700 else "full"


class GsiCollector:
    """Turns the stream of GSI updates into per-round records and finished matches."""

    def __init__(self, token, on_death=None):
        self.token = token
        self.on_death = on_death  # called with (match id, round index, time, mode) the moment you die
        self.deaths = []  # (match id, round index, time, mode) seen in the current update
        self.lock = threading.Lock()
        self.match = None
        self.finished = []  # matches waiting to be sent to the server
        self.last_seen = 0
        self.last_map_seen = 0  # GSI keeps heartbeating in menus; this is when we were last in a map
        self.live = None

    # --- per update ---
    def handle(self, data):
        if (data.get("auth") or {}).get("token") != self.token:
            return
        with self.lock:
            self.last_seen = time.time()
            self.deaths = []
            self._update(data)
            deaths = self.deaths
        for d in deaths:  # outside the lock: video capture saves an Instant Replay right away
            if self.on_death:
                try:
                    self.on_death(*d)
                except Exception as e:
                    print(f"[cs2] death hook error: {e}")

    def _check_death(self, m, mp, pl, own, phase):
        """You died: your health hit 0, or GSI switched to the player you're now spectating mid-round."""
        alive = m.get("alive")
        if own:
            health = (pl.get("state") or {}).get("health")
            if health is None:
                return
            m["alive"] = health > 0
            if not (health == 0 and alive and phase in ("live", "over")):
                return
        elif not (alive and phase == "live" and pl.get("steamid")):
            return
        m["alive"] = False
        n = mp.get("round") if isinstance(mp.get("round"), int) else len(m["rounds"])
        if m.get("died_round") != n:
            m["died_round"] = n
            self.deaths.append((f"cs2:{int(m['started'])}", n, time.time(), m.get("mode")))

    def _new_match(self, data, mp):
        self.match = {"started": time.time(), "map": mp.get("name"), "mode": mp.get("mode"), "rounds": [],
                      "own": {}, "phase": None, "start_state": {}, "round_wins_seen": set(),
                      "steamid": (data.get("provider") or {}).get("steamid")}

    def _update(self, data):
        mp, rnd, pl = data.get("map") or {}, data.get("round") or {}, data.get("player") or {}
        me = (data.get("provider") or {}).get("steamid")
        if not mp:
            self.live = None
            return
        self.last_map_seen = time.time()
        if mp.get("phase") == "warmup" or self.match is None or self.match["map"] != mp.get("name"):
            if self.match and self.match["rounds"] and self.match["map"] != mp.get("name"):
                self._finish(partial=True)
            self._new_match(data, mp)
        m = self.match
        m["mode"] = mp.get("mode") or m["mode"]
        own = pl.get("steamid") == me  # when you're dead GSI shows the player you spectate
        st, ms = pl.get("state") or {}, pl.get("match_stats") or {}
        if own:
            m["own"] = {"team": pl.get("team"), "state": st, "match_stats": ms, "name": pl.get("name")}
            m["team"] = pl.get("team") or m.get("team")
        phase = rnd.get("phase")
        if mp.get("phase") == "live":
            self._check_death(m, mp, pl, own, phase)
        if phase == "live" and m["phase"] != "live" and own:
            m["start_state"] = {"money": st.get("money"), "equip": st.get("equip_value"), "team": pl.get("team")}
        if phase == "over" and m["phase"] != "over":
            self._close_round(data, mp, rnd)
        m["phase"] = phase
        m["score"] = {"ct": (mp.get("team_ct") or {}).get("score"), "t": (mp.get("team_t") or {}).get("score")}
        o = m["own"]
        side = (o.get("team") or "").lower()
        mine, theirs = (m["score"]["ct"], m["score"]["t"]) if side == "ct" else (m["score"]["t"], m["score"]["ct"])
        mst = o.get("match_stats") or {}
        self.live = {"headline": f"{map_name(m['map'])} {mine if mine is not None else '?'}–{theirs if theirs is not None else '?'}",
                     "details": [f"{mst.get('kills', 0)}/{mst.get('deaths', 0)}/{mst.get('assists', 0)}",
                                 f"${(o.get('state') or {}).get('money', 0):,}", MODES.get(m["mode"], (m["mode"] or "").title())]}
        if mp.get("phase") == "gameover":
            self._finish(partial=False)

    def _close_round(self, data, mp, rnd):
        m = self.match
        wins = mp.get("round_wins") or {}
        new_keys = [k for k in wins if k not in m["round_wins_seen"]]
        num = max((int(k) for k in new_keys), default=len(m["rounds"]) + 1)
        m["round_wins_seen"].update(wins)
        reason = wins.get(str(num), "")
        o, start = m["own"], m["start_state"]
        st = o.get("state") or {}
        side = (start.get("team") or o.get("team") or "").lower()
        win_team = (rnd.get("win_team") or reason.split("_win")[0]).lower()
        m["rounds"].append({
            "n": num - 1, "side": side or None, "won": bool(side) and win_team == side,
            "end": REASONS.get(reason.split("_win_")[-1], reason.replace("_", " ") or None),
            "bomb": rnd.get("bomb"),
            "money": start.get("money"), "loadout": start.get("equip"),
            # MR12: rounds 1 and 13 are pistol rounds in Competitive and Premier
            "buy": "pistol" if m["mode"] in ("competitive", "premier") and num in (1, 13) else buy_of(start.get("equip")),
            "kills": st.get("round_kills", 0), "hs": st.get("round_killhs", 0), "damage": st.get("round_totaldmg", 0),
            "survived": (st.get("health") or 0) > 0,
        })
        m["start_state"] = {}

    def _finish(self, partial):
        m, self.match = self.match, None
        if not m or not m["rounds"]:
            return
        o = m["own"]
        side = (o.get("team") or "").lower()
        sc = m.get("score") or {}
        mine, theirs = (sc.get("ct"), sc.get("t")) if side == "ct" else (sc.get("t"), sc.get("ct"))
        ms = o.get("match_stats") or {}
        rounds = m["rounds"]
        n = len(rounds)
        kills = sum(r["kills"] for r in rounds)
        summary = {
            "v": 1, "source": "gsi", "partial": partial, "start": m["started"],
            "length_sec": time.time() - m["started"], "map": map_name(m["map"]), "map_raw": m["map"],
            "queue": MODES.get(m["mode"], (m["mode"] or "?").title()),
            "rounds_won": mine, "rounds_lost": theirs,
            "won": None if partial or mine is None or theirs is None or mine == theirs else mine > theirs,
            "kills": ms.get("kills", kills), "deaths": ms.get("deaths", sum(not r["survived"] for r in rounds)),
            "assists": ms.get("assists", 0), "mvps": ms.get("mvps", 0), "score": ms.get("score"),
            "adr": round(sum(r["damage"] for r in rounds) / max(1, n)),
            "hs_pct": round(100 * sum(r["hs"] for r in rounds) / kills, 1) if kills else None,
            "rounds": rounds,
        }
        self.finished.append(summary)

    def flush_stale(self, idle=60):
        """Left the match (or closed CS2) before it ended: keep what we have as a partial match."""
        with self.lock:
            if self.match and self.match["rounds"] and time.time() - self.last_map_seen > idle:
                self._finish(partial=True)

    def take(self):
        with self.lock:
            out, self.finished = self.finished, []
            return out


collector = None  # the running collector, once `start` has been called


def start(data_dir, on_death=None):
    """Install the GSI cfg (once) and start listening. Returns a status string."""
    global collector
    if collector:
        return "running"
    folder = cfg_dir()
    if not folder:
        return "CS2 not installed"
    token_path = os.path.join(data_dir, "cs2_gsi_token")
    try:
        with open(token_path, encoding="utf-8") as f:
            token = f.read().strip()
    except OSError:
        token = secrets.token_hex(16)
        os.makedirs(data_dir, exist_ok=True)
        with open(token_path, "w", encoding="utf-8") as f:
            f.write(token)
    cfg = os.path.join(folder, GSI_CFG)
    body = (f'"GameTracker"\n{{\n "uri" "http://127.0.0.1:{GSI_PORT}/cs2"\n "timeout" "5.0"\n "buffer" "0.1"\n'
            f' "throttle" "0.5"\n "heartbeat" "30.0"\n "auth" {{ "token" "{token}" }}\n "data"\n {{\n'
            '  "provider" "1"\n  "map" "1"\n  "round" "1"\n  "player_id" "1"\n  "player_state" "1"\n'
            '  "player_match_stats" "1"\n  "map_round_wins" "1"\n }\n}\n')
    try:
        current = open(cfg, encoding="utf-8").read() if os.path.exists(cfg) else None
    except OSError:
        current = None
    installed = False
    if current != body:
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(body)
        installed = True
    listener = GsiCollector(token, on_death)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                listener.handle(json.loads(self.rfile.read(n) or b"{}"))
            except Exception as e:
                print(f"[cs2] GSI update error: {e}")
            self.send_response(200)
            self.end_headers()

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", GSI_PORT), Handler)
    except OSError as e:
        return f"GSI port {GSI_PORT} busy: {e}"
    threading.Thread(target=srv.serve_forever, daemon=True, name="cs2-gsi").start()
    collector = listener
    return "installed cfg (restart CS2 once)" if installed else "listening"
