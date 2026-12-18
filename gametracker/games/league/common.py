"""What the League of Legends modules share: ids, queue names, roles, and Summoner's Rift's geometry."""
import math
from collections import Counter

PRODUCT = "league_of_legends"  # Riot's id for the game
GAME_ID = f"riot:{PRODUCT}"    # its id in the library
MATCH_VERSION = 3              # bump when summary.py stores more: older matches are then fetched again
FULL_VERSION = 2               # the oldest version stored in full, which the pages and the coach read
# (3: everyone's purchases, stats, minute-by-minute numbers, whereabouts and replay route, and every kill)

# Riot's queue ids (static.developer.riotgames.com/docs/lol/queues.json). Anything else is named by its game mode.
QUEUES = {
    0: "Custom", 400: "Normal Draft", 420: "Ranked Solo/Duo", 430: "Normal Blind", 440: "Ranked Flex", 450: "ARAM",
    480: "Swiftplay", 490: "Quickplay", 700: "Clash", 720: "ARAM Clash", 830: "Co-op vs AI", 840: "Co-op vs AI",
    850: "Co-op vs AI", 870: "Co-op vs AI", 880: "Co-op vs AI", 890: "Co-op vs AI", 900: "ARURF", 1010: "ARURF",
    1020: "One for All", 1300: "Nexus Blitz", 1400: "Ultimate Spellbook", 1700: "Arena", 1710: "Arena",
    1810: "Swarm", 1820: "Swarm", 1830: "Swarm", 1840: "Swarm", 1900: "URF", 2000: "Tutorial", 2010: "Tutorial",
    2020: "Tutorial", 2400: "ARAM Mayhem",
}
MODES = {"CLASSIC": "Summoner's Rift", "ARAM": "ARAM", "CHERRY": "Arena", "URF": "URF", "ONEFORALL": "One for All",
         "NEXUSBLITZ": "Nexus Blitz", "ULTBOOK": "Ultimate Spellbook", "STRAWBERRY": "Swarm", "TUTORIAL": "Tutorial",
         "KIWI": "ARAM Mayhem"}
SKIPPED_MODES = {"PRACTICETOOL", "TFT", "STRAWBERRY", "TUTORIAL", "TUTORIAL_MODULE_1", "TUTORIAL_MODULE_2",
                 "TUTORIAL_MODULE_3"}  # nobody to play against: not stored
RANKED_QUEUES = {420: "RANKED_SOLO_5x5", 440: "RANKED_FLEX_SR"}
RANKED_NAMES = {"RANKED_SOLO_5x5": "Ranked Solo/Duo", "RANKED_FLEX_SR": "Ranked Flex", "RANKED_TFT": "TFT",
                "RANKED_TFT_DOUBLE_UP": "TFT Double Up", "RANKED_TFT_TURBO": "TFT Hyper Roll", "CHERRY": "Arena"}
MAPS = {11: "Summoner's Rift", 12: "Howling Abyss", 30: "Arena", 21: "Nexus Blitz"}
SIDES = {100: "Blue", 200: "Red"}

ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
ROLE_NAMES = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "Bot", "UTILITY": "Support"}

TIERS = ("IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER")
DIVISIONS = {"IV": 0, "III": 1, "II": 2, "I": 3}
APEX = {"MASTER", "GRANDMASTER", "CHALLENGER"}

# Summoner's Rift in game units (Riot's game constants): x from the left, y from the bottom. Blue's base is
# bottom left, Red's top right.
SR_MIN, SR_MAX = (-120, -120), (14870, 14980)
BARON_PIT, DRAGON_PIT = (0.32, 0.71), (0.67, 0.30)  # on the 0..1 map, y up


def match_id(game_id):
    return f"lol:{game_id}"


def queue_name(queue_id, game_mode=""):
    return QUEUES.get(queue_id) or MODES.get((game_mode or "").upper()) or (game_mode or "Unknown").title()


def mmss(t):
    t = int(t or 0)
    return f"{t // 60}:{t % 60:02d}"


