"""Read a saved VALORANT replay (.vrf) for what it shows of all ten players (gaming-PC side).

VALORANT writes a replay to %LOCALAPPDATA%\\VALORANT\\Saved\\Demos\\<match id>.vrf when you download one from your
match history. The file is Unreal's local replay container (Riot's own magic number, Oodle-compressed):

- an event index, readable as is: round starts, every death (killer and victim as small ids), ultimates, spike
  plants / defuses / explosions;
- the recorded network stream. Its framing is stock Unreal 5 and so is every actor's spawn message (class, time,
  place). The *contents* of every property update and remote call are scrambled per actor. This module reads them
  only for everyone's movement, and only on builds whose scramble is known (movement.py); health, aim and economy
  stay unread.

What comes out: the events, every spawned object with its class, spawn time, spawn position and lifetime (all ten
players' utility: smokes, walls, traps, flashes, mollies, drones; dropped weapons and ult orbs) and, when asked for,
every character's movement. `align` lines the replay's clock up with Riot's match data and maps the event ids to
players.

Format notes (found by inspection, patches 11.06 to 12.11; nothing here is documented by Riot):
- file: u32 magic, u32 version, custom versions, u32 length ms, u32 network version, u32 changelist, name string,
  u32 live, i64 timestamp, u32 compressed, u32 encrypted, key bytes; then chunks of (u32 type, i32 size).
- data chunk: u32 start ms, u32 end ms, i32 size, i32 memory size, then i32 raw size, i32 packed size, Oodle data.
- demo frame: i32 level, f32 seconds, net field exports, NetGUID exports, streaming levels, u64, external data,
  then packets until a zero size. Unlike stock Unreal there is no game-specific block before the packets.
- bunch header: stock, plus one always-zero bit after bPartial; the size field counts up to 16384 bits.
"""
import glob
import json
import math
import os
import re
import statistics
import struct
from collections import Counter, defaultdict

from . import movement
from .rounds import BUY_PHASE_MS, round_starts

DEMOS = os.path.join(os.environ.get("LOCALAPPDATA", ""), "VALORANT", "Saved", "Demos")
MAGIC = 0x43F4EFDD
HEADER, DATA, CHECKPOINT, EVENT = 0, 1, 2, 3
MAX_BUNCH_BITS = 16384
VERSION = 4  # bump when the summary built from a replay changes: saved replays are read again
CONTROLLER = "BaseReplayController"  # the actor whose channel carries everyone's movement


class NotAReplay(Exception):
    pass


def available():
    """Whether the Oodle decoder (pyooz) is installed."""
    try:
        import ooz  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------- byte and bit readers ----------------

class _Bytes:
    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def u8(self):
        v = self.b[self.o]
        self.o += 1
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def i32(self):
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def f32(self):
        v = struct.unpack_from("<f", self.b, self.o)[0]
        self.o += 4
        return v

    def skip(self, n):
        if n < 0 or self.o + n > len(self.b):
            raise ValueError(f"bad length {n} at {self.o}")
        self.o += n

    def raw(self, n):
        self.skip(n)
        return self.b[self.o - n:self.o]

    def packed(self):
        """Unreal's packed int: seven bits a byte, the low bit says another byte follows."""
        v = s = 0
        while True:
            x = self.b[self.o]
            self.o += 1
            v |= (x >> 1) << s
            if not x & 1:
                return v
            s += 7

    def string(self):
        n = self.i32()
        if n == 0:
            return ""
        if abs(n) > 65536:
            raise ValueError(f"bad string length {n} at {self.o - 4}")
        return (self.raw(-n * 2).decode("utf-16le", "replace") if n < 0 else self.raw(n).decode("latin-1")).rstrip("\0")

    def skip_string(self):
        n = self.i32()
        if abs(n) > 65536:
            raise ValueError(f"bad string length {n} at {self.o - 4}")
        self.skip(-n * 2 if n < 0 else n)

    def skip_name(self):
        if self.u8():        # a hard-coded engine name: just its index
            self.packed()
        else:
            self.skip_string()
            self.skip(4)


