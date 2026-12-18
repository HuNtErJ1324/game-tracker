"""Riot games: identified by Riot's product id, and read through the clients running on the gaming PC.

Riot's desktop clients (the Riot Client, the League client) each serve a local HTTPS API on 127.0.0.1 and write its
port and password to a lockfile while they run. That is the player's own login; nothing here talks to Riot with
anything else.
"""
import os

from ... import net
from ..base import GamePlugin

CLIENT_LOCKFILE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Riot Games", "Riot Client", "Config", "lockfile")


class NotRunning(net.Unavailable):
    """The client isn't open, so there is no local API to read."""


class LocalApi:
    """A running Riot client's local API."""

    def __init__(self, port, password):
        self.port, self.password = port, password

    @classmethod
    def from_lockfile(cls, path=CLIENT_LOCKFILE):
        try:
            with open(path, encoding="utf-8") as f:
                _, _, port, password, _ = f.read().split(":")
        except (OSError, ValueError):
            raise NotRunning("Open the Riot Client to sync stats.")
        return cls(port, password)

    def get(self, path, timeout=5):
        # The local APIs use self-signed certs on 127.0.0.1; verification is skipped only here.
        r = net.http.get(f"https://127.0.0.1:{self.port}{path}", auth=("riot", self.password), verify=False, timeout=timeout)
        r.raise_for_status()
        return r.json()


class RiotGame(GamePlugin):
    """A game installed through the Riot Client. Set `product` to Riot's id for it (the library id is riot:<product>)."""

    product = ""

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if cls.product:
            cls.game_id = f"riot:{cls.product}"

    @staticmethod
    def client_api():
        """The Riot Client's local API. Raises NotRunning when the client is closed."""
        return LocalApi.from_lockfile(CLIENT_LOCKFILE)
