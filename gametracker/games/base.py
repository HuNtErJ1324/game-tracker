"""The interface every game plugin implements.

The tracker core (agent, server, coach, improvement reviews, video capture) knows nothing about any one game. It
finds the plugins for a library game through the registry in `gametracker.games` and talks to them only through
`GamePlugin`. A plugin is free to use the core's services (`db`, `net`, `inputs`, `capture`, ...); the core never
imports a plugin's modules.

A plugin has two halves, because the tracker does:

- The gaming PC (agent) calls `start`, `playing`, `sync`, `wants_sync`, `live` and `recording_state`, and reads the
  scheduling flags.
  `sync` writes what it found through a sink (see `Sink`).
- The server calls `modes`, `panel`, `detail`, `coach_context`, `match_context` and the ingest hooks. Those read
  from the database.

Plugins for one launcher's games usually extend a provider class instead of this one: `providers.riot.RiotGame`,
`providers.steam.SteamGame`. Those add what the launcher's games share (how the game is identified, the local
client API, Steam's stats cache).

Panels are plain data the dashboard renders generically:
    {"title", "tiles": [{label, value, sub, tone, icon}], "tables": [{title, columns, rows}], "notes": [str], ...}
Table cells are strings/numbers or {"text", "tone", "icon"} or {"ts": unix}; tone is "good" | "bad" | None.
"""


class Sink:
    """What `GamePlugin.sync` writes to: the agent's connection to the server. Listed here for reference; the
    agent's `ServerClient` is the implementation."""

    settings = {}      # server-side settings the PC needs (BattleTag, Steam Web API key)
    can_patch = False  # whether the server applies `patch` (older servers drop them)

    def snapshot(self, game_id, kind, data):
        """Point-in-time stats (a rank, a career profile). Stored only when it changed."""

    def match(self, match_id, game_id, ts, data):
        """One finished match. `data["v"]` is the summary version; a higher one replaces a stored match."""

    def patch(self, match_id, game_id, fields):
        """Add top-level fields to a match the server already has."""

    def known_matches(self, game_id, min_v=None):
        """Ids already stored (with min_v: only those stored in at least that summary version)."""


class GamePlugin:
    # ---------------- identity ----------------
    key = ""             # short id, e.g. "valorant": names its panels and its sync status
    title = ""           # heading of its main panel
    name = ""            # the game in prose, e.g. "VALORANT" (defaults to title)
    game_id = None       # the one library game this plugin is for; None when `applies` matches several
    order = 100          # where its panels go on a game's page: lower first
    competitive = False  # the coach talks about improving at it, not about story progress

    def applies(self, game):
        """Whether this plugin has anything for a library game ({"id", "source", "name", "install_dir", "extra"})."""
        return self.game_id is not None and game.get("id") == self.game_id

    # ---------------- gaming PC ----------------
    exe_names = ()              # when the game's folder also hosts a launcher: only these count as playing
    sync_on_start = False       # take a baseline when a session starts
    sync_delays = (30,)         # seconds after a session ends to sync (can be several)
    sync_while_playing = False  # also sync every auto_sync_minutes during a session
    reads_inputs = False        # log movement and shooting keys while the game is in front (see inputs.py)
    records_matches = False     # video evidence records whole matches, driven by `recording_state`

    def playing(self, game, pids):
        """Whether the game's running processes (`pids`) mean you're playing it. True counts it as play, False doesn't
        (League also starts the game to show a replay), None means it can't tell yet: the tracker asks again each
        look for a couple of minutes, then counts it. Asked again only when the processes change."""
        return True

    def start(self):
        """Called once when the agent starts: set up anything that runs in the background. Returns a status line
        for the log, or None."""
        return None

    def wants_sync(self, game):
        """Asked about once a minute for every library game the plugin applies to, played or not: True starts a sync
        now, outside the schedule (League: a replay you just downloaded in its client). Must be quick."""
        return False

    def sync(self, game, sink):
        """Fetch fresh data and hand it to the sink. Returns a short status string. Raise `net.Unavailable` with a
        message for the player when the source can't be reached right now."""
        raise NotImplementedError

    def live(self, game):
        """In-match data for the Now Playing card: {"headline", "details": [str]} or None."""
        return None

    def input_keys(self):
        """For `reads_inputs` plugins: more keyboard keys to record while the game is in front, {virtual-key code: name}
        (the keys you bound to abilities or weapons in that game). Asked each time the game comes to the front."""
        return {}

    def recording_state(self, game):
        """For `records_matches` plugins, asked every tick while the game runs:
        {"in_match": bool, "record": bool, "label": "VALORANT competitive match", "info": {...}}, or None when it
        can't tell right now. A recording starts when `record` turns true and stops when `in_match` turns false."""
        return None

    # ---------------- server: dashboard ----------------
    match_view = None  # which match page the dashboard draws for this game's matches (see web/games/)

    def modes(self, game):
        """Game modes the panels can be split by: [{key, label, count, default?}]. The first plugin of a game that
        has any gets `panel(game, mode)` called with the chosen one."""
        return []

    def panel(self, game, mode=None):
        """One panel or a list of them."""
        raise NotImplementedError

    def detail(self, game, key):
        """A sub-page of the game (e.g. one Overwatch hero): {title, icon, sub, facts, panels} or None."""
        return None

    def match_extra(self, match_id, data):
        """More for a match's page than the stored match holds (e.g. movement kept as its own record). It reaches
        the page as `extra`. None when there is nothing."""
        return None

    def routes(self):
        """Static files this plugin serves: {"/prefix/": fn(name) -> local path or None}, for GET /prefix/<name>.png."""
        return {}

    def server_start(self):
        """Called once when the server starts (e.g. to fetch static assets in the background)."""

    # ---------------- server: coach and reviews ----------------
    death_reviews = False  # its matches carry per-death facts the improvement loop reviews (see improve.py)
    data_notes = ""        # what this plugin stores, for the coach agent's workspace notes (AGENTS.md)

    def coach_context(self, game):
        """Compact text summary of the player's stats, handed to Claude."""
        return ""

    def match_context(self, data):
        """Detailed text of one stored match, for a coach conversation about it."""
        return ""

    def reference_links(self, game):
        """Outside pages the improvement tips may link to besides the guides knowledge base (League: OP.GG's page for
        a champion in its coach text). Must be quick: no network."""
        return []

    # ---------------- server: ingest ----------------
    kept_match_fields = ()  # fields a re-sent match keeps from the stored copy when the new one lacks them

    def matches_ingested(self, matches):
        """Called after matches of this plugin's game were stored (e.g. to merge two records of the same match)."""


def fmt_duration(sec):
    sec = int(sec or 0)
    h, m = divmod(sec // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"
