# Game Tracker

A self-hosted game tracker for Windows gaming PCs, with stats per game and an AI coach. It's for players who want their library, sessions, matches and what to work on next in one dashboard of their own.

![Overview: the last game played, recent games, the last 14 days and this week](docs/gametracker-overview.webp)

| | |
|---|---|
| ![VALORANT page: improvement tips, the coach, rank, agents, maps and recent matches](docs/gametracker-game.webp) | ![A League of Legends match: the map, what happened and each team's gold](docs/gametracker-league-match.webp) |

- **Finds and tracks your games**: Steam, Riot, Epic, Battle.net, EA, Ubisoft, GOG and Xbox/Game Pass, with cover art and every play session.
- **Stats per game**: match history and replays for VALORANT, CS2, League of Legends and Deadlock, Overwatch career stats, and Steam achievements.
- **Improvement tips**: every game page keeps the few things most worth working on, updated from your data after each match or session.
- **Death reviews**: in VALORANT and CS2, habit stats and an AI review of every death, with one or two focus habits at a time.
- **An AI coach**: on every game and match page, it says what to work on from your matches, or what's next in story games.
- **Guides knowledge base**: finds YouTube guides that fit you and boils each one down to short notes linked to the exact moment.

## Quick start

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/) (it fetches a Python that fits by itself) and [git](https://git-scm.com/downloads).

```bash
# Try it on any computer, with made-up data
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker demo

# Track your games: run it on your Windows gaming PC
uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker
```

The demo opens <http://localhost:8788> with made-up data and touches none of your accounts; on your gaming PC the dashboard opens at <http://localhost:8787>. Press Ctrl+C to stop either one.

## Learn more

- [Features](docs/features.md): every screenshot, what each game tracks, and where the numbers come from.
- [Setup](docs/setup.md): the demo, your gaming PC, a home server over Tailscale, starting with Windows.
- [Coach](docs/coach.md): how the coach runs and which models it can use.
- [Privacy](docs/privacy.md): what's recorded and what leaves your machines.
- [Command line](docs/cli.md): every command and option.
- [Development](docs/development.md): code layout, tests and adding a game.

## License

MIT. See [LICENSE](LICENSE). Stats and game data come from the sources credited in [Where the numbers come from](docs/features.md#where-the-numbers-come-from).
