"""A Deadlock replay file -> what Valve's post-match record lacks: who damaged whom, moment by moment, and the
abilities and items you activated (gaming-PC side).

Replays are downloaded from Valve's replay servers (a few hundred megabytes each, kept for a few weeks), read with
boon (the `boon-deadlock` package) and deleted. A replay you downloaded in the game is read in place instead.
"""
import bz2
import os
import shutil

from ... import net
from ..providers import steam
from .common import APPID

REPLAY_VERSION = 1
BEFORE_DEATH = 10   # seconds before a death that count as "what killed you"
BEFORE_FIGHT = 8    # a fight starts this long before its first death
MIN_FREE_GB = 3     # room for the download and the unpacked replay
_ZSTD = b"\x28\xb5\x2f\xfd"


class NoReplay(Exception):
    """Valve doesn't have this match's replay (any more)."""


def local(match_id):
    """The replay as downloaded in the game (Watch tab), or None."""
    root = steam.install_dir(APPID)
    path = os.path.join(root, "game", "citadel", "replays", f"{match_id}.dem") if root else None
    return path if path and os.path.isfile(path) else None


def url(match_id, cluster, salt):
    return f"http://replay{cluster}.valve.net/{APPID}/{match_id}_{salt}.dem.bz2"


def fetch(address, work_dir, match_id):
    """Download and unpack a replay into work_dir. Returns the .dem path; the caller deletes it."""
    os.makedirs(work_dir, exist_ok=True)
    if shutil.disk_usage(work_dir).free < MIN_FREE_GB * 1e9:
        raise OSError(f"less than {MIN_FREE_GB} GB free for the replay")
    packed, dem = os.path.join(work_dir, f"{match_id}.dem.part"), os.path.join(work_dir, f"{match_id}.dem")
    try:
        with net.http.get(address, stream=True, timeout=(15, 120)) as r:
            if r.status_code in (403, 404):
                raise NoReplay(f"no replay at Valve for match {match_id}")
            r.raise_for_status()
            with open(packed, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        _unpack(packed, dem)
    except BaseException:
        _remove(dem)
        raise
    finally:
        _remove(packed)
    return dem


def _unpack(src, dst):
    """Replay files are named .bz2 but Valve now packs them with Zstandard; either is handled."""
    with open(src, "rb") as f:
        magic = f.read(4)
    if magic == _ZSTD:
        import pyarrow as pa  # brings a Zstandard reader; Python gets its own in 3.14
        with pa.OSFile(src, "rb") as raw, pa.CompressedInputStream(raw, "zstd") as z, open(dst, "wb") as out:
            while chunk := z.read(1 << 22):
                out.write(chunk)
    elif magic[:3] == b"BZh":
        with bz2.open(src, "rb") as z, open(dst, "wb") as out:
            shutil.copyfileobj(z, out, 1 << 22)
    else:
        shutil.copyfile(src, dst)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def read(path, match, static):
    """The `replay` part of a stored match, from its replay file and the match's own summary (which says who you
    were, when you died and when the fights were)."""
    import polars as pl
    from boon import Demo, ability_display_names

    me = next(p for p in match["scoreboard"] if p["me"])
    my_hero, allies = me["hero_id"], {p["hero_id"] for p in match["scoreboard"] if p["team"] == "ally"}
    heroes, items = static["heroes"], static["items"]
    hero = lambda hid: (heroes.get(str(hid)) or {}).get("name") or f"Hero {hid}"
    shown = ability_display_names()
    cast_name = lambda raw: shown.get(raw) or raw.replace("citadel_ability_", "").replace("upgrade_", "").replace("_", " ").title()

    demo = Demo(path, preload=False)
    demo.load("damage", "abilities")
    tick = lambda sec: int(demo.game_start_tick + sec * demo.tick_rate)
    hits = demo.damage.filter((pl.col("attacker_class") == 1) & (pl.col("victim_class") == 1)
                              & (pl.col("attacker_hero_id") != pl.col("victim_hero_id")))  # hero on hero only
    dealt, taken = hits.filter(pl.col("attacker_hero_id") == my_hero), hits.filter(pl.col("victim_hero_id") == my_hero)
    casts = demo.abilities.filter(pl.col("hero_id") == my_hero)

    def between(df, t0, t1):
        return df.filter((pl.col("tick") >= tick(t0)) & (pl.col("tick") <= tick(t1)))

    def by_hero(df, col, n=None):
        rows = df.group_by(col).agg(pl.col("damage").sum()).sort("damage", descending=True).rows()
        return [{"hero": hero(h), "damage": d} for h, d in rows[:n] if d > 0]  # a fully blocked hit is recorded as 0

    def cast_list(df):
        rows = df.group_by("ability").agg(pl.len().alias("n"), pl.col("tick").min().alias("first")).sort("first").rows()
        return [{"name": cast_name(a), "n": n} for a, n, _ in rows]

    sources = [{"name": (items.get(str(a)) or {}).get("name") or "Other", "damage": d}
               for a, d in dealt.group_by("ability_id").agg(pl.col("damage").sum()).sort("damage", descending=True).rows()[:8]
               if d > 0]
    deaths = {}
    for d in match.get("deaths_at") or []:
        t0, t1 = d["t"] - BEFORE_DEATH, d["t"] + 1
        deaths[str(d["t"])] = {"taken": by_hero(between(taken, t0, t1), "attacker_hero_id", 4),
                               "dealt": int(between(dealt, t0, t1)["damage"].sum()),
                               "casts": cast_list(between(casts, t0, t1))}
    fights = {}
    for i, f in enumerate(match.get("fights") or []):
        t0, t1 = f["t0"] - BEFORE_FIGHT, f["t1"] + 1
        window = between(hits, t0, t1)
        ally = window.filter(pl.col("attacker_hero_id").is_in(list(allies)))
        fights[str(i)] = {"dealt": int(between(dealt, t0, t1)["damage"].sum()),
                          "taken": int(between(taken, t0, t1)["damage"].sum()),
                          "ally_damage": int(ally["damage"].sum()),
                          "enemy_damage": int(window["damage"].sum() - ally["damage"].sum()),
                          "casts": cast_list(between(casts, t0, t1))}
    return {"v": REPLAY_VERSION, "casts": cast_list(casts), "sources": sources,
            "dealt": by_hero(dealt, "victim_hero_id"), "taken": by_hero(taken, "attacker_hero_id"),
            "deaths": deaths, "fights": fights}
