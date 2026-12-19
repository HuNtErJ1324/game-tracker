"""Demo mode: made-up games, play sessions and matches in a throwaway data folder, with the dashboard on top.

    gametracker demo

The data goes to a new temp folder (deleted when the demo stops), or to GAMETRACKER_DATA when that is set and is
empty or an earlier demo's folder (empty folders, and the coach container's own home and workspace, don't count:
with Docker they're there from the start, see datadir.demo_may_fill); any other folder is refused, so a real library
is never touched. Starting over in an earlier demo's folder leaves the coach's folders alone. Only the server
runs: no agent, no scan of this PC, and nothing in the server process can reach the internet (net.go_offline). The
browser still loads cover art, icons and VALORANT minimaps from the stores', Riot's, Blizzard's, valorant-api.com's
and deadlock-api.com's public image servers. Every playtime, match, player name, review, tip and coach answer is
invented. API keys in the environment are ignored, so the coach and tips say they aren't set up.

Everything is written through db.py (and improve.py's and tips.py's tables), and League and Deadlock matches go
through their plugins' own summarizers, so the demo stays in step with the real schema.

    common.py    the made-up player, the random source, shared helpers
    valorant.py  matches with round replays, rank and career
    cs2.py       Game State Integration matches, demo-file matches with round replays, a made-up map's radar
    league.py    matches (champion, items, runes, timeline, replay), rank, mastery, OP.GG-style builds
    deadlock.py  matches with their replay, rank
    overwatch.py a career profile synced around each session: role ranks, heroes, rank history
    coach.py     the improvement loop, death reviews, coach conversations and tips
"""
import os
import shutil
import sys
import tempfile
import time

from .. import datadir
from .common import CS2, DL, ER, LOL, R, VAL, day_start, uid

PORT = 8788  # not 8787, so the demo can run next to a real tracker
MARKER = datadir.DEMO_MARKER

STEAM_ART = "https://cdn.akamai.steamstatic.com/steam/apps/{}/"
STEAM = r"C:\Program Files (x86)\Steam\steamapps\common"
# id, source, name, install folder, Steam's own playtime before tracking (hours), Steam's last played (days ago)
LIBRARY = [
    (VAL, "riot", "VALORANT", r"C:\Riot Games\VALORANT\live", 0, None),
    (LOL, "riot", "League of Legends", r"C:\Riot Games\League of Legends", 0, None),
    (CS2, "steam", "Counter-Strike 2", STEAM + r"\Counter-Strike Global Offensive", 642, None),
    (DL, "steam", "Deadlock", STEAM + r"\Deadlock", 58, None),
    (ER, "steam", "ELDEN RING", STEAM + r"\ELDEN RING", 71, None),
    ("steam:1145350", "steam", "Hades II", STEAM + r"\Hades II", 9, None),
    ("steam:1086940", "steam", "Baldur's Gate 3", STEAM + r"\Baldurs Gate 3", 118, None),
    ("steam:413150", "steam", "Stardew Valley", STEAM + r"\Stardew Valley", 204, None),
    ("steam:2379780", "steam", "Balatro", STEAM + r"\Balatro", 37, None),
    ("steam:367520", "steam", "Hollow Knight", STEAM + r"\Hollow Knight", 46, 160),
    ("steam:1091500", "steam", "Cyberpunk 2077", STEAM + r"\Cyberpunk 2077", 88, 240),
    ("steam:646570", "steam", "Slay the Spire", STEAM + r"\SlayTheSpire", 131, 75),
    ("steam:892970", "steam", "Valheim", STEAM + r"\Valheim", 64, 310),
    ("steam:431960", "steam", "Wallpaper Engine", STEAM + r"\wallpaper_engine", 1900, 1),  # a tool: hidden
    ("epic:Sugar", "epic", "Rocket League", r"C:\Program Files\Epic Games\rocketleague", 0, None),
    ("battlenet:Diablo IV", "battlenet", "Diablo IV", r"C:\Program Files (x86)\Diablo IV", 0, None),
    ("battlenet:Overwatch", "battlenet", "Overwatch", r"C:\Program Files (x86)\Overwatch", 0, None),
]
# Art for the games that aren't Steam games, as art.py finds it: the Microsoft Store's (cover, hero), or Steam's for
# a game that's sold there too.
MS_ART = "https://store-images.s-microsoft.com/image/apps.{}?w={}"
MS_IMAGES = {
    VAL: ("43432.13898029070941789.b9070612-bb75-4081-8f05-4acaf8e47425.19aed1bf-e497-497c-8140-1e0c100cba49",
          "1314.13898029070941789.b9070612-bb75-4081-8f05-4acaf8e47425.ab63f426-7ad3-49f1-9eb8-f77b215a3e8e"),
    LOL: ("18996.14127010465288187.f9de4a96-0ee4-4da3-bf66-d4132b38c599.caf661a7-e0b3-492d-b91b-63627e47283e",
          "36727.14127010465288187.f9de4a96-0ee4-4da3-bf66-d4132b38c599.3a295a7f-8111-4af1-a656-6e38b7195edc"),
}
ON_STEAM_TOO = {"battlenet:Diablo IV": 2344520, "battlenet:Overwatch": 2357570, "epic:Sugar": 252950}
# What the made-up player has been into lately: game id -> (played from, to days ago, sessions a week, usual minutes)
ROTATION = {
    VAL: (1, 34, 3.4, 150), ER: (2, 34, 1.6, 115), "steam:1145350": (1, 12, 3.0, 55),
    "steam:1086940": (15, 32, 1.1, 190), "steam:413150": (3, 26, 0.9, 85), "steam:2379780": (1, 34, 1.4, 35),
    CS2: (2, 22, 1.6, 95), LOL: (3, 30, 1.2, 100), DL: (2, 19, 1.0, 85), "epic:Sugar": (6, 18, 0.6, 45),
    "battlenet:Diablo IV": (20, 33, 0.7, 120),
}


