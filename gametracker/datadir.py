"""Where the tracker keeps its data. Kept apart from config.py, which settles the folder when it's first imported:
the command line and the demo look here first, before anything reads or writes data."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_MARKER = ".gametracker-demo"  # in a folder the demo filled with made-up data
# The folders docker-compose.yml mounts into the coach container. The coach fills the first two (its prime-agent home
# and its workspace) as soon as it starts; the tracker writes the last two (its database snapshot, death frames).
COACH_MOUNTS = ("coach-home", "coach-workspace", "snapshot", "frames")
COACH_OWN = COACH_MOUNTS[:2]


def in_checkout():
    """Whether this runs from a copy of the repository (start.bat, `uv run`), not installed as a package (uvx)."""
    return any(os.path.exists(os.path.join(ROOT, m)) for m in ("pyproject.toml", ".git"))


def find():
    """GAMETRACKER_DATA if set; data/ next to the code when it runs from a copy of the repository (start.bat,
    `uv run`), as it always has; otherwise, when it's installed as a package (uvx), a folder of your own:
    %LOCALAPPDATA%\\GameTracker\\data, ~/Library/Application Support/GameTracker or $XDG_DATA_HOME/gametracker."""
    if os.environ.get("GAMETRACKER_DATA"):
        return os.path.abspath(os.environ["GAMETRACKER_DATA"])
    if in_checkout():
        return os.path.join(ROOT, "data")
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local"), "GameTracker", "data")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "GameTracker")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "gametracker")


def has_data(folder):
    """Whether a folder holds a tracker's own data. The demo's made-up data doesn't count."""
    return (not os.path.exists(os.path.join(folder, DEMO_MARKER))
            and any(os.path.exists(os.path.join(folder, f)) for f in ("gametracker.db", "config.json", "agent.json")))


def demo_may_fill(folder):
    """Whether the demo may put its made-up data in this folder: it doesn't exist yet, an earlier demo filled it, or
    it holds nothing but empty folders and the coach container's own home and workspace. With Docker those are there
    from the start: Docker makes the coach's mount folders, and the coach, started alongside the server, fills its
    home and workspace at once. Anything else is someone's data, which the demo never touches."""
    if not os.path.isdir(folder) or os.path.exists(os.path.join(folder, DEMO_MARKER)):
        return True
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not os.path.isdir(path) or (name not in COACH_OWN and not _empty(path)):
            return False
    return True


def _empty(folder):
    try:
        return not os.listdir(folder)
    except OSError:  # can't look inside: not ours to fill
        return False
