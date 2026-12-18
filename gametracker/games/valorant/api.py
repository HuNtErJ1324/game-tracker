"""VALORANT's services, reached with the login of the Riot Client running on this PC.

The local client hands out the player's own tokens; with them this reads match history, match details and rank from
Riot's game servers (the same calls the game client makes). These endpoints are unofficial: they need the Riot
Client open and can change with patches.
"""
import base64
import json
import os
import re

import requests

from ... import net
from ..providers import riot

SHOOTER_LOG = os.path.join(os.environ.get("LOCALAPPDATA", ""), "VALORANT", "Saved", "Logs", "ShooterGame.log")


PLATFORM = base64.b64encode(json.dumps({
    "platformType": "PC", "platformOS": "Windows",
    "platformOSVersion": "10.0.19042.1.256.64bit", "platformChipset": "Unknown",
}).encode()).decode()
REGION_SHARD = {"na": "na", "latam": "na", "br": "na", "eu": "eu", "ap": "ap", "kr": "kr", "pbe": "pbe"}


class Client:
    def __init__(self):
        try:
            local = riot.RiotGame.client_api()
        except riot.NotRunning:
            raise net.Unavailable("Open the Riot Client (or VALORANT) to sync stats.")
        try:
            tok = local.get("/entitlements/v1/token")
        except requests.RequestException:
            # With no window open the client runs a stripped-down background service with no auth endpoints.
            raise net.Unavailable("Riot Client is only running in the background. Open it (or VALORANT) to sync.")
        self.puuid = tok["subject"]
        self.region, self.shard = self._region(local)
        self.headers = {
            "Authorization": f"Bearer {tok['accessToken']}",
            "X-Riot-Entitlements-JWT": tok["token"],
            "X-Riot-ClientPlatform": PLATFORM,
            "X-Riot-ClientVersion": self._version(),
        }
        self.pd = f"https://pd.{self.shard}.a.pvp.net"

    @staticmethod
    def _region(local):
        try:
            with open(SHOOTER_LOG, encoding="utf-8", errors="ignore") as f:
                m = re.search(r"https://glz-([a-z0-9]+)-1\.([a-z0-9]+)\.a\.pvp\.net", f.read())
            if m:
                return m.group(1), m.group(2)
        except OSError:
            pass
        try:
            sessions = local.get("/product-session/v1/external-sessions")
            for s in sessions.values():
                for arg in s.get("launchConfiguration", {}).get("arguments", []):
                    if arg.startswith("-ares-deployment="):
                        region = arg.split("=", 1)[1]
                        return region, REGION_SHARD.get(region, region)
        except requests.RequestException:
            pass
        raise net.Unavailable("Couldn't work out your VALORANT region. Launch VALORANT once, then sync.")

    @staticmethod
    def _version():
        try:
            return net.cached_json("val_version", "https://valorant-api.com/v1/version", ttl=6 * 3600)["data"]["riotClientVersion"]
        except Exception:
            with open(SHOOTER_LOG, encoding="utf-8", errors="ignore") as f:
                m = re.search(r"CI server version: (release-[\w.\-]+)", f.read())
            return m.group(1) if m else "release-00.00-shipping-0-0"

    def names(self, puuids):
        """Riot IDs for players. Match details no longer carry names; the name service does."""
        try:
            r = net.http.put(self.pd + "/name-service/v2/players", json=list(puuids), headers=self.headers, timeout=15)
            r.raise_for_status()
            return {n["Subject"]: f"{n['GameName']}#{n.get('TagLine') or ''}" for n in r.json() if n.get("GameName")}
        except (requests.RequestException, ValueError, KeyError):
            return {}

    def get(self, path):
        r = net.http.get(self.pd + path, headers=self.headers, timeout=15)
        if r.status_code == 429:
            raise net.Unavailable("Riot rate limit hit; will retry on the next sync.")
        r.raise_for_status()
        return r.json()


def match_state():
    """Where you are in VALORANT, from the Riot client's presence: {"loop": "MENUS" | "PREGAME" | "INGAME", "queue",
    "flow", "map"}, or None when the client can't be read. Only works while VALORANT is running."""
    global _my_puuid
    try:
        local = riot.RiotGame.client_api()
        if not _my_puuid:
            _my_puuid = local.get("/chat/v1/session").get("puuid")
        presences = local.get("/chat/v4/presences").get("presences") or []
    except (riot.NotRunning, ValueError, requests.RequestException):
        _my_puuid = None
        return None
    for p in presences:
        if p.get("puuid") != _my_puuid or p.get("product") != "valorant" or not p.get("private"):
            continue
        try:
            d = json.loads(base64.b64decode(p["private"]))
        except (ValueError, TypeError):
            return None
        # Newer clients nest these under matchPresenceData / partyPresenceData; older ones keep them at the top.
        nested = [d.get("matchPresenceData") or {}, d, d.get("partyPresenceData") or {}]
        pick = lambda k: next((x[k] for x in nested if x.get(k)), "")
        return {"loop": pick("sessionLoopState"), "queue": str(pick("queueId")).lower(),
                "flow": pick("provisioningFlow"), "map": pick("matchMap")}
    return None


_my_puuid = None
