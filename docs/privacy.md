# Privacy

What Game Tracker stores, what it records on the gaming PC, and what leaves your machines.

Everything is stored in the [data folder](setup.md#quick-start-everything-on-your-gaming-pc) (`data/` next to the code in a copy of the repository or with Docker, a folder of your own with uvx, or `GAMETRACKER_DATA`): the SQLite database, `config.json` (which includes any keys you enter), the coach's folders and, on the gaming PC, the agent's own files.

## Key presses and mouse

While **Read my movement and shooting** is on (Settings > Improvement reviews; it's on by default), the agent records some of your input, and only while VALORANT or CS2 is the window in front:

- these keys going down and up: W, A, S, D, Ctrl, Shift, Space, C, Q, E, X and 1 to 4;
- the left and right mouse buttons going down and up;
- mouse movement, added up every 25 ms;
- when that game gains or loses focus.

Each entry has a millisecond timestamp. No other key is recorded, so nothing you type can be read back, and nothing at all is recorded while another window is in front. It uses Windows Raw Input in passive mode on an invisible window: nothing is hooked or injected, and no input is ever sent anywhere.

The logs stay on the gaming PC, in `inputs\` in its data folder (one file per hour), and are deleted after 14 days. They never leave the PC. Only small summaries go with each VALORANT match to the server: the clock offset, counts of how you opened fights, whether you fired and moved before each death, and your ability cast times per round. Those summaries reach Claude in death reviews and coach answers. Turn the setting off and nothing is recorded.

## Video

Video evidence is off until you turn it on. Then the NVIDIA App records VALORANT matches and saves CS2 Instant Replays into its own video folder. The PC cuts six frames per death (plus the combat report in VALORANT) and deletes the video (and any recording no match claims within 12 hours). Only the frames go to the server, which keeps them in `frames` in its data folder for 120 days.

## What leaves your machines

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
- **Your browser** loads the dashboard's fonts from Google Fonts and images from the stores', Riot's, Blizzard's, valorant-api.com's and deadlock-api.com's image servers.
- **Between your machines**: the agent sends the server your PC's hostname, the games it found (with install folders), your sessions and stats, death frames and guide captions. With Tailscale that traffic stays on your tailnet.

The agent talks to the server with a shared token. Dashboard write requests need a custom header, and unknown hostnames are rejected, so other websites can't drive it from your browser. In Docker the coach container only sees its own folders and, read-only, the database snapshot and the death frames. Without Docker, prime-agent runs as an ordinary process under your account.
