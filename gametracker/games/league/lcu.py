"""The League client's local API (gaming PC): your profile, ranks, mastery, match history and each match in full.

The League client writes a lockfile with its port and password next to the game while it runs. That is your own
login; the tracker only reads what the client's own match history screen shows.
"""
import os

import requests

from ... import net
from ..providers import riot
from .common import ROLES

HISTORY_PAGE = 20  # matches asked for per request (the client serves a bounded window of recent matches)


class Client:
    def __init__(self, install_dir):
        try:
            self.api = riot.LocalApi.from_lockfile(os.path.join(install_dir or "", "lockfile"))
        except riot.NotRunning:
            raise net.Unavailable("Open the League client to sync stats.")

    def get(self, path, timeout=10):
        try:
            return self.api.get(path, timeout=timeout)
        except requests.ConnectionError:
            raise net.Unavailable("The League client closed while syncing; open it and sync again.")
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (404, 503):
                raise NotFound(path)
            raise

    def me(self):
        try:
            return self.get("/lol-summoner/v1/current-summoner")
        except (NotFound, requests.RequestException):
            raise net.Unavailable("League client is still starting; try again shortly.")

    def ranked(self):
        return self.get("/lol-ranked/v1/current-ranked-stats")

    def mastery(self):
        try:
            return self.get("/lol-champion-mastery/v1/local-player/champion-mastery")
        except (NotFound, requests.RequestException):
            return []

    def history(self, count=HISTORY_PAGE * 2):
        """Your recent matches, newest first, in the client's short form (one participant: you)."""
        out, seen = [], set()
        for beg in range(0, count, HISTORY_PAGE):
            page = self.get(f"/lol-match-history/v1/products/lol/current-summoner/matches"
                            f"?begIndex={beg}&endIndex={beg + HISTORY_PAGE - 1}")
            games = ((page or {}).get("games") or {}).get("games") or []
            fresh = [g for g in games if g.get("gameId") not in seen]
            seen.update(g.get("gameId") for g in fresh)
            out += fresh
            if len(games) < HISTORY_PAGE or not fresh:
                break
        return sorted(out, key=lambda g: -(g.get("gameCreation") or 0))

    def game(self, game_id):
        """One match in full: all ten players' stats, items, runes and spells, bans, team objectives."""
        return self.get(f"/lol-match-history/v1/games/{game_id}", timeout=20)

    def timeline(self, game_id):
        """One match minute by minute: a frame each minute (everyone's position, gold, XP, CS and level) and every
        champion kill, tower, inhibitor and epic monster. No purchases, skill points or wards: the client leaves
        those out. None when the client has no timeline for it."""
        try:
            return self.get(f"/lol-match-history/v1/game-timelines/{game_id}", timeout=30)
        except NotFound:
            return None

    def current_game(self):
        """(phase, game id or None, queue id or None, {puuid: role}) from the client's game flow. The roles are what
        each player queued as or was given in champion select (empty in blind modes)."""
        try:
            s = self.get("/lol-gameflow/v1/session", timeout=3)
        except (NotFound, net.Unavailable, requests.RequestException):
            return None, None, None, {}
        gd = s.get("gameData") or {}
        roles = {p["puuid"]: p.get("selectedPosition") for p in (gd.get("teamOne") or []) + (gd.get("teamTwo") or [])
                 if isinstance(p, dict) and p.get("puuid") and p.get("selectedPosition") in ROLES}
        return s.get("phase"), gd.get("gameId") or None, (gd.get("queue") or {}).get("id"), roles

    def lp_change(self):
        """{"game_id", "queue", "delta"} for your last ranked match, from the client's LP notification, or None."""
        try:
            n = self.get("/lol-ranked/v1/current-lp-change-notification", timeout=5)
        except (NotFound, requests.RequestException):
            return None
        if not isinstance(n, dict) or not n.get("gameId") or n.get("leaguePointsDelta") is None:
            return None
        return {"game_id": n["gameId"], "queue": n.get("queueType"), "delta": n["leaguePointsDelta"]}


class NotFound(Exception):
    """The client has no such record (yet)."""
