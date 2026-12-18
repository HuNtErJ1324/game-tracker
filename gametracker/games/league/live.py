"""What the game shows while you play (gaming PC), from League's Live Client Data API on 127.0.0.1:2999.

The game serves this local API to the player's own PC during a match. Every couple of seconds the recorder notes
your gold, health, level and skill points, when anyone dies and for how long, item changes and level-ups for all
ten players, and the game's own event feed (which says whether a dragon or Baron was stolen). The match history
the League client keeps has none of that: its timeline is a frame a minute plus kills, towers and epic monsters,
with no purchases or skill points. So build and skill order exist only for matches played while the tracker ran.
The log is kept per match in data/league_live and joined to the match when it syncs. Nothing here touches the
game's memory.
"""
import glob
import json
import os
import re
import subprocess
import threading
import time

import requests

from ... import net
from ...config import DATA_DIR

LIVE = "https://127.0.0.1:2999/liveclientdata"
DIR = os.path.join(DATA_DIR, "league_live")
STEP = 2            # seconds between samples during a match
SAVE_EVERY = 15     # seconds between writes of the log to disk
GONE_AFTER = 45     # seconds without an answer before a match counts as over
KEEP_DAYS = 30
VERSION = 1
LATE = 90           # a log whose first sample is later than this (game seconds) joined mid-match
ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def fetch(timeout=1.5):
    """allgamedata, or None when no match is running (or it is a spectated game or replay, which have no player)."""
    try:
        d = net.http.get(f"{LIVE}/allgamedata", verify=False, timeout=timeout).json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("activePlayer"), dict) or "error" in d["activePlayer"]:
        return None
    if (d.get("gameData") or {}).get("gameMode") == "TFT":
        return None
    return d


def watching(pids, install_dir=None):
    """Whether the running game (`pids`) shows a replay or a spectated match instead of one you play: True, False, or
    None when it can't tell yet. The game's command line says: a replay's names its .rofl file, a spectated game's
    starts with "spectator", your own match's has your player id and the game server's address. When Windows won't
    show it, the game logs it as it starts (Logs/GameLogs). Failing both, the live API has no player in those."""
    import psutil
    for pid in pids:
        try:
            proc = psutil.Process(pid)
            started = proc.create_time()
        except psutil.Error:
            continue
        try:
            line = subprocess.list2cmdline(proc.cmdline())
        except psutil.Error:
            line = None
        verdict = _watch_verdict(line)
        if verdict is None:
            verdict = _watch_verdict(_logged_command(install_dir, started))
        if verdict is not None:
            return verdict
    return _live_watching()


def _watch_verdict(line):
    if not line:
        return None
    low = line.lower()
    if ".rofl" in low or re.search(r'(^|["\s])spectator\s', low):
        return True
    if "-playerid=" in low or re.search(r'(^|["\s])\d{1,3}(\.\d{1,3}){3} \d+ ', line):
        return False
    return None


def _logged_command(install_dir, started):
    """The command line the game wrote to its log as it started: Logs/GameLogs/<local start time>/*_r3dlog.txt."""
    root = os.path.join(install_dir or r"C:\Riot Games\League of Legends", "Logs", "GameLogs")
    try:
        names = os.listdir(root)
    except OSError:
        return None
    best = None
    for name in names:
        try:
            gap = abs(time.mktime(time.strptime(name[:19], "%Y-%m-%dT%H-%M-%S")) - started)
        except (ValueError, OverflowError):
            continue
        if gap <= 60 and (best is None or gap < best[0]):
            best = (gap, name)
    for path in glob.glob(os.path.join(root, best[1], "*_r3dlog.txt")) if best else ():
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                m = re.search(r"Command Line:(.*)", f.read(16384))
        except OSError:
            continue
        if m:
            return m.group(1)
    return None


def _live_watching():
    try:
        d = net.http.get(f"{LIVE}/allgamedata", verify=False, timeout=1).json()
    except (requests.RequestException, ValueError):
        return None
    a = d.get("activePlayer") if isinstance(d, dict) else None
    if not isinstance(a, dict) or not a:
        return None
    return "error" in a  # "Spectator mode doesn't currently support this feature"


