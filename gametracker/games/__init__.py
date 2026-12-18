"""Game plugins and the registry the tracker core finds them through.

Every module or package in this folder that defines `PLUGIN` (a `base.GamePlugin` instance) is a plugin: adding a
game means adding a folder here, nothing else. See base.py for the interface and providers/ for the Riot and Steam
base classes.
"""
import importlib
import pkgutil
import threading

from .base import GamePlugin, fmt_duration

__all__ = ["GamePlugin", "fmt_duration", "all_plugins", "plugins_for", "for_game_id", "is_competitive", "strict_exes"]

_SKIP = {"base", "providers"}
_plugins = None
_lock = threading.Lock()


def all_plugins():
    """Every plugin, in page order."""
    global _plugins
    with _lock:
        if _plugins is None:
            found = []
            for mod in pkgutil.iter_modules(__path__):
                if mod.name in _SKIP or mod.name.startswith("_"):
                    continue
                plugin = getattr(importlib.import_module(f"{__name__}.{mod.name}"), "PLUGIN", None)
                if isinstance(plugin, GamePlugin):
                    found.append(plugin)
            _plugins = sorted(found, key=lambda p: (p.order, p.key))
        return _plugins


def plugins_for(game):
    """The plugins with something for a library game, in page order."""
    return [p for p in all_plugins() if p.applies(game)]


def for_game_id(game_id):
    """The plugin written for one game id (not the generic ones that match many games), or None."""
    return next((p for p in all_plugins() if p.game_id is not None and p.game_id == game_id), None)


def is_competitive(game):
    return any(p.competitive for p in plugins_for(game))


def strict_exes():
    """{game id: [exe names]} for games where only those processes count as playing."""
    return {p.game_id: list(p.exe_names) for p in all_plugins() if p.game_id and p.exe_names}
