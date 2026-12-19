# Setup

How to install and run Game Tracker: the demo, everything on your gaming PC, or the server on a home server.

## Get started

One command each, with [uv](https://docs.astral.sh/uv/) (it fetches a Python that fits by itself):

```bash
# Try it on any computer: the dashboard with made-up data
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker demo

# Track your games: run it on your Windows gaming PC (server, tracker and coach, then the dashboard opens)
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker

# Or keep the dashboard and the coach on a home server (from a copy of this repository; see below)
docker compose up -d
```

Install uv first if you don't have it. On Windows, in PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`. On macOS and Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`.

The first run downloads what Game Tracker needs. On Windows that's about 150 MB (mostly the readers for CS2 demos and Deadlock and VALORANT replays, which the tracker uses; the demo installs them too), so give it a minute or two. On macOS and Linux it's under 10 MB. Later runs start straight away.

The `git+` address needs git. Without it, use the zip of the code instead: `uvx --from https://github.com/HuNtErJ1324/game-tracker/archive/refs/heads/main.zip gametracker`. From git, uvx checks for a newer version each time it starts; from the zip, add `--refresh` after `uvx` to get one.

Nothing needs a key or an account until you use the Claude features (see [Quick start](#quick-start-everything-on-your-gaming-pc)). On a Mac or Linux machine, which can't track games, `gametracker` with no command opens the demo and says how to track from a Windows PC; once that machine holds a tracker's data (you ran `gametracker server` there), it starts the server instead.

## Try the demo

```bash
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker demo
```

This opens the dashboard at <http://localhost:8788> with a made-up library, five weeks of play sessions, matches in VALORANT, CS2, League of Legends and Deadlock with their round and match replays, an Overwatch career with its hero pages, plus death reviews, improvement tips on the game pages, OP.GG-style advice on the League champion pages, and a few coach conversations on Claude and GPT models. Every name and number is invented, including the OP.GG figures; the CS2 replays are on a made-up map. Each page says it's the demo. `--port N` picks another port, `--no-browser` doesn't open one.

The demo runs the server only. It doesn't scan your PC or start the tracker, and the server makes no internet requests: it refuses any connection that isn't to this machine. Your browser still loads cover art, icons and VALORANT minimaps from the stores', Riot's, Blizzard's, valorant-api.com's and deadlock-api.com's public image servers. Its data goes to a temp folder that's deleted when you stop it with Ctrl+C. Set `GAMETRACKER_DATA` to keep it somewhere else; the demo refuses a folder that already holds other data. API keys in your environment are ignored, so the coach says it isn't set up.

From a copy of the repository, `uv run gametracker demo` (or `pip install -r requirements.txt`, then `python -m gametracker demo`) does the same.

## Quick start (everything on your gaming PC)

1. Run `uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker` (see [Get started](#get-started)). It starts the server, the tracker and the coach in one process and opens the dashboard at <http://localhost:8787>. The Overview lists what's left to set up until your first session is tracked. Or, from a copy of the repository, double-click **`start.bat`**: it runs through uv when uv is installed, and otherwise sets up its own Python packages in `%LOCALAPPDATA%\GameTracker\venv` with your Python 3.11 to 3.14.
2. Open **Settings** and fill in what you want to use (all optional):
   - **Claude API key** for the coach, improvement tips, death reviews and guide notes: create one at <https://console.anthropic.com> (Settings > API keys). Paste it into the dashboard, not into a chat. You can also set the `ANTHROPIC_API_KEY` environment variable instead. The coach runs through prime-agent when it's installed and asks the Claude API directly otherwise (see [Coach harness](coach.md#coach-harness)).
   - **Overwatch BattleTag** (`Name#1234`). In Overwatch, set Options > Social > Career Profile Visibility to **Public**.
   - **YouTube API key** for the guides knowledge base.
3. Play something. The Overview page shows a live session timer, and stats sync on their own when you finish.

Requires Windows for the tracker, and Python 3.11 to 3.14 (uv fetches one). The tracker reads the process list, launcher files and the game clients' local APIs. It never touches game memory or sends input to a game, so anti-cheat isn't involved.

**Data folder.** It's printed when the tracker starts. Run with uvx, it's `%LOCALAPPDATA%\GameTracker\data` on Windows, `~/Library/Application Support/GameTracker` on macOS and `~/.local/share/gametracker` on Linux (or `$XDG_DATA_HOME/gametracker`). Run from a copy of the repository (`start.bat`, `uv run`), it's `data\` next to the code, as it always was. `GAMETRACKER_DATA` overrides both.

## Run the server on a home server (Tailscale)

The tracker has two parts:

| Part | Runs on | Does |
|---|---|---|
| **agent** | your Windows gaming PC (it must) | scans launchers, watches processes, reads the Riot and League clients, Steam's local files, CS2's game state and demos, and (if they're on) your game inputs and NVIDIA App recordings, then reports to the server |
| **server** | anywhere: the PC itself, or your home server | database, dashboard, Claude coach, death reviews, guides knowledge base |

`gametracker` (or `start.bat`) with no command runs both on the PC. To move the server to your home server:

**On the home server** (Docker, from a copy of this repository):

```bash
git clone https://github.com/HuNtErJ1324/game-tracker && cd game-tracker
docker compose up -d
tailscale serve --bg 8787
```

This runs two containers from one image built from the Dockerfile: the server, and the coach with [prime-agent](coach.md#coach-harness) already installed in it. `tailscale serve` publishes the dashboard on your tailnet with HTTPS at `https://<server-name>.<your-tailnet>.ts.net`. Only your tailnet devices can reach it, and the container itself only listens on the server's loopback. Everything is stored in `./data`. After a `git pull`, run `docker compose up -d --build` to rebuild.

Settings go in a `.env` file next to `docker-compose.yml`, all optional:

- `TZ=Europe/Berlin`: your timezone, so "today" and session days line up. It defaults to UTC.
- `PORT=8800`: the port on the server's loopback (default 8787; `tailscale serve` then needs the same one).
- `PUID=1000` and `PGID=1000`: the user the containers run as (`id -u`, `id -g`), so `./data` stays yours. The containers start as root only to hand that user the folders Docker creates.
- `ANTHROPIC_API_KEY=...`, or paste the key into Settings in the dashboard.
- `GAMETRACKER_DEMO_IF_EMPTY=1`: show the demo's made-up data while `./data` holds no data of its own. To start tracking for real afterwards, stop the containers, delete `./data`, set it back to 0 (or remove it) and start them again: the server refuses to track on top of the demo's data.

Without Docker it's the same command as on the PC: `uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker server` (it binds to 127.0.0.1 by default), then `tailscale serve --bg 8787`.

**On the gaming PC:** open the server's dashboard, go to Settings > *Run the server elsewhere* > **Show agent command**, and run what it shows:

```bat
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker agent --server https://homeserver.your-tailnet.ts.net --token <agent token>
```

From a copy of the repository, `start.bat agent --server ... --token ...` does the same. The server URL and token are saved in the data folder, so after that the same command without `--server` and `--token` (or `start.bat agent`) is enough. If the server is unreachable, the agent keeps sessions and stats in `agent_outbox.json` in its data folder and sends them once it reconnects.

### Start with Windows

From a copy of the repository (`git clone`, or download and unpack the [zip](https://github.com/HuNtErJ1324/game-tracker/archive/refs/heads/main.zip)), press Win+R, type `shell:startup`, and put a shortcut there to:

- `start-hidden.vbs` to run everything on this PC, or
- `start-hidden.vbs agent` to run only the tracker, reporting to your home server.

It runs with no window and logs to `data\gametracker.log`.