def _name(p):
    return p.get("riotId") or p.get("summonerName") or p.get("riotIdGameName") or ""


def me_in(d):
    a = d.get("activePlayer") or {}
    ids = {a.get("riotId"), a.get("summonerName"), a.get("riotIdGameName")} - {None, ""}
    return next((p for p in d.get("allPlayers") or [] if ids & {p.get("riotId"), p.get("summonerName"),
                                                                p.get("riotIdGameName")}), None)


def card(d):
    """The Now Playing card: {"headline", "details"}."""
    me = me_in(d) if d else None
    if not me:
        return None
    s, t = me.get("scores") or {}, int((d.get("gameData") or {}).get("gameTime") or 0)
    cs = s.get("creepScore", 0)
    gold = int((d.get("activePlayer") or {}).get("currentGold") or 0)
    return {"headline": f"{me.get('championName')} · {s.get('kills', 0)}/{s.get('deaths', 0)}/{s.get('assists', 0)}",
            "details": [f"{cs} CS ({cs / max(1, t / 60):.1f}/min)" if t >= 60 else f"{cs} CS", f"{gold:,} gold",
                        f"Level {me.get('level')}", f"{t // 60}:{t % 60:02d}",
                        (d.get("gameData") or {}).get("gameMode", "").title()]}


class Recorder:
    """Samples the live API in its own thread while a match runs."""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._install_dir = None
        self.last = None  # the newest allgamedata

    def ensure(self, install_dir):
        """Called while League runs: start sampling if it isn't already."""
        with self._lock:
            self._install_dir = install_dir
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, daemon=True, name="league-live")
            self._thread.start()

    def _run(self):
        log, last_ok, last_save, idle_since = None, 0, 0, time.time()
        while True:
            d = fetch()
            now = time.time()
            if d:
                self.last, last_ok = d, now
                t = float((d.get("gameData") or {}).get("gameTime") or 0)
                if log and t + 30 < log["end"]:
                    _save(log)  # the clock went back: a new match started
                    log = None
                if not log:
                    log = _new_log(d, now)
                _sample(log, d, now)
                if not log.get("game_id") and now - log.get("_asked", 0) > 20:
                    log["_asked"] = now
                    self._game_id(log)
                if now - last_save > SAVE_EVERY:
                    _save(log)
                    last_save = now
                time.sleep(STEP)
                continue
            self.last = None
            if log and now - last_ok > GONE_AFTER:
                _save(log)
                _prune()
                log = None
            if not log and now - max(last_ok, idle_since) > 300:
                return  # League closed or idle in the client: the next live() call starts a new thread
            time.sleep(5)

    def _game_id(self, log):
        from .lcu import Client
        try:
            phase, gid, queue, roles = Client(self._install_dir).current_game()
        except net.Unavailable:
            return
        if gid and phase in ("InProgress", "Reconnect", "WaitingForStats", "PreEndOfGame", "EndOfGame"):
            log["game_id"], log["queue_id"] = gid, queue
            log["roles"] = roles  # what everyone queued as or was assigned in champion select, by puuid


def _new_log(d, now):
    gd = d.get("gameData") or {}
    me = me_in(d) or {}
    return {"v": VERSION, "game_id": None, "queue_id": None, "wall_start": round(now - float(gd.get("gameTime") or 0)),
            "mode": gd.get("gameMode"), "map": gd.get("mapNumber"), "me": _name(me), "champion": me.get("championName"),
            "champion_id": _raw_champion(me), "team": me.get("team"), "players": [], "samples": [], "skills": [],
            "deaths": {}, "items": {}, "levels": {}, "events": [], "end": 0, "result": None, "roles": {},
            # game time of the first sample: when it's late, what was already bought or levelled is a baseline
            "joined": round(float(gd.get("gameTime") or 0), 1), "skills_base": {}}


