"""Small HTTP helpers with an on-disk JSON cache for static game data, and the switch that keeps a process offline."""
import ipaddress
import json
import os
import socket
import time
from urllib.parse import urlsplit

import requests
import urllib3

from .config import CACHE_DIR

# Game clients' local APIs use self-signed certs on 127.0.0.1; verification is skipped only for those calls.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

offline = False  # set by go_offline() (the demo): nothing leaves this machine then


class Unavailable(Exception):
    """Data source can't be reached right now (client closed, no key, private profile...)."""


class Offline(Unavailable, requests.ConnectionError):
    """A connection to another machine while offline. It is both kinds of error, so code that handles an unreachable
    source (either way it says so) handles this too."""


def _loopback(host):
    host = (host.decode() if isinstance(host, bytes) else str(host or "")).strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _Session(requests.Session):
    def send(self, request, **kw):
        host = urlsplit(request.url).hostname
        if offline and not _loopback(host):
            raise Offline(f"offline (demo): not fetching from {host}")
        return super().send(request, **kw)


http = _Session()
http.headers["User-Agent"] = "GameTracker/0.1 (personal local tracker)"


def go_offline():
    """From now on nothing in this process reaches another machine. The tracker's own requests (`http`) fail with
    Offline before they start, and so does every other connection: other libraries' requests sessions, urllib, the
    Claude SDK, name lookups and raw sockets. Connections to this machine (127.0.0.1, localhost) still work."""
    global offline
    offline = True
    if getattr(socket.socket.connect, "offline_guard", False):
        return
    real_connect, real_connect_ex, real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def check(sock, address):
        if offline and sock.family in (socket.AF_INET, socket.AF_INET6) and not _loopback(address[0]):
            raise Offline(f"offline (demo): no connection to {address[0]}")

    def connect(self, address):
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kw):
        if offline and host is not None and not _loopback(host):
            raise socket.gaierror(socket.EAI_NONAME, f"offline (demo): not looking up {host}")
        return real_getaddrinfo(host, *args, **kw)

    connect.offline_guard = True
    socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, getaddrinfo


def get_json(url, timeout=15, **kw):
    r = http.get(url, timeout=timeout, **kw)
    r.raise_for_status()
    return r.json()


def cached_json(name, url, ttl=7 * 86400, **kw):
    path = os.path.join(CACHE_DIR, name + ".json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    try:
        data = get_json(url, **kw)
    except requests.RequestException:
        if os.path.exists(path):  # stale cache beats nothing
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data
