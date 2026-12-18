"""What the demo's modules share: the made-up player, the one random source, game ids and small helpers."""
import math
import random
import time
import uuid

R = random.Random(37)  # the same demo every time; only the dates move with today
ME = "DemoPlayer#0001"
PARTNER = "Tidepool#3381"  # duo partner in some matches
NAMES = ["Marmalade#EUW1", "quietcarrot#777", "Lanternfish#2210", "FigJam#NA1", "Corduroy#0042", "Bramble#5150",
         "Pocket Comet#1999", "Oatcake#TEA", "Saltwater#8080", "Gravel#3312", "Wren#4411", "Juniper#606", "Halftone#7071",
         "Snowpea#1203", "Cobalt Fern#9090", "Driftwood#2525", "Pinecone#3141", "Larkspur#1717", "Inkwell#4040",
         "Toffee#8888", "Kettle#1010", "MossyStep#2468", "papercrane#1357", "Sundial#1200", "Nimbus#6060", "Okra#3030"]

VAL, CS2, LOL, ER, DL = "riot:valorant", "steam:730", "riot:league_of_legends", "steam:1245620", "steam:1422450"

# The two habits the demo player works on in VALORANT: days since they started, their rate before, and their rate now.
FOCUS = {"isolated": (16, 0.43, 0.29), "moving_shots": (9, 0.31, 0.21)}


def uid():
    """A random id (from the demo's own random source, so it's the same every run)."""
    return uuid.UUID(int=R.getrandbits(128))


def day_start(days_ago):
    t = time.localtime(time.time() - days_ago * 86400)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def gauss_int(mean, sd, lo, hi):
    return max(lo, min(hi, round(R.gauss(mean, sd))))


def rate(habit, when):
    """A focus habit's rate at a moment: steady until the player started working on it, then better day by day."""
    days, before, now = FOCUS[habit]
    start = time.time() - days * 86400
    return before if when < start else before + (now - before) * min(1, (when - start) / (days * 86400))


def some(n, p):
    """How many of n chances hit at rate p, give or take one."""
    return max(0, min(n, round(n * p + R.gauss(0, 0.15 * math.sqrt(n)))))


def in_sessions(sessions, game_id, every, gap=(3, 8), first=(2, 6)):
    """Start times for back-to-back matches inside each of a game's sessions: `every()` gives a match's length in
    seconds. Yields (session, start, length)."""
    for g, s, e in sessions:
        if g != game_id:
            continue
        t = s + R.uniform(*first) * 60
        while True:
            length = every()
            if t + length > e:
                break
            yield (g, s, e), t, length
            t += length + R.uniform(*gap) * 60


def angle(a, b):
    """Degrees from point a to point b on a map drawn with y down (0 = right, clockwise)."""
    return round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))) % 360