class _Bits:
    """Bits of a packet, least significant first within each byte (Unreal's FBitReader). Reads slice the bytes on
    demand, so walking the headers of a 2 KB packet doesn't shift a 16,000-bit integer each time."""

    __slots__ = ("b", "p", "n")

    def __init__(self, b, nbits, pos=0):
        self.b, self.n, self.p = b, nbits, pos

    def bits(self, k):
        p = self.p
        if p + k > self.n:
            raise EOFError
        self.p = p + k
        return (int.from_bytes(self.b[p >> 3:(p + k + 7) >> 3], "little") >> (p & 7)) & ((1 << k) - 1)

    def bit(self):
        p = self.p
        if p >= self.n:
            raise EOFError
        self.p = p + 1
        return (self.b[p >> 3] >> (p & 7)) & 1

    def int_max(self, mx):
        """FBitReader::SerializeInt: only as many bits as a value below mx can need."""
        if mx > 0 and not mx & (mx - 1):         # a power of two: exactly log2(mx) bits, read in one go
            return self.bits(mx.bit_length() - 1)
        v, mask = 0, 1
        while v + mask < mx:
            if self.bit():
                v |= mask
            mask <<= 1
        return v

    def packed(self):
        v = s = 0
        while True:
            x = self.bits(8)
            v |= (x >> 1) << s
            if not x & 1:
                return v
            s += 7

    def vector(self):
        """A quantised vector (tenths of a unit when the flag says so), or raw floats/doubles."""
        info = self.int_max(128)
        n, flag = info & 63, info >> 6
        if n:
            sign = 1 << (n - 1)
            return tuple(((self.bits(n) ^ sign) - sign) / (10.0 if flag else 1.0) for _ in range(3))
        fmt, size = ("<3d", 24) if flag else ("<3f", 12)
        return struct.unpack(fmt, self.bits(size * 8).to_bytes(size, "little"))


# ---------------- container ----------------

def _container(data):
    r = _Bytes(data)
    if len(data) < 64 or r.u32() != MAGIC:
        raise NotAReplay("not a VALORANT replay")
    info = {"file_version": r.u32()}
    for _ in range(r.u32()):
        r.skip(20)
    info["length_ms"] = r.u32()
    r.skip(8)
    info["name"] = r.string().strip()
    r.skip(12)
    info["compressed"], info["encrypted"] = r.u32(), r.u32()
    r.skip(r.u32())
    chunks = []
    while r.o + 8 <= len(data):
        kind, size = r.u32(), r.i32()
        if size < 0 or r.o + size > len(data):
            break  # a download cut short: keep what is whole
        chunks.append((kind, r.o, size))
        r.o += size
    return info, chunks


def _event(data, off):
    r = _Bytes(data, off)
    r.skip_string()
    group = r.string()
    r.skip_string()
    t = r.u32()
    r.skip(4)
    body = r.raw(r.i32())
    e = {"t": t, "kind": group}
    if group == "roundStarted" and len(body) >= 8:
        e["round"] = struct.unpack_from("<I", body, 4)[0]
    elif group == "characterDeath" and len(body) >= 12:
        e["killer"], e["victim"] = struct.unpack_from("<II", body, 4)
    elif group == "characterUltimateUsed" and len(body) >= 8:
        e["player"] = struct.unpack_from("<I", body, 4)[0]
    return e


def _header_facts(head):
    patch = re.search(rb"release-[\d.]+", head)
    mp = re.search(rb"/Game/Maps/[\w/]+", head)
    players = []
    for m in re.finditer(rb'"subject":\s*"([0-9a-f-]{36})",\s*"characterId":\s*"([0-9a-fA-F-]{36})"', head):
        p = {"subject": m.group(1).decode(), "characterId": m.group(2).decode().lower()}
        if p not in players:
            players.append(p)
    return {"patch": patch.group().decode() if patch else None, "map": mp.group().decode() if mp else None,
            "players": players}


# ---------------- the recorded stream ----------------

