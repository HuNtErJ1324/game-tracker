# Development

How the code is laid out, how to run the tests, and how to add a game.

## Layout

```text
gametracker/
  __main__.py       command line (the `gametracker` command)
  datadir.py        where the data folder is
  config.py         settings in config.json in the data folder (keys can come from the environment)
  games/            one plugin per game; the rest of the tracker only knows the interface
    base.py           the GamePlugin interface (and the sink plugins write to)
    providers/        what one launcher's games share: riot.py (RiotGame), steam.py (SteamGame)
    valorant/         api, content, summary, rounds, evidence, keybinds, tracks, replay_file, movement, find_build, replay, paths, stats, panels, coach
    cs2/              gsi (live tracking), demo, tracks, matches, radar, panels, coach
    deadlock/         api, content, summary, replay, panels, coach
    league/           common, content, lcu (League client), live (in-game feed), replay (.rofl files), moves (their movement), inventory (their purchases), summary, opgg (OP.GG's builds and matchups), panels, coach
    overwatch.py  steam_achievements.py
  detect.py         launcher scanners (Steam, Riot, Epic, Battle.net/EA/Ubisoft, GOG, Xbox)
  tracker.py        process matching -> sessions
  agent.py          PC side: scan, track, sync, report (with offline outbox)
  inputs.py         PC side: movement/shooting timing while a game is in front
  capture.py        PC side: video evidence through the NVIDIA App
  server.py         HTTP server: dashboard API + agent API
  db.py             SQLite schema and queries
  vdf.py            Valve KeyValues files (text and binary)
  net.py            HTTP helpers, a cache for static game data, and the demo's offline switch
  art.py            cover and hero art (Steam, Epic, Microsoft Store)
  improve.py        habit stats and Claude death reviews
  tips.py           the always-current improvement tips on each game's page
  coach.py          coach (Claude or GPT through prime-agent, or the Claude API; spoiler levels)
  coach_runner.py   prime-agent runner (the coach container)
  coach_tools.py    tools the coach agent gets in its workspace
  kb.py             guides knowledge base
  captions.py       YouTube captions, paced on the PC
  demo/             demo mode: made-up sessions and matches for every game above, and slim copies of the static game data it needs
  web/              dashboard (vanilla HTML/CSS/JS, no build step)
    js/               one script per page or area
    games/            each game's match page
tests/              the demo smoke test, the command line, the coach harness, the offline switch and the coach's own prime-agent home
docs/               these docs and the screenshots
pyproject.toml      the package (what uvx installs); requirements.txt has the same dependencies
Dockerfile, docker-compose.yml, docker/   server and coach containers (docker/ has the entrypoint, which drops root, and the `gametracker` command in them)
start.bat, start-hidden.vbs      Windows launchers
.github/workflows/  the tests on Linux and Windows
```

## Tests

```bash
uv run pytest
```

(or `pip install -r requirements.txt pytest` and `python -m pytest`). GitHub Actions runs them on Linux and Windows with Python 3.11 and 3.14. The smoke test starts the demo on a free port (set `GAMETRACKER_TEST_PORT` to choose it), with no API keys and no internet, and opens every page and API the dashboard uses (every game, every match including the VALORANT, CS2, League and Deadlock replays, details, tips, the improve and guides pages, settings and the coach); any server error fails it. The others check what `gametracker` starts on each system and where it keeps its data, which harness the coach picks, that the demo's offline switch stops every outbound connection, and that without Docker the coach keeps prime-agent's files in its own home, never in yours.

## Adding a game

A game is a module or folder in `gametracker/games/` that defines `PLUGIN`, an instance of `GamePlugin`
(`games/base.py`) or of a provider class: `RiotGame` (set `product`) or `SteamGame` (set `appid`). Nothing else needs
editing; the registry finds it.

- On the gaming PC the tracker calls `sync(game, sink)` after sessions (and `start`, `live`, `recording_state` if you
  define them). `sync` hands snapshots and matches to the sink.
- On the server it calls `panel`, `modes`, `detail`, `coach_context` and `match_context`, which read from the database
  and return plain data the dashboard already knows how to draw.
- Class attributes switch on the shared features: `competitive`, `exe_names`, `reads_inputs`, `records_matches`,
  `death_reviews`, `data_notes`.
- A match page of its own is one script in `web/games/` that registers under the plugin's `match_view`.

`games/steam_achievements.py` is the smallest complete example; `games/league/` is a full one with its own match page (`web/games/league.js`).
