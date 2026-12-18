"""The demo's offline switch (net.go_offline): once it's on, nothing in the process reaches another machine, whether
through the tracker's own requests session, another requests call, urllib or a raw socket, while connections to this
machine still work. Runs in a child process, since the switch can't be turned off again.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r"""
import socket, urllib.request
import requests
from gametracker import net

net.go_offline()
attempts = {
    "net.http": lambda: net.http.get("https://example.com/", timeout=5),
    "requests": lambda: requests.get("https://example.com/", timeout=5),
    "urllib": lambda: urllib.request.urlopen("https://example.com/", timeout=5),
    "socket by name": lambda: socket.create_connection(("example.com", 443), timeout=5),
    "socket by address": lambda: socket.create_connection(("1.1.1.1", 443), timeout=5),
}
for name, attempt in attempts.items():
    try:
        attempt()
    except Exception as e:
        print(name, "blocked", "offline" in repr(e) or "offline" in repr(getattr(e, "reason", "")))
    else:
        print(name, "CONNECTED")
try:
    net.http.get("https://example.com/", timeout=5)
except net.Offline:
    print("net.http raises Offline")

with socket.socket() as s:  # nothing listens on port 9 here: refused (an error code), not blocked (Offline)
    s.settimeout(5)
    s.connect_ex(("127.0.0.1", 9))
    print("loopback works")
"""


def test_offline_blocks_everything_but_this_machine(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
    env.update(GAMETRACKER_DATA=str(tmp_path / "data"), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", CHILD], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    lines = out.stdout.splitlines()
    for name in ("net.http", "requests", "urllib", "socket by name", "socket by address"):
        assert f"{name} blocked True" in lines, out.stdout
    assert "net.http raises Offline" in lines and "loopback works" in lines, out.stdout