# ---------------- the data folder ----------------

def prepare():
    """Pick the demo's data folder. Returns (folder, keep it afterwards)."""
    want = os.environ.get("GAMETRACKER_DATA")
    if not want:
        return tempfile.mkdtemp(prefix="gametracker-demo-"), False
    want = os.path.abspath(want)
    if not os.path.isdir(want):
        return want, True
    if os.path.exists(os.path.join(want, MARKER)):  # an earlier demo: start over with fresh dates
        for name in os.listdir(want):  # the folder's contents, not the folder: it may be a Docker volume
            path = os.path.join(want, name)
            if name in datadir.COACH_MOUNTS:
                continue  # the coach container's mounts: removing one would leave the running coach without it
            if os.path.isdir(path) and not os.path.islink(path):
                if os.listdir(path):  # empty ones may be Docker's: they stay
                    shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
    elif not datadir.demo_may_fill(want):
        sys.exit(f"GAMETRACKER_DATA is {want}, which holds data that isn't from the demo. The demo won't touch it: "
                 "unset GAMETRACKER_DATA, or point it at a new folder.")
    return want, True


def start(host="127.0.0.1", port=None):
    """Make the demo folder, fill it and start the server. Returns (server, folder, keep folder)."""
    folder, keep = prepare()
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, MARKER), "w", encoding="utf-8") as f:
        f.write("Made by `gametracker demo`. Everything in this folder is made up and safe to delete.\n")
    # config reads these when it's first imported, so they're set before any tracker module loads.
    loaded = sys.modules.get("gametracker.config")
    if loaded and os.path.abspath(loaded.DATA_DIR) != os.path.abspath(folder):
        raise RuntimeError("The demo has to start before anything loads gametracker.config")
    os.environ["GAMETRACKER_DATA"] = folder
    for k in ("ANTHROPIC_API_KEY", "STEAM_API_KEY", "YOUTUBE_API_KEY", "COACH_URL", "COACH_HOME", "COACH_WORKSPACE",
              "COACH_FRAMES"):
        os.environ.pop(k, None)
    # The coach's prime-agent would run as its own process, outside the offline guard below: the demo has none.
    os.environ["PRIME_AGENT_BIN"] = os.path.join(folder, "no-prime-agent-in-the-demo")
    from .. import db, improve, net, server, tips
    net.go_offline()
    db.init()
    improve.init()
    tips.init()
    last_seen = seed()
    server.STATE.agent["ts"] = last_seen  # "PC offline, last seen ..." rather than waiting for a PC that never comes
    server.STATE.demo = True  # the dashboard says so on every page
    from . import valorant
    server.PLUGIN_FILES["/valmap/"] = valorant.minimap  # the browser loads minimaps from valorant-api.com itself
    return server.serve(host, port or PORT, background=False), folder, keep


def cleanup(folder, keep):
    if not keep:
        time.sleep(0.5)  # let the server's last connections close
        shutil.rmtree(folder, ignore_errors=True)


