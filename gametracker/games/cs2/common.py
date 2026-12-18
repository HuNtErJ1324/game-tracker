"""What the CS2 modules share: ids, mode and map names, where the game keeps its config."""
import os

from ..providers import steam

APPID = "730"
GAME_ID = f"steam:{APPID}"


MODES = {"competitive": "Competitive", "premier": "Premier", "casual": "Casual", "deathmatch": "Deathmatch",
         "scrimcomp2v2": "Wingman", "gungameprogressive": "Arms Race", "survival": "Danger Zone", "custom": "Custom"}


def map_name(raw):
    raw = (raw or "?").split("/")[-1]
    for prefix in ("de_", "cs_", "ar_", "dm_"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    return raw.replace("_", " ").title()


def cfg_dir():
    """CS2's cfg folder on this PC (where GSI configs go; downloaded demos sit next to it), or None."""
    root = steam.install_dir(APPID)
    d = os.path.join(root, "game", "csgo", "cfg") if root else None
    return d if d and os.path.isdir(d) else None
