"""Where Deadlock match data comes from (gaming-PC side).

Deadlock keeps no match history on disk and has no local API. Two things stand in for one:

- deadlock-api.com, a community service that stores Valve's own post-match records. It is asked for the signed-in
  Steam account's match list and for each match's record, so the account id goes out in those requests.
- Steam's HTTP cache. When you open a match in the game, Steam downloads its record from Valve's replay servers
  and keeps the address, which holds the match id and the salts that unlock its record and its replay file.
  Matches deadlock-api hasn't listed for the account are found this way.
"""
import os
import re

import requests

from ... import net
from ..providers import steam
from .common import APPID

API = "https://api.deadlock-api.com/v1"
# A cache entry starts with the host and the path as two zero-terminated fields:
# replay123.valve.net\0/1422450/<match id>_<salt>.meta.bz2\0 (.dem.bz2 for the replay itself)
_REPLAY_URL = re.compile(rb"replay(\d+)\.valve\.net\x00?/" + APPID.encode() + rb"/(\d+)_(\d+)\.(meta|dem)\.bz2")
CACHE_SCAN = 2  # raised when the reading of cache entries changes, so the whole cache is read again once


class NotReady(net.Unavailable):
    """deadlock-api doesn't have this yet, or is rate limiting: ask again later."""


def _get(path, timeout=30, **params):
    try:
        r = net.http.get(f"{API}{path}", params=params or None, timeout=timeout)
    except requests.RequestException as e:
        raise net.Unavailable(f"deadlock-api.com can't be reached ({type(e).__name__}).")
    if r.status_code in (404, 429, 500, 502, 503, 504):
        raise NotReady(f"deadlock-api.com answered {r.status_code} for {path}")
    r.raise_for_status()
    return r.json()


def match_history(account_id):
    """The account's matches as deadlock-api has stored them, newest first. Empty for an account it hasn't seen."""
    return sorted(_get(f"/players/{account_id}/match-history"), key=lambda m: -m.get("start_time", 0))


def metadata(match_id):
    """Valve's post-match record of one match (CMsgMatchMetaDataContents as JSON)."""
    return _get(f"/matches/{match_id}/metadata", timeout=90).get("match_info") or {}


def salts(match_id):
    """{"cluster_id", "replay_salt", "demo_url", ...}: what's needed to download the match's replay from Valve."""
    return _get(f"/matches/{match_id}/salts", timeout=60)


def rank(account_id):
    return _get(f"/players/{account_id}/rank")


def names(account_ids):
    """Steam display names for the scoreboard: {account_id: name}. Best effort."""
    ids = [str(a) for a in account_ids if a]
    if not ids:
        return {}
    try:
        return {p["account_id"]: p.get("personaname") for p in _get("/players/steam", account_ids=",".join(ids))}
    except (net.Unavailable, requests.RequestException, ValueError, KeyError, TypeError):
        return {}


def cached_matches(since=0):
    """Deadlock matches whose record or replay Steam has downloaded on this PC (you opened them in the game):
    {match_id: {"cluster": n, "meta": salt, "dem": salt}}. Only cache files changed after `since` are read."""
    root = steam.root()
    out = {}
    if not root:
        return out
    for dirpath, _, files in os.walk(os.path.join(root, "appcache", "httpcache")):
        for name in files:
            path = os.path.join(dirpath, name)
            try:
                if os.path.getmtime(path) < since:
                    continue
                with open(path, "rb") as f:
                    head = f.read(512)  # the address is at the start of the cache entry
            except OSError:
                continue
            for cluster, mid, salt, kind in _REPLAY_URL.findall(head):
                out.setdefault(int(mid), {"cluster": int(cluster)})[kind.decode()] = int(salt)
    return out