# ---------------- seeding ----------------

def seed():
    """Fill the database. Returns when the made-up gaming PC was last seen."""
    from .. import db
    from . import coach, cs2, deadlock, league, overwatch, valorant
    now = time.time()
    sessions = _sessions(now)
    val_matches, val_tracks, tier, rr = valorant.matches(sessions)
    others = [mod.seed(sessions, now) for mod in (cs2, league, deadlock)]  # each: (matches, snapshots)
    _library(sessions, now)
    db.upsert_sessions([{"uid": uid().hex, "game_id": g, "start_ts": s, "end_ts": e, "exe": None}
                        for g, s, e in sessions])
    db.ingest([*valorant.snapshots(val_matches, val_tracks, tier, rr, now), *_achievements(sessions),
               *(s for _, snaps in others for s in snaps)],
              [*({"id": f"val:{m['match_id']}", "game_id": VAL, "ts": m["start"], "data": m} for m in val_matches),
               *(m for ms, _ in others for m in ms)])
    coach.seed(val_matches, sessions, now)
    overwatch.seed(sessions, now)  # last, and with its own random source: it fits its sessions around the others
    return max(e for _, _, e in sessions) + 240


def _sessions(now):
    """[[game id, start, end]] over the last five weeks: evenings on weekdays, afternoons at weekends. The match
    modules end a session a few minutes after its last match."""
    out = []
    for d in range(34, 0, -1):
        base = day_start(d)
        if d == 1:  # last night: VALORANT, then ELDEN RING, so the Overview opens on a game with art
            games, t = [(VAL, 140), (ER, 95)], base + 18.6 * 3600
        else:
            games = [(g, mins * R.uniform(0.65, 1.35)) for g, (lo, hi, per_week, mins) in ROTATION.items()
                     if lo <= d <= hi and R.random() < per_week / 7]
            R.shuffle(games)
            games = games[:3]
            t = base + (R.uniform(13, 16) if time.localtime(base).tm_wday >= 5 else R.uniform(18, 20.5)) * 3600
        for g, mins in games:
            if t > base + 23.5 * 3600:
                break
            out.append([g, t, t + mins * 60])
            t += mins * 60 + R.uniform(5, 35) * 60
    out = [s for s in out if s[2] < now - 600]
    for g in (CS2, LOL, DL):  # every game with match pages gets one, whatever weekday today is
        if not any(s[0] == g for s in out):
            _one_more_evening(out, g, now)
    return out


def _one_more_evening(out, game, now):
    """Add a session of `game` on the latest day of its ROTATION run that has room after that day's last session.
    It draws nothing from R, so the rest of the demo stays the same."""
    lo, hi, _, mins = ROTATION[game]
    for d in range(lo, hi + 1):
        base = day_start(d)
        ends = [e for _, s, e in out if base <= s < base + 86400]
        t = max(ends) + 20 * 60 if ends else base + 19 * 3600
        if t + mins * 60 < min(base + 23.5 * 3600, now - 600):
            out.append([game, t, t + mins * 60])
            out.sort(key=lambda s: s[1])
            return


def _library(sessions, now):
    from .. import db
    last = {}
    for g, _, e in sessions:
        last[g] = max(last.get(g, 0), e)
    games = []
    for gid, source, name, folder, hours, days_ago in LIBRARY:
        extra = {}
        if source == "steam":
            appid = gid.split(":", 1)[1]
            tracked = sum(e - s for g, s, e in sessions if g == gid) / 60
            extra = {"appid": appid, "imported_playtime_min": int(hours * 60 + tracked),
                     "imported_last_played": int(last.get(gid) or now - (days_ago or 400) * 86400 - R.uniform(0, 30000)),
                     "tool": appid == "431960"}
        games.append({"id": gid, "source": source, "name": name, "install_dir": folder, "extra": extra,
                      "exe_names": [], "strict_exes": []})
    db.sync_games(games)
    for gid, *_ in LIBRARY:
        if gid in MS_IMAGES:
            cover, hero = MS_IMAGES[gid]
            art = {"cover": MS_ART.format(cover, 600), "hero": MS_ART.format(hero, 1920), "source": "microsoft-store"}
        else:
            appid = ON_STEAM_TOO.get(gid) or gid.split(":", 1)[1]
            art = {"cover": STEAM_ART.format(appid) + "library_600x900.jpg",
                   "hero": STEAM_ART.format(appid) + "library_hero.jpg", "source": "steam"}
        db.set_art(gid, {**art, "ts": now})  # fresh, so nothing re-fetches it
    db.update_game(ER, notes="Strength build, level 92, two-handing a greatsword. Just reached the capital after "
                             "Rykard. Skipped most of Caelid so far.")
    db.update_game(VAL, notes="Main Sova, flex Omen. Working on not dying alone on site.")
    db.update_game(LOL, notes="Mid main, mostly Ahri. Trying to roam after shoving instead of sitting in lane.")