def rank_value(tier, division, lp):
    """A rank as one number: 400 per tier, 100 per division, plus LP (Master and up share one ladder of LP)."""
    if not tier or tier not in TIERS:
        return None
    i = TIERS.index(tier)
    if tier in APEX:
        return TIERS.index("MASTER") * 400 + (lp or 0)
    return i * 400 + DIVISIONS.get(division, 0) * 100 + (lp or 0)


def rank_text(tier, division, lp=None):
    if not tier or tier in ("NONE", ""):
        return "Unranked"
    name = tier.title() + ("" if tier in APEX or division in (None, "", "NA") else f" {division}")
    return f"{name} {lp} LP" if lp is not None else name


def norm(pos):
    """Game units -> (u, v), both 0..1 on Summoner's Rift with v measured from the bottom. None without a position."""
    if not pos or pos.get("x") is None:
        return None
    return ((pos["x"] - SR_MIN[0]) / (SR_MAX[0] - SR_MIN[0]), (pos["y"] - SR_MIN[1]) / (SR_MAX[1] - SR_MIN[1]))


def rel(pos):
    """Game units -> [x, y] 0..1 on the minimap image (y from the top), rounded; None without a position."""
    uv = norm(pos)
    if not uv:
        return None
    return [round(min(1, max(0, uv[0])), 4), round(min(1, max(0, 1 - uv[1])), 4)]


def region(u, v):
    """Where on Summoner's Rift a 0..1 point (v from the bottom) is: (kind, detail).
    kind is base | lane | river | pit | jungle; detail names the lane (top/mid/bot), the pit, the base's side
    or the jungle's side (blue/red) and half (top/bot)."""
    if math.hypot(u, v) < 0.3:
        return "base", "blue"
    if math.hypot(1 - u, 1 - v) < 0.3:
        return "base", "red"
    if math.hypot(u - BARON_PIT[0], v - BARON_PIT[1]) < 0.06:
        return "pit", "baron"
    if math.hypot(u - DRAGON_PIT[0], v - DRAGON_PIT[1]) < 0.06:
        return "pit", "dragon"
    if u < 0.13 or v > 0.87:
        return "lane", "top"
    if u > 0.87 or v < 0.13:
        return "lane", "bot"
    if abs(u - v) < 0.07:
        return "lane", "mid"
    if abs(u + v - 1) < 0.07:
        return "river", "top" if v > u else "bot"
    return "jungle", ("blue" if u + v < 1 else "red") + ("-top" if v > u else "-bot")


def where(pos, team_id=None):
    """A place on the map in words, from the player's side when team_id (100 blue, 200 red) is given:
    "top lane", "mid lane", "river (bot side)", "Baron pit", "your jungle (top side)", "enemy base", ..."""
    uv = norm(pos)
    return where_uv(*uv, team_id) if uv else None


def where_uv(u, v, team_id=None):
    """`where` for a point already on the 0..1 map (v from the bottom)."""
    kind, detail = region(u, v)
    own = {100: "blue", 200: "red"}.get(team_id)
    if kind == "base":
        return "your base" if own == detail else "enemy base" if own else f"{detail.title()} base"
    if kind == "pit":
        return "Baron pit" if detail == "baron" else "Dragon pit"
    if kind == "lane":
        return f"{detail} lane"
    if kind == "river":
        return f"river ({detail} side)"
    side, half = detail.split("-")
    whose = ("your" if own == side else "enemy") if own else side.title()
    return f"{whose} jungle ({half} side)"


def lane_of(pos):
    """top / mid / bot when a position is in a lane, "jungle" in the jungle or river, else None."""
    uv = norm(pos)
    if not uv:
        return None
    kind, detail = region(*uv)
    return detail if kind == "lane" else "jungle" if kind in ("jungle", "river", "pit") else None


def skill_order(m):
    """The order a match's player maxed their basic abilities, e.g. "Q > E > W", from their skill points."""
    pts = Counter()
    done = []
    for s in m.get("skills") or []:
        if s["key"] == "R":
            continue
        pts[s["key"]] += 1
        if pts[s["key"]] == 5:
            done.append(s["key"])
    rest = [k for k, _ in pts.most_common() if k not in done]
    order = done + rest
    return " > ".join(order[:3]) if len(order) >= 2 else None
