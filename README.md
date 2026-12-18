# Game Tracker

A personal, self-hosted game tracker with a Claude coach. It:

- **Finds your installed games**: Steam (all library folders), Riot (VALORANT, League, TFT), Epic, Battle.net, EA, Ubisoft, GOG and Xbox/Game Pass, with cover art from the stores. A game you install later shows up within a couple of minutes.
- **Notices what you're playing** by watching running processes, and records each session.
- **Imports your history**: Steam's own playtime and last-played dates come in on the first scan.
- **Tracks stats where they exist**:
  - VALORANT: rank and RR, every act's record, and for each match K/D/A, ACS, ADR, HS%, first kills, the full scoreboard, the economy and every round (buys, kill feed, abilities). Each match still in Riot's recent history gets a top-down replay of every round: Riot records where all ten players stood and faced at each kill, plant and defuse, and the page routes each player along the map's corridors in between (drawn faded, since that part is estimated). If you download a match's replay in the game, the tracker reads it for all ten players' utility (what, where, when), ultimates and ult orbs, which the round replay draws. On game patches it knows how to read (13.10 and 13.11 so far), it also reads everyone's movement out of the replay: the round replay then shows exact positions and facing eight times a second instead of estimates, and the coach gets the way each player went through every round. Riot scrambles that movement differently on each patch, so a replay from a patch the tracker doesn't know keeps the estimated version (see VALORANT under "Where the numbers come from"). Otherwise the coach gets where everyone stood at the key moments of each round.
  - Counter-Strike 2: every match round by round while you play (side, buy, kills, damage, money), plus Steam's lifetime stats. If you download a match's demo in the game (Watch > Your Matches), the tracker reads it for the full scoreboard, where each of your kills and deaths happened, your utility, and a top-down replay of every round: all ten players moving, with view direction, health and weapon, shots, grenade flights, smokes and fires, and the bomb.
  - League of Legends: ranks and LP per match, champion mastery, and every match in full: all ten players' scoreboards, items, runes and spells, bans, and Riot's minute-by-minute timeline. From that the tracker works out everyone's role and your lane opponent, your gold, CS and XP against them at 5/10/15/20 minutes, where and to whom you died and how many of each team were in the fight, the team fights and what each side took after them, and every dragon, grub, herald, Baron and tower. Each match page has a map you can play and scrub (everyone's position each minute, kills where they happened, towers and epic monsters as they fall), each team's gold over time, your lane against your opponent, your build and the scoreboard. While you play, the tracker also reads the game's own live feed for the Now Playing card and keeps a log of everyone's purchases, your skill order, unspent gold and time dead, which the League client's match history leaves out; those parts exist only for matches played while the tracker runs (purchases also come from a replay you download). A replay you download in the League client (the download button in its match history) is read within a minute or so while the client is open and no match or replay is showing, or else after your next match: it gives Riot's own role for each player, the moment each player reached each level (you against your lane opponent), how long each death lasted for all ten, and end-of-game fields the client's match history leaves out (pings by kind, casts of each ability and summoner spell, control wards placed, monsters taken in each jungle, turret plates, time dead, damage to epic monsters, shields and heals on teammates). On game patches it knows how to read (16.23 so far, and later patches that are scrambled the same way), it also reads everyone's movement out of the replay: the match page's map then shows all ten champions moving every half second with short trails instead of once a minute, along with every minion and jungle monster from when it appears to when it dies (a toggle hides them), and the coach gets the way each of the ten went through the match and every jungle camp taken (when, and which champion was nearest). On those patches it also reads every player's purchases out of the replay, to the second: your build then comes from the replay, the match page lets you pick anyone else's purchases (your lane opponent's first), and the coach gets them all. For each match the coach reads everything the tracker has on all ten players: their full stats (damage by type, damage taken, towers, gold spent, CC, streaks, firsts, all six runes), purchases, gold, CS and level every two minutes, where each one was, every kill in the match with who helped and where, and from a replay their casts, pings, level-up times and death timers. Flashes, dashes and teleports travel in other packets, so a champion jumps to where it is at its next move after one. Champion pages show your runes, builds, skill order and matchups on each champion. For advice from the League sites players use, the tracker asks [OP.GG](https://op.gg) for its current build for each champion you play (runes, summoner spells, starting item, boots, first three items, skill order, with how often each is played and won in Emerald+ ranked games this patch), the champion's win rate against its 20 most common opponents, and its tip for each match's lane matchup. Champion pages show OP.GG's build next to what you actually pick and how the champion does against the opponents you met; the tips and the coach get the same comparison for your most played champions and for each match, and a tip built on it links to the OP.GG page. The coach can also look up any other champion or matchup on OP.GG while answering.
  - Overwatch: role ranks, career stats per hero (with a page per hero), a per-session breakdown, and rank history.
  - Deadlock: every match with all twelve players' scoreboards and builds, the soul graph, your build order, each death (who, where, how many of each team were nearby) and the team fights. Each match page has a top-down replay you can play and scrub, drawn from everyone's recorded movement. The tracker also downloads each match's replay file from Valve, reads who damaged whom and what you used around your deaths and fights, and deletes it. Match data comes from the community service [deadlock-api.com](https://deadlock-api.com), which is asked for your Steam account's matches; a match it hasn't listed is picked up once you open it in the game (Profile > Match History).
  - Steam achievements for any Steam game, with unlock dates and global rarity.
- **Keeps improvement tips on every game page, always up to date.** After each match, play session, stats change or edit to your notes, Claude rewrites the game's tips from everything the tracker has on you there (your recent matches and the latest one in full, death reviews and focus habits, achievements, playtime, notes, guide notes): the few things most worth working on now, each with the evidence from your data, what to do next game, and a guide link when your knowledge base has one. A tip stays while the data says it still matters, is marked as improving when it shows progress, and is dropped with a reason once it's handled; tips you mark as not useful aren't suggested again. For story games the tips are about what to do next, within your spoiler setting. Updates wait out a burst of synced matches, skip games where nothing changed, and an open page picks up a new set on its own.
- **Helps you improve** in VALORANT and CS2: habit stats from every death, a Claude review of each death, and one or two focus habits at a time, tracked match by match.
- **Has a coach** (Claude, or GPT on your ChatGPT plan) on every game and match page, and a chat page with your full conversation history. For story games it works out where you are from your achievements (order, dates, rarity), playtime and notes, then suggests what to do next, with spoiler control. For competitive games it reads your matches and tells you what to work on, and it can look up the meta on the stats sites players use.
- **Keeps a guides knowledge base** per game: it finds YouTube guides that fit you, and Claude boils each one down into short notes with links to the exact moment.

The tracker part is Windows only. The server and dashboard run anywhere Python does.

## Screenshots

All from the demo (made-up data, see below).

| | |
|---|---|
| ![Overview: the last game played, recent games, the last 14 days and this week](docs/gametracker-overview.webp) | ![Library: every installed game across launchers](docs/gametracker-library.webp) |
| ![VALORANT page: improvement tips, the coach, rank, agents, maps and recent matches](docs/gametracker-game.webp) | ![Improve page: focus habits and their trend per match](docs/gametracker-improve.webp) |
| ![A VALORANT match: the round replay and every round](docs/gametracker-valorant-match.webp) | ![A League of Legends champion page: your builds next to OP.GG's](docs/gametracker-league-champion.webp) |

## Try the demo

```bash
pip install -r requirements.txt
python -m gametracker demo
```

This opens the dashboard at <http://localhost:8788> with a made-up library, five weeks of play sessions, and matches in VALORANT, CS2, League of Legends and Deadlock with their round and match replays, plus death reviews, improvement tips on the game pages, OP.GG-style advice on the League champion pages, and a few coach conversations on Claude and GPT models. Every name and number is invented, including the OP.GG figures; the CS2 replays are on a made-up map.

The demo runs the server only. It doesn't scan your PC or start the tracker, and the server makes no internet requests: it refuses any connection that isn't to this machine. Your browser still loads cover art, icons and VALORANT minimaps from Steam's, Riot's, valorant-api.com's and deadlock-api.com's public image servers. Its data goes to a temp folder that's deleted when you stop it with Ctrl+C. Set `GAMETRACKER_DATA` to keep it somewhere else; the demo refuses a folder that already holds other data. API keys in your environment are ignored, so the coach says it isn't set up.

## Quick start (everything on your gaming PC)

1. Double-click **`start.bat`**. The first run sets up Python packages in `%LOCALAPPDATA%\GameTracker\venv` and then opens the dashboard at <http://localhost:8787>.
2. Open **Settings** and fill in what you want to use:
   - **Claude API key**: create one at <https://console.anthropic.com> (Settings > API keys). Paste it into the dashboard, not into a chat. You can also set the `ANTHROPIC_API_KEY` environment variable instead. If you don't have prime-agent (see [Coach harness](#coach-harness)), set **Settings > Coach > Harness** to **None**.
   - **Overwatch BattleTag** (`Name#1234`). In Overwatch, set Options > Social > Career Profile Visibility to **Public**.
   - **YouTube API key** for the guides knowledge base (optional).
3. Play something. The Overview page shows a live session timer, and stats sync on their own when you finish.

Requires Python 3.10+ on Windows. The tracker reads the process list, launcher files and the game clients' local APIs. It never touches game memory or sends input to a game, so anti-cheat isn't involved.

## Run the server on a home server (Tailscale)

The tracker has two parts:

| Part | Runs on | Does |
|---|---|---|
| **agent** | your Windows gaming PC (it must) | scans launchers, watches processes, reads the Riot and League clients, Steam's local files, CS2's game state and demos, and (if they're on) your game inputs and NVIDIA App recordings, then reports to the server |
| **server** | anywhere: the PC itself, or your home server | database, dashboard, Claude coach, death reviews, guides knowledge base |

`start.bat` with no arguments runs both on the PC. To move the server to your home server:

**On the home server** (Docker):

```bash
docker compose up -d --build
tailscale serve --bg 8787
```

`tailscale serve` publishes the dashboard on your tailnet with HTTPS at `https://<server-name>.<your-tailnet>.ts.net`. Only your tailnet devices can reach it, and the container itself only listens on the server's loopback. Put your timezone in a `.env` file next to `docker-compose.yml` (for example `TZ=Europe/Berlin`), so "today" and session days line up. It defaults to UTC.

Without Docker it's the same Python package: `pip install -r requirements.txt`, then `python -m gametracker server` (it binds to 127.0.0.1 by default), then `tailscale serve --bg 8787`.

**On the gaming PC:** open the server's dashboard, go to Settings > *Run the server elsewhere* > **Show agent command**, and run what it shows:

```bat
start.bat agent --server https://homeserver.your-tailnet.ts.net --token <agent token>
```

The server URL and token are saved, so after that `start.bat agent` is enough. If the server is unreachable, the agent keeps sessions and stats in `data\agent_outbox.json` and sends them once it reconnects.

### Start with Windows

Press Win+R, type `shell:startup`, and put a shortcut there to:

- `start-hidden.vbs` to run everything on this PC, or
- `start-hidden.vbs agent` to run only the tracker, reporting to your home server.

It runs with no window and logs to `data\gametracker.log`.

## The improvement loop (VALORANT and CS2)

After each match syncs, the server works out what happened at every one of your deaths, straight from the match data: who was alive, how far your nearest teammate and your killer were, which way you were facing, whether a teammate traded you, and how soon after your own kill you died. For CS2 this needs a downloaded demo (Watch > Your Matches); live-tracked CS2 matches have no positions.

- **Habits.** Eight habits are measured per match: dying away from your team, deaths nobody traded, getting caught looking elsewhere, dying without firing, shooting while moving, holding the trigger too long, re-peeking after a kill, and dying first. Each has a target.
- **Death reviews.** Claude (Haiku by default, a fraction of a cent per match) reviews every death of a new match in one call: which habits it shows, a one-line verdict and a one-line fix. Mark a review **Not fair** and later reviews are told to avoid the same over-call.
- **Focus habits.** You work on one or two habits at a time. The tracker picks them when the data clearly shows a problem, or you choose them. A habit counts as fixed once three matches in a row are at or under its target.

Two optional sources make the facts richer:

- **Your key presses** (on by default, see [Privacy](#privacy)). In VALORANT, lining your trigger pulls up with your kills gives the match clock. Then the tracker knows whether you fired in the last two seconds before a death, whether your last shot was on the move, and how you opened each fight. It also times your abilities from your C, Q, E and X presses (default binds), checks the count against Riot's own cast counts, and shows when you used each one every round, and whether you died before using any. CS2 gets its shooting facts from the demo instead.
- **Video evidence through the NVIDIA App** (off by default). The NVIDIA App records each VALORANT match and saves an Instant Replay when you die in CS2. The PC cuts six small frames from the last five seconds before each death (the crosshair area, the minimap and the kill feed). For VALORANT it also crops the game's combat report from the next round's buy phase: who killed you and the damage you dealt and took per enemy. Then it deletes the video and sends the frames to the server. Claude looks at them in the death reviews. They only add what the data can't show, like crosshair placement and how you peeked. The tracker talks to the NVIDIA App through its local server on 127.0.0.1, which needs the In-Game Overlay on.

## Guides knowledge base

For each game you've played in the last three weeks, once a week (or when you press **Find new guides**), the server:

1. asks Claude which YouTube searches would help you most, based on your stats or story progress,
2. searches YouTube with your YouTube API key and picks a few guides,
3. downloads their English captions, and
4. has Claude write short notes in its own words, each with a link to the moment in the video.

Only the notes and links are kept, never the transcripts. You can also paste a video link to add one guide. YouTube blocks caption downloads from most servers, so the gaming PC downloads them when it's online: at most 40 a day, a few seconds apart, and none for a day after YouTube refuses one. The coach reads the notes, and with prime-agent it can save, fix or remove notes too.

## Coach harness

The coach answers on each game page, on each match page, and on the **Coach** page, which keeps every conversation (grouped by date, searchable, with rename and delete). Each game has a current conversation; **New conversation** starts another, and each match gets its own. A conversation about **All games** covers your whole library.

By default the coach is a **prime-agent** running in its own Docker container (the `coach` service), using your Claude API key or your ChatGPT plan (see [Models](#models) below). It has continual learning and history:

- **Own home folder.** prime-agent keeps its sessions, harness memory and Python kernel in `data/coach-home`.
  This is separate from any prime-agent setup on the host; your `~/.prime` is never mounted.
- **Full data.** Before every question the tracker writes a read-only snapshot of its database to
  `data/snapshot/gametracker.db`. That shows up in the agent's workspace as `data/gametracker.db`, and the
  workspace `AGENTS.md` explains the schema, so the agent can query any match, round or session. It never sees
  `config.json`. The death frames are mounted read-only too.
- **Tools.** It can search the web (when **Let the coach search the web** is on), read web pages, and save, fix or
  remove notes in the guides knowledge base.
- **The meta.** The agent can look up everyone's numbers, not just yours, on the stats sites players use: OP.GG for
  League (any champion's build and matchups) and VALORANT (each agent's pick and win rates, per map, and the most
  played team compositions), Blizzard's hero statistics through OverFast API for Overwatch (pick, win and ban rates by
  role, map and rank), and deadlock-api.com for Deadlock (each hero's pick, win and ban rates, the items its players
  buy and when, which ability they max first and its lane matchups, around your rank). For CS2 and anything else it
  searches the web.
- **Conversations.** Each conversation resumes the same prime-agent session. The agent's long-term memory of you
  carries over between conversations.

Setup: point `PRIME_AGENT_DIR` at your prime-agent install in `.env` next to `docker-compose.yml`:

```
PRIME_AGENT_DIR=/home/<you>/.local/share/prime-agent
```

Use prime-agent 0.10.7 or later. Older builds (0.10.0 and before) don't know that the Claude 5 models can read images
(the death frames) or what they cost. Update it on the host with `prime-agent update`; the container uses the new
build from the next question on, with no restart.

The program is mounted read-only. Without Docker the server runs prime-agent itself, from `PRIME_AGENT_BIN` or your `PATH`.

prime-agent is the harness for every model, Claude and ChatGPT. **Settings > Coach > Harness > None** asks Claude models
through the Claude API directly instead, and needs nothing but the API key. That mode has no memory between
conversations and can't query the database (it gets the same summary of your data with each question), but it can use
Claude's server-side web search. ChatGPT models always run through prime-agent.

### Models

**Settings > Coach > Model** picks the coach's model, and the chat page has a picker of its own for the questions
asked there. Each answer is labelled with the model that wrote it, and a conversation can switch models between
questions (prime-agent carries the session over).

- **Claude** models use your Claude API key.
- **GPT** models use your ChatGPT plan instead of API credit, through prime-agent's `openai-codex` provider. They
  show up once the coach is signed in: **Settings > Coach > Sign in with ChatGPT** opens OpenAI's sign-in page. It
  ends on a `localhost:1455` page that doesn't load (prime-agent's sign-in expects a browser on the same machine);
  paste that page's address back into Settings. The credential goes into the coach's own prime-agent home
  (`data/coach-home/.prime/agent/auth.json`), separate from your Codex or host prime-agent sign-ins, and prime-agent
  keeps it fresh. The list of GPT models is whatever the installed prime-agent offers for the plan
  (`prime-agent model list`), so `prime-agent update` brings new ones. A model OpenAI has released that prime-agent
  doesn't list yet can go in `NEW_GPT_MODELS` in `coach_runner.py` (GPT-6.3 Astra was the first): the coach adds it
  to `models.json` in its own home until prime-agent's model catalog has it. GPT models always run through prime-agent.
  Signing in from a terminal works too: `docker compose exec coach /opt/prime-agent/bin/prime-agent`, then `/login`.

Only the coach can use GPT models: improvement tips, death reviews and the guides knowledge base still run on Claude.

## Where the numbers come from

| Game | Source | Notes |
|---|---|---|
| VALORANT | The Riot Client on your PC (your own login), which reads Riot's match-history, MMR and name services; replays you saved in the game (`.vrf` files on your PC). Names of maps, agents and ranks from [valorant-api.com](https://valorant-api.com) | **Unofficial** endpoints the game client itself uses, so they can break after any patch. Syncs while the client or game is open (every 10 min while playing, and after each session). Riot keeps your last 25 matches in full. Movement inside a replay is unscrambled with per-patch constants: 13.10's as published by the open-source [vrfkit](https://github.com/yakisoba0728/vrfkit) project, 13.11's worked out from a 13.11 replay itself (they follow the same pattern as every patch vrfkit lists) and checked against Riot's own positions; `python -m gametracker valorant-patch` does the same for later patches. Riot's terms forbid reverse engineering, so this is a grey area. The tracker only reads the replay file on your own disk after the match, never the game or its memory. A new patch is skipped until its constants are added, and its saved replays are read again then. |
| Counter-Strike 2 | Valve's Game State Integration (a config file the tracker adds to the game), Steam's local stats cache, and demos you downloaded in the game, read with [demoparser2](https://github.com/LaihoE/demoparser) | The agent writes the GSI config file into CS2's `cfg` folder once (CS2 reads it at launch) and listens on 127.0.0.1. Live tracking has no positions: the game only shares those with spectators. A demo has them for everyone, so only matches whose demo you downloaded get a round replay. Radar images and map coordinates come from [awpy-data](https://github.com/pnxenopoulos/awpy-data). |
| League of Legends | The League client on your PC (its local API, your own login; **unofficial**, so it can change with patches): profile, ranks, mastery, match history and each match's timeline; the game's Live Client Data API while you play; names and icons from Riot's [Data Dragon](https://developer.riotgames.com/docs/lol#data-dragon) and rank crests from [CommunityDragon](https://www.communitydragon.org) | Needs the League client open to sync (a couple of minutes after each match, and while you play). The client only keeps your last 20 or so matches, so play with the tracker running or sync before they drop off. Its timelines have no purchases, skill points or wards, so skill order comes from the live log the tracker keeps while you play, and purchases from that log or from the match's replay. Replays (`.rofl`) are read from the client's replay folder; their game data is scrambled differently every patch, so the tracker reads each packet's time, type and sender plus the stats block at the end, and keeps a level or death-timer reading only when it agrees with Riot's timeline. Movement is the one kind of packet it unscrambles: the packet type, a byte shift and the byte order are worked out from each replay itself (16.23's are known), and the result is kept only when every champion's decoded position agrees with Riot's own minute-by-minute positions (on 16.23, a median of 2 to 5 map units off, on a map about 15,000 wide). Which units are minions or monsters, and when each dies, comes from three more packet types whose contents stay scrambled: only their time and the unit they name are read. Those are kept only when the monster deaths line up with the dragon, Baron, Herald and grub kills in Riot's timeline (all of them in every replay tested). Purchases come from two more packet types (an item put into a slot, a slot emptied) whose item number and slot are unscrambled with constants worked out on 16.23 against the item lists the game's own Live Client Data API reported, every second, while a replay of the same match played. They're kept only when the inventories rebuilt from them hold the players' final items from the replay's stats block (93-100% of them in every replay tested). Riot's terms forbid reverse engineering, so this is a grey area. The tracker only reads the replay file on your own disk after the match, never the game or its memory. A patch that scrambles movement differently is left without it. Watching a replay or spectating also starts the game; the tracker tells those apart by the game's command line and doesn't count them as play. TFT isn't tracked. |
| OP.GG (League advice; VALORANT meta for the coach) | [OP.GG](https://op.gg)'s public MCP server (`https://mcp-api.op.gg/mcp`, the interface OP.GG publishes for apps and AI assistants), asked by the server | Two tools: its champion analysis (the champion in a role over Emerald+ ranked games on the current patch, with its pick for each part of the build) and its lane matchup guide (a tip and lane advantage for one matchup, and the champion's record against its 20 most common opponents). The matchup guide's own item and rune lists change with the opponent asked about and don't state their sample, so they aren't used. Answers are cached for 12 hours in `data/cache/opgg`. If OP.GG can't be reached, an older copy is used or the advice is left out; nothing else waits on it. The coach also asks it for VALORANT agent statistics and team compositions (competitive, current patch, all ranks together) when a question needs them. |
| Overwatch | [OverFast API](https://overfast-api.tekrop.fr), a community API over Blizzard's public career profiles | Profile must be public. Blizzard updates profiles with a delay, so session breakdowns can take ~30 min to show up. |
| Deadlock | [deadlock-api.com](https://deadlock-api.com), a community service that stores Valve's post-match records; Steam's HTTP cache on your PC for the ids of matches you opened in the game; replay files from Valve's replay servers | Deadlock has no match history on disk and no local API. deadlock-api only lists matches it has collected, so a new account's matches may not appear until you open them in the game once (Profile > Match History). Replays are a few hundred MB each: downloaded, read with [boon](https://github.com/pnxenopoulos/boon) and deleted. |
| Steam games | Steam's local achievement cache (`appcache/stats`), plus global unlock rates from the Steam Web API (no key needed) | A Steam Web API key is optional. It's only used when a game has no local cache. |
| Everything else | Playtime and sessions, plus your notes for the coach | Add a game plugin in `gametracker/games/` (see below). |

## Privacy

Everything is stored in `data/` next to the code (or in `GAMETRACKER_DATA`): the SQLite database, `config.json` (which includes any keys you enter), the coach's folders and, on the gaming PC, the agent's own files.

### Key presses and mouse

While **Read my movement and shooting** is on (Settings > Improvement reviews; it's on by default), the agent records some of your input, and only while VALORANT or CS2 is the window in front:

- these keys going down and up: W, A, S, D, Ctrl, Shift, Space, C, Q, E, X and 1 to 4;
- the left and right mouse buttons going down and up;
- mouse movement, added up every 25 ms;
- when that game gains or loses focus.

Each entry has a millisecond timestamp. No other key is recorded, so nothing you type can be read back, and nothing at all is recorded while another window is in front. It uses Windows Raw Input in passive mode on an invisible window: nothing is hooked or injected, and no input is ever sent anywhere.

The logs stay on the gaming PC, in `data\inputs\` (one file per hour), and are deleted after 14 days. They never leave the PC. Only small summaries go with each VALORANT match to the server: the clock offset, counts of how you opened fights, whether you fired and moved before each death, and your ability cast times per round. Those summaries reach Claude in death reviews and coach answers. Turn the setting off and nothing is recorded.

### Video

Video evidence is off until you turn it on. Then the NVIDIA App records VALORANT matches and saves CS2 Instant Replays into its own video folder. The PC cuts six frames per death (plus the combat report in VALORANT) and deletes the video (and any recording no match claims within 12 hours). Only the frames go to the server, which keeps them in `data/frames` for 120 days.

### What leaves your machines

- **Anthropic (Claude API)**, with your key:
  - when you ask the coach on a Claude model: that game's playtime, sessions, achievements, stats, matches, habit stats, death reviews, guide notes and your notes. With prime-agent, the agent can also query the database snapshot and look at death frames, and the answer can include web searches and pages it reads;
  - each time a game's tips update (after new matches, sessions, stats or notes; turn that off in Settings): the same kind of summary of that game;
  - after each VALORANT or CS2 match, if death reviews are on: the facts about each death, and its frames if video evidence is on;
  - for the guides knowledge base: a summary of your data for that game, and the captions of each guide it reads.
- **OpenAI**, only if you sign the coach in to ChatGPT and pick a GPT model: what the coach would send Anthropic for those questions.
- **YouTube**: the guide searches Claude chose (with your YouTube API key), and caption downloads from the PC or the server.
- **Riot**: the agent calls Riot's game servers with your own login, the same calls the game client makes, including the name service for the other players in your matches.
- **OverFast**: receives your BattleTag. The coach's hero-statistics lookups send only the filters (role, map, rank division, region).
- **OP.GG**: receives the names and roles of the League champions you play and the lane opponents you met, and VALORANT map names the coach looks up, never your account or Riot ID.
- **deadlock-api.com**: receives your Steam account ID (to list your Deadlock matches and rank), the ids of your matches, and the account IDs of the players in them (to show their names). The coach's statistics lookups send only hero ids and rank and date filters. Deadlock replays are downloaded from Valve's replay servers.
- **Steam, the Microsoft Store, valorant-api.com, Riot's Data Dragon, CommunityDragon and GitHub**: asked for public data. Cover-art lookups send your games' names or Steam app ids. The rest are achievement rarity, map, agent, champion and item names and icons, and CS2 radar images and map data (from the awpy-data releases on GitHub). With a Steam Web API key, Steam is also asked for your achievements by Steam ID.
- **Your browser** loads the dashboard's fonts from Google Fonts and images from the stores', Riot's, valorant-api.com's and deadlock-api.com's image servers.
- **Between your machines**: the agent sends the server your PC's hostname, the games it found (with install folders), your sessions and stats, death frames and guide captions. With Tailscale that traffic stays on your tailnet.

The agent talks to the server with a shared token. Dashboard write requests need a custom header, and unknown hostnames are rejected, so other websites can't drive it from your browser. In Docker the coach container only sees its own folders and, read-only, the database snapshot and the death frames. Without Docker, prime-agent runs as an ordinary process under your account.

## Command line

```text
python -m gametracker                     server + agent on this PC (what start.bat runs)
python -m gametracker server [--host H]   server only
python -m gametracker agent --server URL --token T
python -m gametracker scan                list detected games
python -m gametracker token               print the agent token
python -m gametracker demo                the dashboard with made-up data (port 8788, throwaway folder)
python -m gametracker valorant-patch [REPLAY] [--write]
                                          work out a new VALORANT patch's replay scramble (gaming PC)
python -m gametracker coach-runner        the prime-agent coach service (what the coach container runs)
  --port N  --no-browser  --log FILE
```

`GAMETRACKER_DATA` overrides the data folder.

After a VALORANT patch, saved replays from it keep the estimated movement until its scramble is known. Download one of its replays in the game, then run `python -m gametracker valorant-patch --write` in the tracker's Python (`%LOCALAPPDATA%\GameTracker\venv`). It takes the newest saved replay (or the one you name), works out the constants from that file alone in two to five minutes at low priority, checks them by decoding the whole replay (and against Riot's positions when the agent still has that match's details, i.e. it was your latest match), and adds them to `movement.py`. Commit, deploy and restart the agent, and that patch's saved replays are read again on the next sync. Given a replay from a patch already listed, it checks the listed constants instead.

## Layout

```text
gametracker/
  __main__.py       command line
  config.py         settings in data/config.json (keys can come from the environment)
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
tests/              the demo smoke test, and tests of the offline switch and the coach's own prime-agent home
docs/               screenshots
Dockerfile, docker-compose.yml   server and coach containers
start.bat, start-hidden.vbs      Windows launchers
```

## Tests

```bash
uv run --no-project --with-requirements requirements.txt --with pytest pytest tests
```

(or `pip install pytest` and `python -m pytest tests`). The smoke test starts the demo on a free port (set `GAMETRACKER_TEST_PORT` to choose it), with no API keys and no internet, and opens every page and API the dashboard uses (every game, every match including the VALORANT, CS2, League and Deadlock replays, details, tips, the improve and guides pages, settings and the coach); any server error fails it. Two more check that the demo's offline switch stops every outbound connection, and that without Docker the coach keeps prime-agent's files in its own home, never in yours.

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

## License

MIT. See [LICENSE](LICENSE).