class _Stream:
    """Walks demo frames and packets, keeping what is in the clear: which actors spawn, where, and when their
    channels close. Given a build's constants it also hands the replay controller's messages to a movement.Decoder."""

    def __init__(self, build=None, decoder=None):
        self.guids = {}   # NetGUID -> (outer NetGUID, path)
        self.live = {}    # channel -> spawn record
        self.spawns = []
        self.bad_packets = 0
        self.packets = 0
        self.mover = decoder(build, _Bits) if decoder else movement.Decoder(build, _Bits) if build else None
        self.mover_ch = None    # the replay controller's channel
        self.mover_error = None  # set when the decoder failed: movement is then left out
        self.characters = {}    # a player character's NetGUID -> its class's agent name, e.g. "Hunter" (Sova)
        self.export_paths = {}  # net field export group index -> path

    def _guid(self, r, depth=0):
        g = r.packed()
        if g == 0 or depth > 16:
            return g
        flags = r.u8()
        if flags & 1:
            outer = self._guid(r, depth + 1)
            path = r.string()
            if flags & 4:
                r.skip(4)
            self.guids[g] = (outer, path)
        return g

    def _path(self, g):
        parts = []
        while g and g in self.guids and len(parts) < 16:
            g, path = self.guids[g]
            parts.append(path)
        return ".".join(reversed(parts))

    def chunk(self, blob):
        r = _Bytes(blob)
        end = len(blob)
        while r.o < end:
            r.skip(4)
            t = r.f32()
            for _ in range(r.packed()):          # property and call names: only the controller's calls are kept
                group = r.packed()
                if r.packed() == 1:
                    self.export_paths[group] = r.string()
                    r.packed()
                if r.u8() & 1:
                    handle = r.packed()
                    r.skip(4)
                    if self.mover is None or not self.export_paths.get(group, "").endswith(f"{CONTROLLER}_C_ClassNetCache"):
                        r.skip_name()
                    elif r.u8():
                        r.packed()
                    else:
                        self.mover.handles({handle: r.string()})
                        r.skip(4)
            for _ in range(r.packed()):          # object paths
                size = r.i32()
                try:
                    self._guid(_Bytes(r.raw(size)))
                except (ValueError, IndexError, struct.error):
                    pass
            for _ in range(r.packed()):
                r.skip_string()
            r.skip(8)
            while True:                          # external data
                nbits = r.packed()
                if not nbits:
                    break
                r.packed()
                r.skip((nbits + 7) >> 3)
            while True:
                r.packed()
                size = r.i32()
                if size == 0:
                    break
                self.packets += 1
                try:
                    self._packet(r.raw(size), t)
                except (EOFError, IndexError, ValueError, struct.error):
                    self.bad_packets += 1

    def _packet(self, data, t):
        last = data[-1]
        if not last:
            return
        r = _Bits(data, (len(data) - 1) * 8 + last.bit_length() - 1)  # the top set bit ends the packet
        while r.p < r.n:
            control = r.bit()
            is_open = r.bit() if control else 0
            close = r.bit() if control else 0
            if close:
                r.int_max(15)                    # close reason
            r.bit()                              # replication paused
            reliable = r.bit()
            ch = r.packed()
            r.bit()                              # has package map exports
            has_guids = r.bit()
            partial = r.bit()
            r.bit()                              # always zero here; not in stock Unreal
            first = final = 1
            if partial:
                first = r.bit()
                final = r.bit()
            if reliable or is_open:
                if r.bit():
                    r.packed()                   # channel name: a hard-coded engine name
                else:                            # or spelled out: a string and a number
                    n = struct.unpack("<i", r.bits(32).to_bytes(4, "little"))[0]
                    r.p += (8 * n if n > 0 else -16 * n) + 32
            nbits = r.int_max(MAX_BUNCH_BITS)
            body = r.p
            if r.p + nbits > r.n:
                raise EOFError
            if is_open and first:
                old = self.live.pop(ch, None)
                if old is not None and old.get("end") is None:
                    old["end"] = t
                try:
                    self._spawn(_Bits(data, body + nbits, body), has_guids, ch, t)
                except EOFError:
                    pass
            rec = self.live.get(ch)
            if rec is not None and "act" in rec and nbits:
                rec["act"].append((t, nbits))
            if ch == self.mover_ch and self.mover is not None and self.mover_error is None:
                try:  # the movement is an extra: a fault in it must never change what the rest of the read gives
                    if is_open:
                        self.mover.pend = None
                    elif nbits:
                        self.mover.bunch(t, data, body, nbits, has_guids, partial, first, final)
                except Exception as e:
                    self.mover_error = f"{type(e).__name__}: {e}"
            if close:
                gone = self.live.pop(ch, None)
                if gone is not None:
                    gone["end"] = t
            r.p = body + nbits

    def _spawn(self, r, has_guids, ch, t):
        if has_guids:
            for _ in range(r.bits(16)):
                r.packed()
        guid = r.packed()
        if not guid or guid & 1:                 # placed in the level, not spawned during play
            return
        archetype = r.packed()
        r.packed()                               # level
        rec = {"t": t, "end": None}
        for key in ("loc", "rot", "scale", "vel"):
            if not r.bit():
                continue
            if key == "rot":
                for _ in range(3):
                    if r.bit():
                        r.bits(16)
            elif r.bit():
                v = r.vector()
                if key == "loc":
                    rec["x"], rec["y"], rec["z"] = v
            else:
                v = struct.unpack("<3d", r.bits(192).to_bytes(24, "little"))
                if key == "loc":
                    rec["x"], rec["y"], rec["z"] = v
        cls = self._path(archetype).rsplit(".", 1)[-1]
        if cls.startswith("Default__"):
            cls = cls[9:]
        rec["cls"] = cls[:-2] if cls.endswith("_C") else cls
        if rec["cls"] == CONTROLLER and self.mover is not None:
            self.mover_ch, self.mover.guid = ch, guid
        elif rec["cls"].endswith("_PC"):
            self.characters[guid] = rec["cls"][:-3]
        if rec["cls"].startswith("Ability_"):
            rec["act"] = []  # (time, bits) of every message to this actor: a player's ability, busy when they use it
        self.live[ch] = rec
        if rec["cls"] and "x" in rec:
            self.spawns.append(rec)