# ---------------- ELDEN RING achievements ----------------

ELDEN = [  # name, share of players who have it (made up), unlocked
    ("Roundtable Hold", 86.2, True), ("Margit, the Fell Omen", 71.4, True), ("Shardbearer Godrick", 61.8, True),
    ("Leonine Misbegotten", 55.1, True), ("Great Rune", 58.9, True), ("Red Wolf of Radagon", 52.3, True),
    ("Rennala, Queen of the Full Moon", 50.7, True), ("Magma Wyrm Makar", 47.6, True), ("Godskin Noble", 43.9, True),
    ("Shardbearer Radahn", 42.4, True), ("Royal Knight Loretta", 40.2, True), ("Elemer of the Briar", 39.8, True),
    ("Mimic Tear", 38.1, True), ("Shardbearer Rykard", 36.3, True), ("Valiant Gargoyle", 26.0, True),
    ("Ancestor Spirit", 30.5, True), ("Shardbearer Morgott", 37.7, False), ("Mohg, the Omen", 33.4, False),
    ("Fire Giant", 32.6, False), ("Godfrey the First Lord", 31.2, False), ("Commander Niall", 29.4, False),
    ("Godskin Duo", 28.8, False), ("Erdtree Aflame", 27.9, False), ("Regal Ancestor Spirit", 24.6, False),
    ("Astel, Naturalborn of the Void", 24.1, False), ("Loretta, Knight of the Haligtree", 23.7, False),
    ("Shardbearer Mohg", 22.9, False), ("Lichdragon Fortissax", 21.5, False), ("Elden Lord", 19.8, False),
    ("Shardbearer Malenia", 18.9, False), ("Dragonlord Placidusax", 17.6, False), ("Legendary Ashen Remains", 14.2, False),
    ("Age of the Stars", 12.8, False), ("Legendary Armaments", 12.1, False), ("Lord of Frenzied Flame", 11.6, False),
    ("Legendary Sorceries and Incantations", 10.3, False), ("Legendary Talismans", 9.1, False), ("Elden Ring", 5.2, False),
]
HIDDEN = {"Lord of Frenzied Flame", "Age of the Stars", "Elden Lord"}  # endings: secret until unlocked
ACH_DESC = {"Roundtable Hold": "Arrived at the Roundtable Hold", "Great Rune": "Restored the power of a Great Rune",
            "Erdtree Aflame": "Used the Frenzied Flame to set the Erdtree aflame",
            "Legendary Armaments": "Acquired all legendary armaments", "Legendary Ashen Remains": "Acquired all legendary ashen remains",
            "Legendary Sorceries and Incantations": "Acquired all legendary sorceries and incantations",
            "Legendary Talismans": "Acquired all legendary talismans", "Elden Ring": "Obtained all achievements"}


def _achievements(sessions):
    er = [s for g, s, e in sessions if g == ER]
    got = [a for a in ELDEN if a[2]]  # the first few before tracking started, the rest during ELDEN RING sessions
    when = sorted([R.uniform(er[0] - 40 * 86400, er[0]) for _ in got[:7]]
                  + [R.choice(er) + R.uniform(1800, 5400) for _ in got[7:]])
    achs = []
    for i, (name, pct, have) in enumerate(sorted(ELDEN, key=lambda a: -a[1] if a[2] else 0)):
        desc = ACH_DESC.get(name) or ("" if name in HIDDEN else f"Defeated {name}")
        achs.append({"api": f"ACH_{i:02d}", "name": name, "desc": desc, "hidden": name in HIDDEN, "achieved": have,
                     "unlock_ts": round(when.pop(0)) if have else None, "pct": pct, "icon_url": None})
    return [{"game_id": ER, "kind": "achievements", "ts": er[-1] + 600, "data": {
        "total": len(achs), "unlocked": sum(a["achieved"] for a in achs), "list": achs}}]
