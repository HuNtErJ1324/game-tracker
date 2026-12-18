"""Everyone's movement from a saved VALORANT replay (gaming PC), for the builds whose scramble is known.

A replay records every living player's position, facing and speed 128 times a second, in one remote call on the
replay controller's channel (`ReplaysClientReceiveRemoteCharacterUpdatesSingleArrayNoAutonomous`). Riot scrambles
the contents of every property update and remote call with a per-build transform: a small random-number generator
seeded with the payload's bit count XOR the actor's network id drives a fixed list of add / subtract / xor / not /
rotate / bit-swap steps over each 64-, 32- and 8-bit word. It is not encryption, but the constants change with each
game build, so only builds listed in BUILDS are read; any other build is left alone and the match page keeps its
routed estimate.

The transform and the movement layout follow the public description in vrfkit (github.com/yakisoba0728/vrfkit,
crates/vrf-transform and the movement parser, Apache-2.0), which lists the constants per build. Reading this is a
grey area under Riot's terms (no reverse engineering, no getting around protections): the tracker only ever reads
the replay file on your own disk, after the match, and never the game's program or memory.

Checked on four 13.10 replays against Riot's own positions at every kill: median error 6 to 9 cm, 99% within 1 m,
facing within a fraction of a degree. A decode is only trusted when two checks pass (Decoder.status): the stock
Unreal field framing at the start of nearly every unscrambled block parses exactly, which catches wrong steps (the
first 64-bit word is unscrambled before the generator runs, so this can't see a wrong addend or offset); and nearly
every movement call yields a character's move (magic byte, markers and exact lengths), which catches those.
"""
import math
import struct
from array import array

M32, M64 = (1 << 32) - 1, (1 << 64) - 1
MULT = 0x2545F4914F6CDD1D
RATE = 16  # movement messages read a second (the replay has 128); enough for 8 samples a second after alignment

# Per build: the generator's addend and its second seed offset (added or subtracted), then the steps applied to each
# word in order as (operation, key index). 13.10 is vrfkit's published entry. 13.11 came out before vrfkit had it
# and was worked out from a 13.11 replay alone: every published build's steps fill up to eight slots keyed 8 down
# to 1 and its offset is the addend's low 7 bits sign-extended, the first 64 bits of a movement block are keyed by
# the seed alone and fixed by its length, so the steps were found by meeting in the middle on those and the addend
# by trying every 32-bit value against the next 64 bits (one fits); then checked like any build (Decoder.status,
# Riot's positions). Near misses can still pass Decoder.status's 90% gates, so a recovered build should decode
# every movement call. find_build.py (`python -m gametracker valorant-patch --write`) does all this for a new patch.
BUILDS = {
    "release-13.10": {"addend": 0x2C249EB3, "off": 0x33, "add": True,
                      "ops": (("sub", 8), ("not", 0), ("rotl", 6), ("swap", 0), ("xor", 3), ("not", 0), ("sub", 1))},
    # Also written not, swap, rotl 6, rotl 5, add 4, rotl 3, not, swap: the same transform on every word size.
    "release-13.11": {"addend": 0x1A9CE28D, "off": 0x0D, "add": True,
                      "ops": (("swap", 0), ("rotl", 6), ("rotl", 5), ("sub", 4), ("rotl", 3), ("swap", 0))},
}
RPC = "ReplaysClientReceiveRemoteCharacterUpdatesSingleArrayNoAutonomous"
MIN_BLOCKS = 200    # blocks to see before the framing check means anything
MIN_FRAMED = 0.9    # share that must frame exactly: the right constants give 99.9%, wrong steps 0 to 20%
MIN_MESSAGES = 100  # movement calls to see before the moves check means anything
GIVE_UP_BLOCKS = 2000  # past this many blocks a decode that doesn't frame stops (right: 99.5% by then, wrong: < 50%)
PARTIAL_MAX_BITS = 524288  # Unreal's own cap on a reassembled message
CACHE_WORDS = 200_000  # unscramble schedules kept per replay, in words (about 37 MB; a long 13.10 match needs 35,000)
MOVE_MAGIC = 0x52


def build_for(patch):
    """The constants for a replay's patch string (e.g. "release-13.10"), or None."""
    return BUILDS.get(patch or "")


# ---------------- the transform ----------------

def _rotl(v, r, w):
    r %= w
    return ((v << r) | (v >> (w - r))) & ((1 << w) - 1) if r else v


