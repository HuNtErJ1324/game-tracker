"""Smoke test: the demo serves every page and API the dashboard uses, without a server error.

    uv run --no-project --with-requirements requirements.txt --with pytest pytest tests

It starts `python -m gametracker demo` on a free port (or on GAMETRACKER_TEST_PORT) with a throwaway data folder,
then walks the API the way the dashboard's pages do: every game (in every mode) with its tips, improvement and guides
pages, every match and detail page the panels link to, the coach's conversations and models, and Settings. A 5xx,
an API answer that isn't JSON or a traceback in the server's output fails it. The demo never goes online, and nothing
here does either: redirects (the demo sends VALORANT minimaps to their public image server) are checked, not followed.
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import quote, unquote

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)  # the package, for the few constants read in-process (pytest may not add it)
# Keys and settings from the environment that a real tracker would use; the demo must work without any of them.
UNSET = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "STEAM_API_KEY", "YOUTUBE_API_KEY", "GITHUB_TOKEN", "GH_TOKEN",
         "COACH_URL", "COACH_HOME", "COACH_WORKSPACE", "COACH_FRAMES", "PRIME_AGENT_BIN")
HREF = re.compile(r"^#/(match|hero|improve|guides)/(.+)$")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kw):
        return None  # a 3xx comes back as an HTTPError instead of being followed


_open = urllib.request.build_opener(_NoRedirect).open


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Demo:
    def __init__(self, base, log):
        self.base, self.log = base, log
        self.seen = {}  # path -> (status, parsed JSON or None)

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method="GET" if body is None else "POST",
                                     headers={"X-GameTracker": "1", "Content-Type": "application/json"})
        try:
            with _open(req, timeout=60) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def get(self, path, body=None):
        """GET (or POST with a body) an API path: (status, JSON). Fails on a 5xx or an answer that isn't JSON."""
        status, headers, raw = self.request(path, body)
        assert status < 500, f"{path}: {status} {raw[:400]!r}"
        try:
            data = json.loads(raw)
        except ValueError:
            pytest.fail(f"{path}: not JSON ({status}, {headers.get('Content-Type')})")
        if body is None:
            self.seen[path] = (status, data)
        return status, data

    def ok(self, path):
        status, data = self.get(path)
        assert status == 200, f"{path}: {status} {data}"
        return data


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    port = int(os.environ.get("GAMETRACKER_TEST_PORT") or 0) or _free_port()
    folder = tmp_path_factory.mktemp("demo")
    env = {k: v for k, v in os.environ.items() if k not in UNSET}
    env.update(GAMETRACKER_DATA=str(folder / "data"), PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    log_path = folder / "server.log"
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-m", "gametracker", "demo", "--no-browser", "--port", str(port)],
                                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    d = Demo(f"http://127.0.0.1:{port}", log_path)
    try:
        deadline = time.time() + 180
        while True:
            if proc.poll() is not None:
                pytest.fail(f"the demo exited ({proc.returncode}):\n{log_path.read_text(encoding='utf-8')[-3000:]}")
            try:
                if d.request("/api/overview")[0] == 200:
                    break
            except OSError:
                pass
            if time.time() > deadline:
                pytest.fail("the demo didn't start within 3 minutes")
            time.sleep(0.5)
        yield d
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(15)


def _hrefs(obj, out):
    """Every dashboard link (#/match/..., #/hero/...) anywhere in an API answer."""
    if isinstance(obj, dict):
        for v in obj.values():
            _hrefs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _hrefs(v, out)
    elif isinstance(obj, str):
        m = HREF.match(obj)
        if m:
            out.add((m.group(1), m.group(2)))


def _api_for(kind, rest):
    if kind == "match":
        return f"/api/matches/{quote(unquote(rest), safe='')}"
    if kind == "hero":
        g, _, k = rest.partition("/")
        return f"/api/games/{quote(unquote(g), safe='')}/detail/{quote(unquote(k), safe='')}"
    return f"/api/games/{quote(unquote(rest), safe='')}/{'improve' if kind == 'improve' else 'kb'}"


def _crawl(demo):
    """Walk the API from the dashboard's entry points. Returns {path: (status, JSON)}."""
    todo = deque(["/api/overview", "/api/games", "/api/settings", "/api/settings/agent-token", "/api/capture",
                  "/api/coach/conversations", "/api/coach/models", "/api/coach/chatgpt"])
    games = demo.ok("/api/games")["games"]
    for g in games:
        gid = quote(g["id"], safe="")
        todo += [f"/api/games/{gid}", f"/api/games/{gid}/tips", f"/api/games/{gid}/kb", f"/api/games/{gid}/improve"]
    for c in demo.ok("/api/coach/conversations")["conversations"]:
        todo.append(f"/api/coach/conversations/{quote(c['game_id'], safe='')}/{c['gen']}")
    done = set()
    while todo:
        path = todo.popleft()
        if path in done:
            continue
        done.add(path)
        status, data = demo.get(path)
        links = set()
        _hrefs(data, links)
        for kind, rest in links:
            todo.append(_api_for(kind, rest))
        if re.fullmatch(r"/api/games/[^/?]+", path) and status == 200:
            for m in data.get("modes") or []:  # the page in each of its modes (Competitive, Deathmatch, ...)
                todo.append(f"{path}?mode={quote(m['key'], safe='')}")
        if re.fullmatch(r"/api/games/[^/]+/improve", path) and status == 200:
            todo += [f"/api/matches/{quote(r['match_id'], safe='')}" for r in data.get("reviews") or [] if r.get("match_id")]
    return demo.seen


@pytest.fixture(scope="module")
def crawled(demo):
    return _crawl(demo)


def test_static_files(demo):
    status, _, page = demo.request("/")
    assert status == 200
    assets = re.findall(r'(?:src|href)="(/[^"]+)"', page.decode())
    assert len(assets) > 10
    for a in assets:
        status, headers, body = demo.request(a)
        assert status == 200 and body, a
        assert not body.lstrip().startswith(b"<!doctype"), f"{a} isn't there (the server sent the page instead)"


def test_every_page_answers(crawled, demo):
    assert len(crawled) > 60, sorted(crawled)
    matches = [p for p in crawled if p.startswith("/api/matches/")]
    details = [p for p in crawled if "/detail/" in p]
    assert len(matches) > 30 and details, (len(matches), details)
    assert all(crawled[p][0] == 200 for p in matches + details), [p for p in matches + details if crawled[p][0] != 200]


def test_match_pages_have_their_extras(crawled):
    """Every game with a match page shows one in the demo, round replays and the playable map included."""
    pages = [d for p, (s, d) in crawled.items() if p.startswith("/api/matches/") and s == 200]
    by_view = {}
    for d in pages:
        by_view.setdefault(d.get("view"), []).append(d)
    assert set(by_view) >= {"valorant", "cs2", "league", "deadlock"}, set(by_view)
    for view in ("valorant", "cs2", "league", "deadlock"):
        assert any((d.get("extra") or {}).get("tracks") for d in by_view[view]), f"no {view} match has its replay"
    val = next(d for d in by_view["valorant"] if (d.get("extra") or {}).get("tracks"))
    tr = val["extra"]["tracks"]
    assert tr["v"] == 1 and len(tr["players"]) == 10 and tr["rounds"] and tr["rounds"][0]["pos"]
    cs2 = next(d for d in by_view["cs2"] if (d.get("extra") or {}).get("tracks"))
    assert cs2["match"]["data"]["source"] == "demo" and cs2["extra"]["tracks"]["rounds"][0]["d"]
    from gametracker.games.league.common import MATCH_VERSION
    lol = [d for d in by_view["league"] if d["match"]["data"].get("v") == MATCH_VERSION]
    assert lol and all(len(d["match"]["data"]["scoreboard"]) == 10 for d in lol if d["match"]["data"]["map_id"] == 11)
    # Deadlock's objective squares sit on the minimap, not on its edge (deadlock-api's "core" spots do)
    objs = [o for d in by_view["deadlock"] for o in d["match"]["data"]["objectives"] if o["x"] is not None]
    assert objs and all(0.02 < o["x"] < 0.98 and 0.02 < o["y"] < 0.98 for o in objs), \
        [o for o in objs if not (0.02 < o["x"] < 0.98 and 0.02 < o["y"] < 0.98)]


def test_static_routes(crawled, demo):
    """The map images match pages ask the tracker for: CS2 radars are served, VALORANT minimaps are sent to their
    public image server (the demo fetches nothing itself)."""
    paths = set()
    for p, (s, d) in crawled.items():
        if not p.startswith("/api/matches/") or s != 200:
            continue
        icon = d["match"]["data"].get("map_icon") or ""
        if icon.startswith("/"):
            paths.add(icon)
        tr = (d.get("extra") or {}).get("tracks") or {}
        if d.get("view") == "valorant" and tr.get("map"):
            paths.add(f"/valmap/{tr['map']}.png")
    assert any(p.startswith("/radar/") for p in paths) and any(p.startswith("/valmap/") for p in paths), paths
    for p in sorted(paths):
        status, headers, body = demo.request(p)
        if p.startswith("/valmap/"):
            assert status == 302 and headers["Location"].startswith("https://media.valorant-api.com/"), (p, status)
        else:
            assert status == 200 and body.startswith(b"\x89PNG"), (p, status)


def test_game_pages(crawled):
    pages = {p: d for p, (s, d) in crawled.items() if re.fullmatch(r"/api/games/[^/?]+", p) and s == 200}
    for gid in ("riot%3Avalorant", "steam%3A1245620", "riot%3Aleague_of_legends", "steam%3A730", "steam%3A1422450",
                "battlenet%3AOverwatch"):  # the README promises tips on the game pages
        page = pages[f"/api/games/{gid}"]
        assert page["tips"]["tips"] and page["tips"]["headline"], page["game"]["name"]
    keys = {p["key"] for page in pages.values() for p in page["panels"]}
    assert {"valorant", "cs2", "league", "deadlock", "overwatch"} <= keys, keys
    notes = [n for page in pages.values() for p in page["panels"] for n in p.get("notes") or []]
    assert not [n for n in notes if n.startswith("Couldn't build panel")], notes
    assert all(page["game"]["art"]["cover"] for page in pages.values()), \
        [page["game"]["name"] for page in pages.values() if not page["game"]["art"]["cover"]]


def test_cs2_opens_on_a_mode_with_round_replays(crawled):
    """The mode the CS2 page opens on lists the matches read from demo files, which have the round replays."""
    links = set()
    _hrefs(crawled["/api/games/steam%3A730"][1]["panels"], links)
    assert any(rest.startswith("cs2demo") for kind, rest in links if kind == "match"), links


def test_overwatch_career(crawled):
    """Overwatch: role ranks with their history, a row per session, and hero pages with their own sessions."""
    page = crawled["/api/games/battlenet%3AOverwatch"][1]
    career = next(p for p in page["panels"] if p["title"] == "Overwatch career")
    assert [t["label"] for t in career["tiles"][:3]] == ["Tank rank", "Damage rank", "Support rank"], career["tiles"]
    assert any(len(s["points"]) >= 2 for s in career["timeline"]["series"]), career.get("timeline")
    sessions = next(p for p in page["panels"] if p["title"].startswith("Overwatch sessions"))
    assert sessions["tables"][0]["rows"], sessions
    heroes = [d for p, (s, d) in crawled.items() if p.startswith("/api/games/battlenet%3AOverwatch/detail/")]
    assert heroes and all(d["icon"] for d in heroes), [d.get("title") for d in heroes]
    assert any(p["tables"][0]["rows"] for d in heroes for p in d["panels"] if p["title"].startswith("Each time"))


def test_league_champion_page_has_opgg(crawled):
    pages = [d for p, (s, d) in crawled.items() if "/detail/" in p and p.startswith("/api/games/riot%3Aleague") and s == 200]
    assert pages
    opgg = [p for d in pages for p in d.get("panels") or [] if p.get("title", "").startswith("OP.GG on")]
    assert opgg and opgg[0].get("tables"), [p.get("title") for d in pages for p in d.get("panels") or []]


def test_coach_conversations_name_their_models(crawled):
    turns = [t for p, (s, d) in crawled.items() if p.startswith("/api/coach/conversations/") for t in d.get("turns") or []]
    models = {t.get("model") or "" for t in turns}
    assert any("claude" in m for m in models) and any("gpt" in m for m in models), models


def test_actions_need_setup_not_crash(demo):
    """What the demo can't do (no Claude key, no prime-agent, no PC) is refused with a message, never a 5xx."""
    for path, body in (("/api/coach/ask", {"game_id": "riot:valorant", "question": "How am I doing?"}),
                       ("/api/coach/ask", {"game_id": "riot:valorant", "question": "Hi", "model": "openai-codex/gpt-5.5"}),
                       ("/api/games/riot%3Avalorant/tips/refresh", {}),
                       ("/api/games/riot%3Avalorant/improve/review", {}),
                       ("/api/games/steam%3A1245620/kb/refresh", {}),
                       ("/api/games/riot%3Avalorant/sync", {})):
        status, data = demo.get(path, body)
        assert status in (200, 400, 404, 409), (path, status, data)


def test_no_server_errors_logged(crawled, demo):
    log = demo.log.read_text(encoding="utf-8")
    assert "Traceback" not in log, log[-4000:]


def test_the_demo_says_it_is_one(demo):
    """The dashboard's demo note, and the coach falling back to the Claude API (there's no prime-agent in the demo)."""
    o = demo.ok("/api/overview")
    assert o["demo"] is True and o["run"].startswith("uvx --from git+https://github.com/"), o.get("run")
    assert o["setup"]["played"] and not o["setup"]["claude"], o["setup"]
    h = demo.ok("/api/settings")["harness"]
    assert (h["setting"], h["backend"], h["prime_agent"]) == ("auto", "anthropic", False), h