def _raw_champion(p):
    """Data Dragon's id for a player's champion ("MonkeyKing" for Wukong), from the untranslated name."""
    raw = p.get("rawChampionName") or ""
    return raw.rsplit("_", 1)[-1] if raw.startswith("game_character_displayname_") else None


def _sample(log, d, now):
    gd, a = d.get("gameData") or {}, d.get("activePlayer") or {}
    t = round(float(gd.get("gameTime") or 0), 1)
    log["end"] = t
    stats = a.get("championStats") or {}
    # [t, gold, health, max health, level]
    log["samples"].append([t, int(a.get("currentGold") or 0), round(stats.get("currentHealth") or 0),
                           round(stats.get("maxHealth") or 0), a.get("level")])
    players = d.get("allPlayers") or []
    if len(log["players"]) != len(players):
        log["players"] = [{"name": _name(p), "champion": p.get("championName"), "champion_id": _raw_champion(p),
                           "team": p.get("team"), "position": p.get("position") if p.get("position") in ROLES else None}
                          for p in players]
    abilities = a.get("abilities") or {}
    first = len(log["samples"]) == 1
    for key in ("Q", "W", "E", "R"):
        lv = (abilities.get(key) or {}).get("abilityLevel") or 0
        if first and log["joined"] > LATE:
            log["skills_base"][key] = lv  # points spent before the recorder started: when is unknown
            continue
        had = log["skills_base"].get(key, 0) + sum(1 for s in log["skills"] if s[1] == key)
        for n in range(had + 1, lv + 1):  # a point (or several, between samples) went into this ability
            log["skills"].append([t, key, n])
    for p in players:
        n = _name(p)
        deaths = log["deaths"].setdefault(n, [])
        if p.get("isDead") and not (deaths and deaths[-1][2] is None):
            deaths.append([t, round(float(p.get("respawnTimer") or 0), 1), None])  # [died, respawn timer, back]
        elif not p.get("isDead") and deaths and deaths[-1][2] is None:
            deaths[-1][2] = t
        items = sorted(i.get("itemID") for i in p.get("items") or [] if i.get("itemID"))
        hist = log["items"].setdefault(n, [])
        if not hist or hist[-1][1] != items:
            hist.append([t, items])
        lv = log["levels"].setdefault(n, [])
        if not lv or lv[-1][1] != p.get("level"):
            lv.append([t, p.get("level")])
    events = (d.get("events") or {}).get("Events") or []
    if len(events) >= len(log["events"]):
        log["events"] = events
    end = next((e for e in events if e.get("EventName") == "GameEnd"), None)
    if end:
        log["result"] = end.get("Result")


def _path(log):
    key = str(log["game_id"]) if log.get("game_id") else f"t{log['wall_start']}"
    return os.path.join(DIR, f"{key}.json")


def _save(log):
    os.makedirs(DIR, exist_ok=True)
    path = _path(log)
    if log.get("game_id"):  # a log saved before the game id was known
        old = os.path.join(DIR, f"t{log['wall_start']}.json")
        if os.path.exists(old):
            os.remove(old)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in log.items() if not k.startswith("_")}, f, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def _prune():
    cutoff = time.time() - KEEP_DAYS * 86400
    for path in glob.glob(os.path.join(DIR, "*.json")):
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def find(game_id, start, champion):
    """The live log of one match: by its game id, or failing that by champion ({id, name} from Data Dragon) and start
    time. None if there's none (the tracker wasn't running, or the match was played on another PC)."""
    try:
        with open(os.path.join(DIR, f"{game_id}.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    best = None
    for path in glob.glob(os.path.join(DIR, "t*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                log = json.load(f)
        except (OSError, ValueError):
            continue
        # the game clock starts after the loading screen, a minute or two after the match was created
        gap = log.get("wall_start", 0) - (start or 0)
        same = log.get("champion_id") == champion.get("id") or log.get("champion") == champion.get("name")
        if same and -60 < gap < 600 and (best is None or abs(gap) < best[0]):
            best = (abs(gap), log)
    return best[1] if best else None