def _swap(v, w):
    m = int("55" * (w // 8), 16)
    return ((v & m) << 1) | ((v >> 1) & m)


# The "sbox" step's byte substitution per word size. From vrfkit (crates/vrf-transform/src/sbox.rs), which took them
# from the MIT-licensed ValorantReplayParser; the same in every build so far.
SBOX = {w: bytes.fromhex("".join(h)) for w, h in {
    64: ("77b9042feb7d27c944739a3f36f565ddf7e0302da9985dde69a394a05e170678a4f6ab0343c828e56a8e1cf270cf5305d30dffa7a23a3225",
         "5a1f48c1b7e16e85996047bbe48acbc01bea6164f0c2d88bcdfdadb819b5bf0e9181839d45d249e9c731bd20bec66680d179d7e6fca15b5f",
         "dff1d0506752fe7b3513f846b3758de33e2ef4dc342a0823e20c094beec30f248f544c5539cc1d1e3b2272da296b41aaa6122c93ca9c970a",
         "56a87a9eb462923d9f38f3408437b2d4af7633fa21effb716f9082511ac574f95907ba11b1acd6ede702ae9610167c4f881426bc1501684a",
         "2b0b7fa54ee86dec4db05cc4009558b6d57e42db5718866cced99b89873c8c63"),
    32: ("2167b396313fbad3d5062b16f1b651a79c7b419584251536a4703546b05fa6c3bb8638f62ea2a994831b6239f3d228149e9af2c9decc26a1",
         "d8d0748d69127189f758cd4db7114809b968c77cf42042f56b54756da81d6a07d7c50ea066dbf899ad1004ff8fb1ef986c29e201183d371e",
         "654b4a6e24d9bd90fe13569334aa8b0d79e74992f98eca43cbc6da022d8c0fb2c08a4785aee0d477c40b5c617e335745e62ffd6f915b9fcf",
         "3c4fe33aede480087372ea63fbfcb87a23a51f815952875dfa78c1b5beb4a3641c3253f07fdc3b7640ec3097554c00bc880c05e1df197d22",
         "c25a9be52a50bf1ac8035e2cd1abdd44ee82ce27afebd64e0ae9173e9de8ac60"),
    8: ("0a6c6996cadc5a08b38339a0f9adf4560e6e4c85649982d4885c8736239a112db8c4341866136f59e07422faa665e2d7954e94b0779e1aee",
        "e705a2c830900d9bd219c93a471512a9291f53acaf4352aef54dbfbee34a06d5d0a378a7d61c7a6b81d8dee568fb267ebcbae8cce4727f2c",
        "fcf0ec28716048ef3e038f1ef16a8df2461b9c86f7b476628a10fd6d0b3f9f2f555fc3c6921627d344840fe1808cb7738945db332550ea04",
        "14c50c32415e79a41d3d5b4037c1cffe2b54eb9d4991f307173cda578bcd61f6ce702eff2193972a7d67abb57c5d0042a5d92051eddd0209",
        "c2d1f8bdbbe93524985838aab9a8b27501cbc063df3b8ec731b1a1b6e67b4b4f"),
}.items()}


def _sbox(v, w):
    return int.from_bytes(v.to_bytes(w // 8, "little").translate(SBOX[w]), "little")


def _rev(v, w):
    """The "rev" step: a 64-bit word has the bits of each 16-bit quarter reversed and its halves exchanged (not a full
    reversal); a 32- or 8-bit word is fully reversed."""
    if w != 64:
        return int(format(v, f"0{w}b")[::-1], 2)
    v = ((v & 0x5555555555555555) << 1) | ((v >> 1) & 0x5555555555555555)
    v = ((v & 0x3333333333333333) << 2) | ((v >> 2) & 0x3333333333333333)
    v = ((v & 0x0F0F0F0F0F0F0F0F) << 4) | ((v >> 4) & 0x0F0F0F0F0F0F0F0F)
    v = ((v & 0x00FF00FF00FF00FF) << 8) | ((v >> 8) & 0x00FF00FF00FF00FF)
    return ((v << 32) | (v >> 32)) & M64


def _key(s, k, w):
    if w == 64:
        return _rotl(s, (32 - k) % 32, 32)
    if w == 32:
        return _rotl(s, k, 32)
    return (s * 11 ** k) & M32


def _step(v, s, w, ops):
    m = (1 << w) - 1
    for op, k in ops:
        if op == "not":
            v ^= m
        elif op == "swap":
            v = _swap(v, w)
        elif op == "rev":
            v = _rev(v, w)
        elif op == "sbox":
            v = _sbox(v, w)
        else:
            K = _key(s, k, w)
            if op == "sub":
                v = (v - K) & m
            elif op == "add":
                v = (v + K) & m
            elif op == "xor":
                v ^= ((~K) & M64) if w == 64 else (K & m)
            elif op == "rotl":
                v = _rotl(v, K % (w - 1) + 1, w)
            elif op == "rotr":
                v = _rotl(v, w - (K % (w - 1) + 1), w)
            else:
                raise ValueError(op)
    return v


def _schedule(nbits, seed, build):
    """Everything about unscrambling a payload that depends only on its bit count and seed (a replay repeats a few
    hundred sizes): the generator's state before each word (whole 64-, then 32-, then 8-bit words, as unscramble
    walks them) and after the last, and per step its operand for each 64-bit word (a column per step)."""
    sp = (seed + build["addend"]) & M32
    ot = ((((seed + build["off"]) if build["add"] else (seed - build["off"])) & M32) * 0x02000000) & M32
    a = ((((((sp >> 15) ^ sp) >> 12) ^ ot ^ sp) & M32) * MULT) & M64
    b = ((((((seed >> 15) ^ seed) >> 12) ^ ((seed << 25) & M32) ^ seed) & M32) * MULT) & M64
    states, left = [seed], nbits
    while left > 7:
        s = (b + a) & M64
        b ^= a
        a = (((a >> 9) | (a << 55)) & M64) ^ ((b << 14) & M64) ^ b
        b = ((b << 36) | (b >> 28)) & M64
        states.append(s >> 32)
        left -= 64 if left > 63 else 32 if left > 31 else 8
    words = states[:nbits >> 6]
    cols = []
    for op, k in build["ops"]:
        if op in ("not", "swap", "rev", "sbox"):
            cols.append(None)
        elif op in ("sub", "add"):
            cols.append([_key(s, k, 64) for s in words])
        elif op == "xor":
            cols.append([_key(s, k, 64) ^ M64 for s in words])
        elif op == "rotl":
            cols.append([_key(s, k, 64) % 63 + 1 for s in words])
        elif op == "rotr":
            cols.append([64 - (_key(s, k, 64) % 63 + 1) for s in words])
        else:
            raise ValueError(op)
    return states, cols


def unscramble(data, nbits, seed, build, cache=None):
    """The plain bits of one scrambled payload (bytes, bit i = byte[i >> 3] >> (i & 7)). seed = nbits ^ actor id.
    `cache`, a dict kept for one replay, holds the schedules already worked out (a 13.10 match has 300 to 450
    payload sizes), up to CACHE_WORDS words in all."""
    buf = bytearray(data[:(nbits + 7) >> 3])
    seed &= M32
    ops = build["ops"]
    sched = cache.get((nbits, seed)) if cache is not None else None
    if sched is None:
        sched = _schedule(nbits, seed, build)
        if cache is not None and cache.get("words", 0) + len(sched[0]) <= CACHE_WORDS:
            cache[(nbits, seed)] = sched
            cache["words"] = cache.get("words", 0) + len(sched[0])
    states, cols = sched
    n64 = nbits >> 6
    if n64:
        v = struct.unpack_from(f"<{n64}Q", buf)
        m55 = 0x5555555555555555
        for (op, _), col in zip(ops, cols):   # each step over all the words at once
            if op == "not":
                v = [x ^ M64 for x in v]
            elif op == "swap":
                v = [((x & m55) << 1) | ((x >> 1) & m55) for x in v]
            elif op == "rev":
                v = [_rev(x, 64) for x in v]
            elif op == "sbox":
                v = struct.unpack(f"<{n64}Q", struct.pack(f"<{n64}Q", *v).translate(SBOX[64]))
            elif op == "sub":
                v = [(x - K) & M64 for x, K in zip(v, col)]
            elif op == "add":
                v = [(x + K) & M64 for x, K in zip(v, col)]
            elif op == "xor":
                v = [x ^ K for x, K in zip(v, col)]
            else:                              # rotl / rotr: a left rotation by 1..63
                v = [((x << r) | (x >> (64 - r))) & M64 for x, r in zip(v, col)]
        struct.pack_into(f"<{n64}Q", buf, 0, *v)
    o, i, left = n64 * 8, n64, nbits - n64 * 64
    if left > 31:
        buf[o:o + 4] = _step(int.from_bytes(buf[o:o + 4], "little"), states[i], 32, ops).to_bytes(4, "little")
        o, i, left = o + 4, i + 1, left - 32
    while left > 7:
        buf[o] = _step(buf[o], states[i], 8, ops)
        o, i, left = o + 1, i + 1, left - 8
    if left > 0:
        buf[o] ^= (0xFF >> (7 - ((nbits - 1) & 7))) & ((states[i] & 0xFF) ^ (build["addend"] & 0xFF))
    return bytes(buf)


# ---------------- reading the plain bits ----------------

def _slice(data, start, n):
    """Bits [start, start + n) of a little-endian bit buffer, moved to start at bit 0."""
    if n <= 0:
        return b""
    v = int.from_bytes(data[start >> 3:((start + n + 7) >> 3) + 1], "little") >> (start & 7)
    return (v & ((1 << n) - 1)).to_bytes((n + 7) >> 3, "little")


def _sub(r, n, Bits):
    if r.p + n > r.n:
        raise EOFError
    s = Bits(r.b, r.p + n, r.p)
    r.p += n
    return s


def _qvec(v, p, scale):
    """A quantised vector at bit p of v (hundredths or tenths of a unit when the flag says so), or raw floats or
    doubles: (x, y, z), and the bit after it."""
    info = (v >> p) & 127
    n, flag = info & 63, info >> 6
    p += 7
    if n:
        sign, m, d = 1 << (n - 1), (1 << n) - 1, scale if flag else 1.0
        return ((((v >> p) & m ^ sign) - sign) / d, (((v >> (p + n)) & m ^ sign) - sign) / d,
                (((v >> (p + 2 * n)) & m ^ sign) - sign) / d), p + 3 * n
    fmt, size = ("<3d", 24) if flag else ("<3f", 12)
    return struct.unpack(fmt, ((v >> p) & ((1 << size * 8) - 1)).to_bytes(size, "little")), p + size * 8


def _last_move(v, n):
    """The newest move in one character's movement stream, its n bits held in the int v (first bit lowest):
    (x, y, z, yaw degrees), or None when it has none; ValueError when the stream doesn't parse. Reads past the end
    see zeros, so a stream that runs out ends in a marker of 0 and is caught by the final length check.
    Each move: 3-bit marker, 25-bit header, 48 bits, packed timestamp, position (hundredths), optional byte, yaw and
    pitch (16 bits each after one bit), velocity, one bit that must be clear."""
    if v & 0xFF != MOVE_MAGIC:
        raise ValueError("magic")
    p, want, last = 8, 1, None
    while True:
        mark = (v >> p) & 7
        p += 3
        if mark == 0:
            break
        if mark != want:
            raise ValueError("marker")
        head = (v >> p) & 0x1FFFFFF
        p += 73                                  # the header and 48 bits
        while (v >> p) & 1:                      # packed timestamp: bytes until one's low bit is clear
            p += 8
        pos, p = _qvec(v, p + 8, 100.0)
        p += 9 if (v >> p) & 1 else 1
        yaw = ((v >> (p + 17)) & 0xFFFF) * 360 / 65536
        p += 33
        if head & 1:
            _, p = _qvec(v, p + 1, 10.0)
        elif (v >> p) & 1:
            raise ValueError("velocity")
        else:
            p += 33
        if (v >> p) & 1:
            raise ValueError("error bit")
        p += 1
        last = (pos[0], pos[1], pos[2], yaw)
        want = want + 1 & 7 or 1
    if p > n:
        raise ValueError("cut short")
    return last


class Decoder:
    """Fed the replay controller's bunches by replay_file's stream walk; keeps everyone's movement RATE times a
    second. Result: `tracks` {character id: (times, xs, ys, yaws) arrays}, `status` "ok" | why not."""

    def __init__(self, build, bits_cls):
        self.build, self.Bits = build, bits_cls
        self.guid = None          # the controller's network id (part of the seed)
        self.rpc = None           # the movement call's field handle, from the stream's exports
        self.pend = None          # a message split over several bunches: [parts, bits, has_guids]
        self.slot = -1
        self.blocks = self.framed = self.messages = self.moved = 0
        self.gave_up = False
        self.tracks = {}
        self.schedules = {}       # unscramble's per-size work, kept for this replay

    def handles(self, names):
        """The replay controller's call names by handle, as exported in the stream."""
        for h, name in names.items():
            if name == RPC:
                self.rpc = h

    def bunch(self, t, data, body, nbits, has_guids, partial, first, final):
        if self.gave_up or not math.isfinite(t):
            self.pend = None  # a split message with a part missing is no message
            return
        slot = int(t * RATE)
        if partial:
            if first:
                self.pend = None
                if slot == self.slot:
                    return
                self.pend = [[(_slice(data, body, nbits), nbits)], nbits, has_guids]
            elif self.pend is not None:
                self.pend[0].append((_slice(data, body, nbits), nbits))
                self.pend[1] += nbits
                if self.pend[1] > PARTIAL_MAX_BITS:
                    self.pend = None
            if not final or self.pend is None:
                return
            parts, nbits, has_guids = self.pend
            self.pend = None
            v, at = 0, 0
            for b, n in parts:
                v |= int.from_bytes(b, "little") << at
                at += n
            payload = v.to_bytes((nbits + 8) >> 3, "little")
        else:
            self.pend = None  # a whole message ends any split one, as in Unreal
            if slot == self.slot:
                return
            payload = _slice(data, body, nbits)
        if self._content(t, payload, nbits, has_guids):
            self.slot = slot

    def _content(self, t, payload, nbits, has_guids):
        r, Bits = self.Bits(payload, nbits), self.Bits
        found = False
        try:
            if has_guids:
                for _ in range(r.bits(16)):
                    r.packed()
            while r.p < r.n:
                r.bit()                              # has rep layout
                if not r.bit():                      # a sub-object's block: nothing of ours follows
                    break
                nb = r.packed()
                if r.p + nb > r.n:
                    break
                plain = unscramble(_slice(payload, r.p, nb), nb, nb ^ (self.guid or 0), self.build, self.schedules)
                r.p += nb
                found |= self._block(t, Bits(plain, nb))
        except EOFError:
            pass
        return found

    def _block(self, t, q):
        """One unscrambled block: (field handle, packed size, value)*. True when it held movement."""
        self.blocks += 1
        found, fields = False, []
        try:
            while q.p < q.n:
                h = q.int_max(256)
                n = q.packed()
                fields.append((h, _sub(q, n, self.Bits)))
        except EOFError:
            if self.blocks >= GIVE_UP_BLOCKS and self.framed < self.blocks * MIN_FRAMED:
                self.gave_up, self.pend = True, None  # the wrong constants: don't spend a whole read on them
            return False
        self.framed += 1
        for h, s in fields:
            if h == (self.rpc if self.rpc is not None else 3):
                self._call(t, s)
                found = True
        return found

    def _call(self, t, r):
        """The movement call: 1 bit, then (handle + 1, size, value)*; handle 1 is the array of character updates,
        each (handle + 1, size, value)*: 2 = the character's network id, 3 = its movement stream."""
        Bits = self.Bits
        self.messages += 1
        moved = self.moved
        try:
            r.bit()
            while r.p < r.n:
                h = r.packed()
                if h == 0:
                    break
                s = _sub(r, r.packed(), Bits)
                if h - 1 != 1:
                    continue
                s.packed()                           # element count
                while s.p < s.n:
                    if s.packed() == 0:              # element index + 1
                        break
                    guid = None
                    while s.p < s.n:
                        h2 = s.packed()
                        if h2 == 0:
                            break
                        n2 = s.packed()
                        e = _sub(s, n2, Bits)
                        if h2 - 1 == 2 and n2 == 32:
                            guid = e.bits(32)
                        elif h2 - 1 == 3 and guid is not None:
                            self._character(t, guid, e)
        except (EOFError, ValueError):
            pass
        if self.moved > moved:  # counted once per call that gave at least one move
            self.moved = moved + 1

    def _character(self, t, guid, r):
        try:
            count = struct.unpack("<i", r.bits(32).to_bytes(4, "little"))[0]
            if count <= 0 or r.n - r.p != count * 8 + 8:
                return
            p = r.p
            r.p += count * 8
            n = count * 8 - r.bits(8)                # less the unused bits at the end
            if n < 8:
                return
            move = _last_move(int.from_bytes(r.b[p >> 3:(p + n + 7) >> 3], "little") >> (p & 7) & ((1 << n) - 1), n)
        except (EOFError, ValueError, struct.error):
            return
        if move is None or not all(math.isfinite(v) for v in move):
            return
        self.moved += 1
        tr = self.tracks.get(guid)
        if tr is None:
            tr = self.tracks[guid] = (array("d"), array("d"), array("d"), array("f"))
        if tr[0] and t <= tr[0][-1]:
            return
        tr[0].append(t)
        tr[1].append(move[0])
        tr[2].append(move[1])
        tr[3].append(move[3])

    @property
    def status(self):
        if self.blocks < MIN_BLOCKS:
            return f"too little movement to check ({self.blocks} blocks)"
        if self.framed < self.blocks * MIN_FRAMED:
            return f"the movement didn't unscramble ({self.framed} of {self.blocks} blocks parsed)"
        if not self.messages:
            return "no movement calls found"
        if self.messages < MIN_MESSAGES:
            return f"too little movement to check ({self.messages} movement calls)"
        if self.moved < self.messages * MIN_FRAMED or len(self.tracks) < 2:
            return f"the movement didn't unscramble ({self.moved} of {self.messages} movement calls decoded)"
        return "ok"