def read(path, events_only=False, moves=False, decoder=None):
    """{"match_id", "patch", "map", "length_ms", "players", "events", "spawns", "bad_packets", "packets"}, and with
    moves=True "moves": {"status": "ok" or why not, "tracks": {character NetGUID: (times s, xs, ys, yaws)},
    "characters": {character NetGUID: agent class name}}. `decoder(build, bits class)`, with moves=True, makes the
    movement.Decoder (or a stand-in) the replay controller's messages go to, whatever the patch: find_build's hook.

    events are {"t" ms, "kind", ...}; spawns are {"t" s, "end" s or None, "cls", "x", "y", "z"}; positions are in
    game units (cm) and yaw in degrees. Needs pyooz for the spawns and moves."""
    with open(path, "rb") as f:
        data = f.read()
    info, chunks = _container(data)
    head = next((data[o:o + n] for k, o, n in chunks if k == HEADER), b"")
    out = {"match_id": info["name"] or os.path.splitext(os.path.basename(path))[0], "length_ms": info["length_ms"],
           **_header_facts(head)}
    out["events"] = sorted((_event(data, o) for k, o, n in chunks if k == EVENT), key=lambda e: e["t"])
    out["spawns"], out["bad_packets"], out["packets"] = [], 0, 0
    if events_only:
        return out
    if info["encrypted"] or not info["compressed"]:
        raise NotAReplay("this replay isn't in the layout the tracker knows")
    import ooz
    build = movement.build_for(out["patch"]) if moves else None
    stream = _Stream(build, decoder if moves else None)
    for kind, off, size in chunks:
        if kind != DATA:
            continue
        payload = off + 16
        raw_n, packed_n = struct.unpack_from("<ii", data, payload)
        if packed_n != size - 24 or raw_n <= 0:
            raise NotAReplay("unexpected data chunk framing")
        stream.chunk(ooz.decompress(data[payload + 8:payload + 8 + packed_n], raw_n))
    out["spawns"], out["bad_packets"], out["packets"] = stream.spawns, stream.bad_packets, stream.packets
    if moves:
        mv = stream.mover
        status = (f"{out['patch'] or 'this patch'} can't be read yet" if mv is None
                  else "no movement channel" if stream.mover_ch is None
                  else f"the movement couldn't be read ({stream.mover_error})" if stream.mover_error else mv.status)
        out["moves"] = {"status": status, "tracks": mv.tracks if mv and status == "ok" else {},
                        "characters": stream.characters}
    return out


# ---------------- lining a replay up with Riot's match data ----------------

def align(events, kills):
    """Match the replay's deaths to Riot's kills, round by round and in order.

    kills: Riot's match-details `kills` (round, gameTime ms, killer, victim).
    Returns {"offset": replay ms minus game ms, "spread": typical disagreement in ms, "pairs", "ids": replay id ->
    PUUID, "starts": round -> replay ms the round began}, or None when the two don't agree."""
    starts = {e["round"]: e["t"] for e in events if e["kind"] == "roundStarted" and "round" in e}
    order = sorted(starts)
    deaths = defaultdict(list)
    for e in events:
        if e["kind"] != "characterDeath":
            continue
        n = next((r for r in reversed(order) if starts[r] <= e["t"]), None)
        if n is not None:
            deaths[n].append(e)
    riot = defaultdict(list)
    for k in kills or []:
        if None not in (k.get("round"), k.get("gameTime")):
            riot[k["round"]].append(k)
    samples, votes, per = [], defaultdict(Counter), defaultdict(list)
    for n, ks in riot.items():
        ds = deaths.get(n) or []
        if len(ds) != len(ks):
            continue  # a revive or a death Riot doesn't list: this round can't be paired by order
        for d, k in zip(ds, sorted(ks, key=lambda k: k["gameTime"])):
            samples.append((k["gameTime"], d["t"] - k["gameTime"]))
            per[n].append(d["t"] - k["gameTime"])
            if k.get("killer"):
                votes[d.get("killer")][k["killer"]] += 1
            if k.get("victim"):
                votes[d.get("victim")][k["victim"]] += 1
    if len(samples) < 5:
        return None
    offset = statistics.median(s for _, s in samples)
    spread = statistics.median(abs(s - offset) for _, s in samples)
    if spread > 500:
        return None
    ids = {}
    for rid, c in votes.items():
        (sid, n), total = c.most_common(1)[0], sum(c.values())
        if rid is not None and n * 3 >= total * 2:
            ids[rid] = sid
    # The replay's clock drifts from Riot's by about 50 ms an hour, so each round gets its own offset; a round that
    # couldn't be paired takes the straight line through all the pairs.
    gx = statistics.fmean(g for g, _ in samples)
    var = sum((g - gx) ** 2 for g, _ in samples)
    slope = sum((g - gx) * (s - offset) for g, s in samples) / var if var else 0.0
    slope = slope if abs(slope) < 0.001 else 0.0  # 1000 ppm: nothing a real clock does
    return {"offset": offset, "spread": spread, "pairs": len(samples), "ids": ids, "starts": starts,
            "offsets": {n: statistics.median(v) for n, v in per.items()}, "drift": (offset - slope * gx, slope)}


