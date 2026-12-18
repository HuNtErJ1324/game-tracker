"""What the Deadlock modules share: ids, mode names, the map's coordinates."""
APPID = "1422450"
GAME_ID = f"steam:{APPID}"
MATCH_VERSION = 1  # bump when summary.py stores more: older matches are then fetched again

# Valve's enums (citadel_gcmessages_common.proto in SteamDatabase/Protobufs).
MATCH_MODES = {1: "Unranked", 2: "Private lobby", 3: "Bot match", 4: "Ranked", 5: "Server test", 6: "Tutorial",
               7: "Hero Labs", 8: "Placement"}
GAME_MODES = {1: "Standard", 4: "Street Brawl"}
TEAMS = {0: "Hidden King", 1: "Archmother"}
MAP_RADIUS = 10752  # world units from the map's centre to its edge (the minimap image spans both)


def queue_name(game_mode, match_mode):
    """One label per queue: "Ranked", "Unranked", "Street Brawl", "Bot match", ..."""
    if game_mode not in (None, 1):
        return GAME_MODES.get(game_mode, f"Mode {game_mode}")
    return MATCH_MODES.get(match_mode, "Unknown")


def match_id(n):
    return f"dl:{n}"


def rel(x, y, radius=MAP_RADIUS):
    """World coordinates -> 0..1 on the minimap image (x from the left, y from the top)."""
    return round((x + radius) / (2 * radius), 4), round((radius - y) / (2 * radius), 4)


def mmss(t):
    t = int(t or 0)
    return f"{t // 60}:{t % 60:02d}"
