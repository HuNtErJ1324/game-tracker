"""Your VALORANT keybinds (gaming PC), so key presses are read as what they do in your game, not as the default keys.

VALORANT keeps the binds you changed in %LOCALAPPDATA%\\VALORANT\\Saved\\Config\\<player id>-<region>\\WindowsClient\\
BackupKeybinds.json and rewrites it each time you play: {"actionMappings": [{name, characterName, bindIndex, key, ...}]}.
An action it doesn't list is on its default key. Only the actions the tracker reads are used: the four ability slots,
the weapon slots and "last weapon".
"""
import glob
import json
import os

from ... import inputs

CONFIG = os.path.join(os.environ.get("LOCALAPPDATA", ""), "VALORANT", "Saved", "Config")
# VALORANT's action -> what the input reader calls it (see inputs.DEFAULT_BINDS), and its default key (first bind).
ACTIONS = {"Activate_GrenadeAbility": ("c", "C"), "Activate_Ability1": ("q", "Q"), "Activate_Ability2": ("e", "E"),
           "Activate_Ultimate": ("x", "X"), "Activate_Primary": ("gun", "One"), "Activate_Secondary": ("gun", "Two"),
           "Activate_Melee": ("knife", "Three"), "Activate_Spike": ("spike", "Four"), "EquipLastUsed": ("last", None)}
MOUSE = {"ThumbMouseButton": "X1", "ThumbMouseButton2": "X2", "MiddleMouseButton": "M"}
MOUSE_LABEL = {"X1": "Mouse 4", "X2": "Mouse 5", "M": "Mouse 3"}
DIGITS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")
NAMED = {"SpaceBar": 0x20, "LeftShift": 0x10, "RightShift": 0x10, "LeftControl": 0x11, "RightControl": 0x11,
         "LeftAlt": 0x12, "RightAlt": 0x12, "Tab": 0x09, "CapsLock": 0x14, "Tilde": 0xC0}  # Raw Input reports either side as one


def _vk(key):
    if len(key) == 1 and key.isalpha():
        return ord(key.upper())
    if key in DIGITS:
        return 0x30 + DIGITS.index(key)
    if key[:1] == "F" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return 0x6F + int(key[1:])
    return NAMED.get(key)


def _name(key):
    """The input log's name for a VALORANT key name, or None for keys the tracker can't record (scroll wheel...)."""
    if key in MOUSE:
        return MOUSE[key]
    vk = _vk(key or "")
    return None if vk is None else inputs.KEYS.get(vk) or f"v{vk:02x}"


def _action(name):
    """What a VALORANT action does for the reader; tolerant of names this module has never seen in a file."""
    if name in ACTIONS:
        return ACTIONS[name][0]
    if name.startswith("Activate_"):
        low = name.lower()
        return "x" if "ult" in low else "gun" if "primary" in low else "spike" if "spike" in low or "bomb" in low else None
    return None


def _file(puuid=None):
    paths = glob.glob(os.path.join(CONFIG, f"{puuid}-*" if puuid else "*", "WindowsClient", "BackupKeybinds.json"))
    return max(paths, key=os.path.getmtime) if paths else None


def load(puuid=None):
    """{"binds": {input name: what it does}, "keys": {ability slot: the key you press, e.g. "Mouse 5"}},
    from your keybinds file (the newest one, or the one for that player), or None when there isn't one."""
    path = _file(puuid) or (_file() if puuid else None)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            maps = json.load(f).get("actionMappings") or []
    except (OSError, ValueError):
        return None
    bound = {(name, 0): key for name, (_, key) in ACTIONS.items() if key}  # (action, bind index) -> key
    for m in maps:
        name, i = m.get("name") or "", m.get("bindIndex", 0)
        if (m.get("characterName") or "None") != "None" or not _action(name) or m.get("shift") or m.get("ctrl") or m.get("alt"):
            continue  # per-agent binds and modifier combos aren't read
        if name not in ACTIONS:  # an action under a name this module doesn't know replaces the default it guessed
            bound = {k: v for k, v in bound.items() if not (k[1] == i and ACTIONS.get(k[0], (None,))[0] == _action(name))}
        key = m.get("key")
        bound[(name, i)] = None if key in (None, "None", "") else key
    binds, keys = {}, {}
    for (name, i), key in sorted(bound.items(), key=lambda kv: kv[0][1]):
        token = _name(key) if key else None
        if token is None:
            continue
        binds.setdefault(token, _action(name))  # a key bound to two actions: the first bind wins
        act = _action(name)
        if act in inputs.ABILITY_ACTIONS and act not in keys:
            keys[act] = MOUSE_LABEL.get(token) or ({"One": "1", "Two": "2", "Three": "3", "Four": "4"}.get(key) or key)
    return {"binds": binds, "keys": keys}


def input_keys():
    """Keyboard keys bound to abilities or weapon slots that the input reader doesn't record anyway: {vk: name}."""
    kb = load()
    out = {}
    for token in (kb or {}).get("binds", {}):
        if token.startswith("v"):
            out[int(token[1:], 16)] = token
    return out
