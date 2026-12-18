"""Where the tracker keeps its data. Kept apart from config.py, which settles the folder when it's first imported:
the command line and the demo look here first, before anything reads or writes data."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_MARKER = ".gametracker-demo"  # in a folder the demo filled with made-up data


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