def offset_at(al, n, game_ms):
    """Replay ms minus game ms in round n (game_ms: any Riot game time in that round)."""
    if n in (al.get("offsets") or {}):
        return al["offsets"][n]
    a, b = al.get("drift") or (al["offset"], 0.0)
    return a + b * game_ms


def clock(events, al, d):
    """(round -> replay ms it started, round -> replay ms its barriers dropped) for a replay lined up by `align`.
    Riot's kills give the barrier time of every round with a kill. A round nobody died in is placed by its spike
    plant when there was one, else by the buy phase other rounds had: 45 s at the start of the match, of the second
    half and of overtime, 30 s otherwise."""
    starts, order = al["starts"], sorted(al["starts"])
    barrier = {n: gt0 + offset_at(al, n, gt0) for n, gt0 in round_starts(d).items() if n in starts}
    switched = {next((n for n in order if starts[n] >= e["t"] - 1000), None) for e in events if e["kind"] == "switchTeams"}
    long_buy = {n for i, n in enumerate(order) if i == 0 or (n in switched and order[i - 1] not in switched)}
    buys = defaultdict(list)
    for n in barrier:
        buys[n in long_buy].append(barrier[n] - starts[n])
    plants = sorted(e["t"] for e in events if e["kind"] == "spikePlanted")
    riot_plant = {r.get("roundNum"): r["plantRoundTime"] for r in d.get("roundResults") or [] if r.get("plantRoundTime")}
    for i, n in enumerate(order):
        if n in barrier:
            continue
        end = starts[order[i + 1]] if i + 1 < len(order) else math.inf
        plant = next((t for t in plants if starts[n] <= t < end), None)
        if plant is not None and n in riot_plant:
            barrier[n] = plant - riot_plant[n]
        else:
            buy = buys[n in long_buy]
            barrier[n] = starts[n] + (statistics.median(buy) if buy else 45000 if n in long_buy else BUY_PHASE_MS)
    return starts, barrier


# ---------------- which saved replays still need reading ----------------

def pending(state_path):
    """([(match id, path)] not read yet, the saved state). A replay counts as read once per VERSION and file size,
    and one whose patch's movement couldn't be read (its patch is kept with the mark) again once it can."""
    try:
        with open(state_path, encoding="utf-8") as f:
            done = json.load(f)
    except (OSError, ValueError):
        done = {}
    if not isinstance(done, dict):
        done = {}
    out = []
    # Newest first: the match just played is the one wanted, and old ones being read again shouldn't hold it up.
    for path in sorted(glob.glob(os.path.join(DEMOS, "*.vrf")), key=os.path.getmtime, reverse=True):
        mid = os.path.splitext(os.path.basename(path))[0].lower()
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        mark = done.get(mid)
        if (not isinstance(mark, list) or mark[:2] != [VERSION, size]
                or (len(mark) > 2 and isinstance(mark[2], str) and movement.build_for(mark[2]))):
            out.append((mid, path))
    return out, done


def mark_done(state_path, done, paths, unknown=None):
    """Remember these replays as read. `unknown` {match id: patch}: replays whose patch's movement couldn't be read
    yet, read again when a later version of the tracker knows that patch."""
    for mid, path in paths:
        try:
            done[mid] = [VERSION, os.path.getsize(path)] + ([unknown[mid]] if unknown and unknown.get(mid) else [])
        except OSError:
            pass
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(done, f)
    os.replace(tmp, state_path)
