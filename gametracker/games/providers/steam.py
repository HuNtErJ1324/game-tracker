"""Steam games: identified by app id, with stats and achievements in Steam's local cache on the gaming PC.

Steam keeps two files per game and account in <steam>/appcache/stats: the game's stats schema (every stat and
achievement it defines) and the signed-in account's values. Reading them needs no API key and no network.
"""
import os

from ... import vdf
from ..base import GamePlugin


def _detect():
    from ... import detect  # Windows-only (registry): imported on use so the server never needs it
    return detect


def active_account():
    """(SteamID64, account id) of the account signed in to Steam on this PC, or (None, None)."""
    return _detect().steam_active_account()


def root():
    """Steam's folder on this PC, or None."""
    return _detect().steam_root()


def install_dir(appid):
    """Where a Steam game is installed, or None."""
    return next((g["install_dir"] for g in _detect().scan_steam() if g["id"] == f"steam:{appid}"), None)


def stats_schema(appid):
    """The game's stats schema from Steam's cache: {"stats": {id: stat}}, or None when Steam hasn't fetched it."""
    root = _detect().steam_root()
    if not root:
        return None
    try:
        return next(iter(vdf.load_binary(os.path.join(root, "appcache", "stats", f"UserGameStatsSchema_{appid}.bin")).values()))
    except (OSError, StopIteration, ValueError):
        return None


def user_stats(appid):
    """The signed-in account's raw values for a game, {stat id: value}, or None when there are none on this PC."""
    root, (_, account) = _detect().steam_root(), active_account()
    if not root or not account:
        return None
    try:
        return vdf.load_binary(os.path.join(root, "appcache", "stats", f"UserGameStats_{account}_{appid}.bin")).get("cache", {})
    except (OSError, ValueError):
        return None


class SteamGame(GamePlugin):
    """A game on Steam. Set `appid` (the library id is steam:<appid>)."""

    appid = ""

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if cls.appid:
            cls.game_id = f"steam:{cls.appid}"

    def install_dir(self):
        return install_dir(self.appid)

    def named_stats(self):
        """The account's numeric stats by name ({"total_kills": 1234, ...}), without achievements. None when Steam
        has nothing cached for this game."""
        schema, user = stats_schema(self.appid), user_stats(self.appid)
        if schema is None or user is None:
            return None
        names = {sid: st.get("name") for sid, st in (schema.get("stats") or {}).items()
                 if isinstance(st, dict) and "bits" not in st and st.get("name")}
        out = {}
        for sid, v in user.items():
            if sid in names:
                val = v.get("data") if isinstance(v, dict) else v
                if isinstance(val, (int, float)):
                    out[names[sid]] = val
        return out
