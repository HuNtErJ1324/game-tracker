"""Work out a new game patch's replay scramble from one of its saved replays (gaming PC, run by hand):

    python -m gametracker valorant-patch [replay file or match id] [--write] [--jobs N]

Riot changes the scramble's constants (movement.BUILDS) with every game patch, and until a patch is listed there its
replays keep the routed estimate. vrfkit publishes constants it extracts from the game's program; this finds them
from a replay alone and never reads the game. It is how 13.11's were found:

1. The replay controller's scrambled content blocks are collected (replay_file's decoder hook). Nearly all of them
   hold the movement call, whose first plain bits follow from the block's length: the call's field handle and
   size, the character array's handle and size, how many characters (1 to 12), the first one's index and the
   header of its network id. Every published build applies up to eight steps, slot 8 down to 1, each one of add,
   sub, xor, rotl, rotr keyed by that slot, or not, swap, rev, sbox, or nothing; and a block's first 64-bit word is
   keyed by its seed alone. So the steps come from meeting in the middle on that word over a couple of dozen
   blocks: slots 8..5 run forward from the scrambled word, 1..4 backward from the plain one.
2. The second word is keyed by the generator's first output, the high half of lane A + lane B: lane B follows from
   the seed, lane A is a 32-bit mix of (seed + addend) and (seed + offset), times a constant. That word's plain bits
   are mostly known too (the rest of the first character's header). Every build so far takes its offset from the
   addend's low 7 bits, so first every addend is tried that way on three blocks (numpy, on all cores but two, below
   normal priority). Only if that finds nothing that decodes the whole replay is every 32-bit mix tried for two
   blocks and the (addend, offset) pairs that give both solved for, assuming nothing about the offset.
3. Look-alike pairs fit the known bits of every second word (the steps are mostly rotations), so the best-ranked
   candidates each decode the whole replay, and the one decoding the most movement calls and character updates
   wins; the right constants decode all of them. When the agent's cached Riot details are for this match
   (data/cache/val_last_match.json), positions are scored against Riot's too.

Prints the movement.BUILDS entry; --write adds it to movement.py (then commit, deploy and restart the agent: saved
replays of that patch are read again on the next sync). Run on a patch that's already listed, it checks the result
against the listed entry instead. Takes a few minutes. Needs numpy (installed with the CS2 demo parser).
"""
import importlib
import json
import math
import os
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

from . import movement, replay_file

M32, M64, MULT = movement.M32, movement.M64, movement.MULT
KEYED = ("add", "sub", "xor", "rotl", "rotr")
PLAIN = ("not", "swap", "rev", "sbox")
COUNTS = range(1, 13)       # characters in one movement call
KEEP = 60000                # scrambled blocks kept from the replay
SAMPLE = 24                 # blocks the steps are found on
RANK = 4000                 # blocks the (addend, offset) candidates are ranked on
CHUNK = 1 << 22             # values per search task
MAX_CHECKS = 12             # candidates decoded in full
MAX_CLASSES = 4             # different transforms among tied step lists that are searched
LOW25 = (1 << 25) - 1
MOVEMENT_BITS = (512, 16000)  # movement blocks whose sizes take two bytes, so word 0 holds the character count
_INV64 = bytearray(256)
for _i, _v in enumerate(movement.SBOX[64]):
    _INV64[_v] = _i
_INV64 = bytes(_INV64)


# ---------------- reading the replay ----------------

class _Collect(movement.Decoder):
    """Stands in for the movement decoder: keeps the controller's scrambled blocks as (bits, seed, bytes)."""

    def __init__(self, build, bits_cls):
        super().__init__(build, bits_cls)
        self.raw = []

    def _content(self, t, payload, nbits, has_guids):
        r = self.Bits(payload, nbits)
        try:
            if has_guids:
                for _ in range(r.bits(16)):
                    r.packed()
            while r.p < r.n:
                r.bit()
                if not r.bit():
                    break
                nb = r.packed()
                if r.p + nb > r.n:
                    break
                if len(self.raw) < KEEP:
                    self.raw.append((nb, (nb ^ (self.guid or 0)) & M32, movement._slice(payload, r.p, nb)))
                r.p += nb
        except EOFError:
            pass
        return False


class _Check(movement.Decoder):
    """The movement decoder, also counting the character updates it tried and decoded."""

    def __init__(self, build, bits_cls):
        super().__init__(build, bits_cls)
        self.tried = self.decoded = 0

    def _character(self, t, guid, r):
        self.tried += 1
        before = self.moved
        super()._character(t, guid, r)
        self.decoded += self.moved > before


def _check(path, build):
    dec = []
    replay_file.read(path, moves=True, decoder=lambda _b, bits: dec.append(_Check(build, bits)) or dec[-1])
    d = dec[0]
    return {"blocks": d.blocks, "framed": d.framed, "calls": d.messages, "moved": d.moved, "tried": d.tried,
            "decoded": d.decoded, "status": d.status}


# ---------------- the known plain bits ----------------

def _packed(v):
    """Unreal's packed int, as bits (first bit first)."""
    out = []
    while True:
        more = v >= 0x80
        b = ((v & 0x7F) << 1) | more
        out += [(b >> i) & 1 for i in range(8)]
        v >>= 7
        if not more:
            return out


def _size_for(total, before=0):
    """The size s with before + its packed length + s == total, or None."""
    for nbytes in range(1, 6):
        s = total - before - 8 * nbytes
        if s >= 0 and len(_packed(s)) == 8 * nbytes:
            return s
    return None


@lru_cache(maxsize=None)
def _plain(nb, rpc, count):
    """(word 0, word 1's known-bits mask, their values) of a movement block of nb bits holding `count` characters,
    or None when no sizes fit. After the start come the first character's 32-bit network id (high half zero) and
    the packed handle of its movement stream."""
    s1 = _size_for(nb, 8)
    s2 = _size_for(s1 - 17) if s1 is not None else None  # less the bit, array handle and closing 0
    if s2 is None:
        return None
    bits = ([(rpc >> i) & 1 for i in range(8)] + _packed(s1) + [0] + _packed(2) + _packed(s2) + _packed(count)
            + _packed(1) + _packed(3) + _packed(32))
    if len(bits) < 64:
        return None
    bits += [None] * 16 + [0] * 16 + _packed(4)
    w0 = sum(b << i for i, b in enumerate(bits[:64]))
    mask = target = 0
    for i in range(64, min(128, len(bits))):
        if bits[i] is not None:
            mask |= 1 << (i - 64)
            target |= bits[i] << (i - 64)
    return w0, mask, target


# ---------------- the steps, one 64-bit word at a time ----------------

def _fwd(op, v, s):
    name, k = op
    if name == "not":
        return v ^ M64
    if name == "swap":
        return movement._swap(v, 64)
    if name == "rev":
        return movement._rev(v, 64)
    if name == "sbox":
        return movement._sbox(v, 64)
    K = movement._key(s, k, 64)
    if name == "add":
        return (v + K) & M64
    if name == "sub":
        return (v - K) & M64
    if name == "xor":
        return v ^ K ^ M64
    r = K % 63 + 1
    return movement._rotl(v, r if name == "rotl" else 64 - r, 64)


def _inv(op, v, s):
    name, k = op
    if name in ("not", "swap", "rev"):
        return _fwd(op, v, s)
    if name == "sbox":
        return int.from_bytes(v.to_bytes(8, "little").translate(_INV64), "little")
    K = movement._key(s, k, 64)
    if name == "add":
        return (v - K) & M64
    if name == "sub":
        return (v + K) & M64
    if name == "xor":
        return v ^ K ^ M64
    r = K % 63 + 1
    return movement._rotl(v, 64 - r if name == "rotl" else r, 64)


def _run(ops, v, s):
    for op in ops:
        v = _fwd(op, v, s)
    return v


def _choices(slot):
    return [(n, slot) for n in KEYED] + [(n, 0) for n in PLAIN] + [None]


def find_steps(sample, rpc, slots=8):
    """(blocks that fit some step list, Counter of step lists by how many sample blocks they fit)."""
    order = list(range(slots, 0, -1))
    first, second = order[:len(order) // 2], order[len(order) // 2:]
    votes, fit = Counter(), 0
    for nb, seed, raw in sample:
        layer = [((), int.from_bytes(raw[:8], "little"))]
        for slot in first:
            layer = [(seq + (op,), v if op is None else _fwd(op, v, seed)) for seq, v in layer for op in _choices(slot)]
        ahead = defaultdict(list)
        for seq, v in layer:
            ahead[v].append(seq)
        found = set()
        for count in COUNTS:
            plain = _plain(nb, rpc, count)
            if plain is None:
                continue
            layer = [((), plain[0])]
            for slot in reversed(second):
                layer = [((op,) + seq, v if op is None else _inv(op, v, seed)) for seq, v in layer
                         for op in _choices(slot)]
            for seq2, v in layer:
                for seq1 in ahead.get(v, ()):
                    found.add(tuple(o for o in seq1 + seq2 if o is not None))
        fit += bool(found)
        votes.update(found)
    return fit, votes


# ---------------- the addend and offset ----------------

def _lane_b(seed):
    return ((((((seed >> 15) ^ seed) >> 12) ^ ((seed << 25) & M32) ^ seed) & M32) * MULT) & M64


def _mix(sp):
    return ((((sp >> 15) ^ sp) >> 12) ^ sp) & M32


def _np_steps(np, v, s, ops):
    U = np.uint64
    m55 = U(0x5555555555555555)
    for op, k in ops:
        if op == "not":
            v = ~v
        elif op == "swap":
            v = ((v & m55) << U(1)) | ((v >> U(1)) & m55)
        elif op == "rev":
            for sh, m in ((1, 0x5555555555555555), (2, 0x3333333333333333), (4, 0x0F0F0F0F0F0F0F0F),
                          (8, 0x00FF00FF00FF00FF)):
                v = ((v & U(m)) << U(sh)) | ((v >> U(sh)) & U(m))
            v = (v << U(32)) | (v >> U(32))
        elif op == "sbox":
            v = np.frombuffer(movement.SBOX[64], dtype=np.uint8)[np.ascontiguousarray(v).view(np.uint8)].view(np.uint64)
        else:
            K = ((s >> U(k)) | (s << U(32 - k))) & U(M32)
            if op == "add":
                v = v + K
            elif op == "sub":
                v = v - K
            elif op == "xor":
                v = v ^ (K ^ U(M64))
            else:
                r = K % U(63) + U(1)
                if op == "rotr":
                    r = U(64) - r
                v = (v << r) | (v >> (U(64) - r))
    return v


def _mix_task(task):
    """Every 32-bit lane-A mix in one chunk that unscrambles each block's word 1 to its known bits."""
    import numpy as np
    start, blocks, ops = task
    U = np.uint64
    m = np.arange(start, start + CHUNK, dtype=U)
    a = m * U(MULT)
    out = []
    for b, c1, mask, target in blocks:
        v = _np_steps(np, np.full(CHUNK, c1, dtype=U), (a + U(b)) >> U(32), ops)
        out.append([int(x) for x in m[(v & U(mask)) == U(target)]])
    return out


def _solve_task(task):
    """Every seed + addend in one chunk whose mix agrees with a found mix in the 25 bits the offset can't touch."""
    import numpy as np
    start, lows = task
    sp = np.arange(start, start + CHUNK, dtype=np.uint64)
    g = (((sp >> np.uint64(15)) ^ sp) >> np.uint64(12)) ^ sp
    return [int(x) for x in sp[np.isin(g & np.uint64(LOW25), np.array(lows, dtype=np.uint64))]]


def _lower_priority():
    """Search workers run below normal priority, so the PC stays usable (it may be the one you play on)."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # typed: the untyped handle is cut to 32 bits
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            k32.SetPriorityClass.restype = wintypes.BOOL
            k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except Exception:
        pass


def _pool_map(fn, tasks, jobs, label):
    out, t0, step = [], time.time(), max(1, len(tasks) // 10)
    with ProcessPoolExecutor(max_workers=jobs, initializer=_lower_priority) as pool:
        for i, res in enumerate(pool.map(fn, tasks, chunksize=4)):
            out.append(res)
            if (i + 1) % step == 0:
                print(f"  {label}: {100 * (i + 1) // len(tasks)}% ({time.time() - t0:.0f} s)", flush=True)
    return out


def _rule_task(task):
    """Addends in one chunk that unscramble each block's word 1 to its known bits, with the offset taken from the
    addend's low 7 bits as in every build so far (then seed + offset and seed + addend share their low 7 bits)."""
    import numpy as np
    start, blocks, ops = task
    U = np.uint64
    addend = np.arange(start, start + CHUNK, dtype=U)
    for seed, b, c1, mask, target in blocks:
        sp = (addend + U(seed)) & U(M32)
        mix = ((((sp >> U(15)) ^ sp) >> U(12)) ^ sp) ^ ((sp & U(127)) << U(25))
        v = _np_steps(np, np.full(len(addend), c1, dtype=U), (mix * U(MULT) + U(b)) >> U(32), ops)
        addend = addend[(v & U(mask)) == U(target)]
        if not len(addend):
            break
    return [int(x) for x in addend]


def find_addends_by_rule(usable, ops, jobs):
    """[(addend, offset mod 128)] following the offset rule that give three blocks' word 1."""
    picked, seen = [], set()
    for u in usable:
        if u[0] not in seen:
            picked.append((u[0], _lane_b(u[0]), u[1], u[2], u[3]))
            seen.add(u[0])
        if len(picked) == 3:
            break
    found = _pool_map(_rule_task, [(s, picked, ops) for s in range(0, 1 << 32, CHUNK)], jobs, "addends")
    return [(a, a & 127) for res in found for a in res]


def find_addends(usable, ops, jobs):
    """[(addend, offset mod 128)] that give two blocks' word 1, assuming nothing about the offset."""
    a, b = usable[0], next(u for u in usable[1:] if u[0] != usable[0][0])
    blocks = [(_lane_b(x[0]), x[1], x[2], x[3]) for x in (a, b)]
    hits = [[], []]
    for res in _pool_map(_mix_task, [(s, blocks, ops) for s in range(0, 1 << 32, CHUNK)], jobs, "mixes"):
        for i in (0, 1):
            hits[i] += res[i]
    print(f"  lane mixes that fit: {len(hits[0])} for one block, {len(hits[1])} for the other", flush=True)
    if not hits[0] or not hits[1]:
        return []
    by_low = defaultdict(list)
    for h in hits[0]:
        by_low[h & LOW25].append(h)
    other = set(hits[1])
    sps = [x for res in _pool_map(_solve_task, [(s, sorted(by_low)) for s in range(0, 1 << 32, CHUNK)], jobs,
                                  "addends") for x in res]
    seed_a, seed_b, found = a[0], b[0], set()
    for sp in sps:
        g = _mix(sp)
        addend = (sp - seed_a) & M32
        for h in by_low.get(g & LOW25, ()):
            o7 = ((((h ^ g) >> 25) & 127) - seed_a) & 127
            if (_mix((seed_b + addend) & M32) ^ (((seed_b + o7) & 127) << 25)) in other:
                found.add((addend, o7))
    return sorted(found)


def rank(pairs, usable, ops):
    """[(blocks whose word 1 fits, addend, offset mod 128)], best first."""
    import numpy as np
    U = np.uint64
    seeds = np.array([u[0] for u in usable], dtype=U)
    c1 = np.array([u[1] for u in usable], dtype=U)
    mask = np.array([u[2] for u in usable], dtype=U)
    target = np.array([u[3] for u in usable], dtype=U)
    lane_b = np.array([_lane_b(u[0]) for u in usable], dtype=U)
    out = []
    for addend, o7 in pairs:
        sp = (seeds + U(addend)) & U(M32)
        mix = ((((sp >> U(15)) ^ sp) >> U(12)) ^ sp) ^ (((seeds + U(o7)) & U(127)) << U(25))
        v = _np_steps(np, c1, (mix * U(MULT) + lane_b) >> U(32), ops)
        out.append((int(((v & mask) == target).sum()), addend, o7))
    return sorted(out, reverse=True)


def _build(addend, o7, ops):
    return {"addend": addend, "off": o7 if o7 < 64 else 128 - o7, "add": o7 < 64, "ops": tuple(ops)}


def _o7(build):
    """A build's offset as added, mod 128 (only that much of it reaches the generator)."""
    return (build["off"] if build["add"] else -build["off"]) & 127


def _fmt_pair(addend, o7):
    return f"0x{addend:08X} {'+' if o7 < 64 else '-'}0x{o7 if o7 < 64 else 128 - o7:02X}"


def _full(score):
    """Every movement call and every character update in it decoded."""
    return bool(score and score["calls"] and score["moved"] == score["calls"] and score["decoded"] == score["tried"])


# ---------------- scoring against Riot's positions ----------------

def _riot_score(path, mid, patch, build):
    """Plant/defuse and killer position errors (m) against Riot's, when the agent's cached details are this match's."""
    from ...config import CACHE_DIR
    from . import content as ct, paths, tracks
    try:
        with open(os.path.join(CACHE_DIR, "val_last_match.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if (d.get("matchInfo") or {}).get("matchId", "").lower() != mid.lower():
        return None
    had = movement.BUILDS.get(patch)
    movement.BUILDS[patch] = build
    try:
        raw = replay_file.read(path, moves=True)
        static = ct.load()
        puuid = d["players"][0]["subject"]
        rec, why = paths.build(raw, d, puuid, static)
        tr = tracks.build(d, puuid, static)
    finally:
        if had is None:
            movement.BUILDS.pop(patch, None)
        else:
            movement.BUILDS[patch] = had
    if not rec:
        return {"why": why}
    stored = {r["n"]: r for r in rec["rounds"]}
    errs = {"plant/defuse": [], "killer": []}
    for R in tr["rounds"]:
        P = stored.get(R["n"])
        if not P:
            continue
        planes = paths.decode(P, len(tr["players"]))
        moments = {x["t"] for x in (R.get("plant"), R.get("defuse")) if x}
        killers = {(k[0], k[1]) for k in R["kills"]}
        for t, p, x, y, *_ in R["pos"]:
            kind = "plant/defuse" if t in moments else "killer" if (t, p) in killers else None
            f = (t - rec["t0"]) * rec["hz"]
            i = math.floor(f)
            xs, ys, _ = planes[p]
            if kind and 0 <= i < len(xs) - 1 and xs[i] is not None and xs[i + 1] is not None:
                gx = (xs[i] + (xs[i + 1] - xs[i]) * (f - i)) * 1000
                gy = (ys[i] + (ys[i + 1] - ys[i]) * (f - i)) * 1000
                errs[kind].append(math.hypot(gx - x, gy - y) / tr["m"])
    return {"matched": rec["matched"], "errs": {k: sorted(v) for k, v in errs.items()}}


# ---------------- the command ----------------

def _replay(arg):
    """(path, None) for the replay to work on, or (None, why not). Without an argument: the newest saved replay,
    which must be from a patch movement.BUILDS doesn't list."""
    if arg:
        path = arg if os.path.exists(arg) else os.path.join(replay_file.DEMOS, arg + ".vrf")
        return (path, None) if os.path.exists(path) else (None, "No such replay.")
    try:
        names = [os.path.join(replay_file.DEMOS, f) for f in os.listdir(replay_file.DEMOS) if f.endswith(".vrf")]
    except OSError:
        names = []
    for path in sorted(names, key=os.path.getmtime, reverse=True):
        try:
            patch = replay_file.read(path, events_only=True)["patch"]
        except Exception:  # half-written or not a replay: the next one
            continue
        if not patch:
            continue
        if movement.build_for(patch):
            return None, (f"The newest saved replay ({os.path.basename(path)}) is from {patch}, which is already "
                          "listed. Name a replay to check a listed patch or to work out an older one.")
        return path, None
    return None, f"No readable saved replays in {replay_file.DEMOS}."


def _entry(patch, build, mid):
    items = [f'("{o}", {k})' for o, k in build["ops"]]
    if len(items) == 1:
        items[0] += ","  # a one-step tuple
    pad = " " * (len(patch) + 9)
    lines, cur = [], f'{pad}"ops": ('
    for i, o in enumerate(items):
        piece = o + (", " if i < len(items) - 1 else "")
        if len(cur) + len(piece) > 114:
            lines.append(cur.rstrip())
            cur = pad + " " * 8
        cur += piece
    lines.append(cur + ")},")
    return (f"    # Worked out from replay {mid} by `python -m gametracker valorant-patch`.\n"
            f'    "{patch}": {{"addend": 0x{build["addend"]:08X}, "off": 0x{build["off"]:02X}, "add": {build["add"]},\n'
            + "\n".join(lines))


def _write(patch, build, mid):
    """Adds the entry to movement.py's BUILDS; True once the module, loaded again, lists exactly `build`. On any
    failure the file is put back as it was."""
    path = movement.__file__
    with open(path, "rb") as f:
        before = f.read()
    src = before.decode("utf-8")
    nl = "\r\n" if "\r\n" in src else "\n"
    text = src.replace("\r\n", "\n")
    start = text.index("BUILDS = {")
    end = text.index("\n}\n", start)
    text = text[:end] + "\n" + _entry(patch, build, mid) + text[end:]
    try:
        compile(text, path, "exec")
    except SyntaxError:
        return False
    with open(path, "wb") as f:
        f.write(text.replace("\n", nl).encode("utf-8"))
    try:
        importlib.reload(movement)
        ok = movement.build_for(patch) == build
    except Exception:
        ok = False
    if not ok:
        with open(path, "wb") as f:
            f.write(before)
        importlib.reload(movement)
    return ok


def _pct(a, b):
    return f"{a}/{b} ({math.floor(10000 * a / b) / 100:.2f}%)" if b else f"{a}/0"  # never rounds a shortfall to 100%


def _classes(tied):
    """The tied step lists grouped by what they do to words keyed by the generator (random keys, 64, 32 and 8-bit
    words), shortest first, each group as its shortest list. Word 0 can't tell some apart: every movement block's
    seed (bit count XOR the controller's id) has the same low bits, so e.g. 'add 3, sub 2' and 'sub 3' agree there."""
    import random
    rng = random.Random(7)
    probes = [(rng.getrandbits(w), rng.getrandbits(32), w) for w in (64, 32, 8) for _ in range(48)]
    groups = {}
    for ops in tied:
        sig = tuple(movement._step(v, s, w, ops) for v, s, w in probes)
        groups.setdefault(sig, ops)
    return list(groups.values())


def _usable(moving, ops, rpc):
    """(seed, scrambled word 1, its known-bits mask, their values) for the movement blocks whose word 0 unscrambles
    to a known start."""
    out = []
    for nb, seed, raw in moving:
        if len(raw) < 16:
            continue
        w0 = _run(ops, int.from_bytes(raw[:8], "little"), seed)
        for count in COUNTS:
            plain = _plain(nb, rpc, count)
            if plain and plain[0] == w0:
                out.append((seed, int.from_bytes(raw[8:16], "little"), plain[1], plain[2]))
                break
    return out


def main(args):
    try:
        import numpy  # noqa: F401
    except ImportError:
        print("This needs numpy: pip install numpy (in the tracker's Python).")
        return 1
    path, why = _replay(args.replay)
    if not path:
        print(why)
        return 1
    jobs = args.jobs or max(1, (os.cpu_count() or 2) - 2)
    t0 = time.time()
    col = []
    info = replay_file.read(path, moves=True, decoder=lambda _b, bits: col.append(_Collect(None, bits)) or col[-1])
    col = col[0]
    patch, mid = info["patch"], info["match_id"]
    if not patch:
        print("This replay doesn't say which game patch it's from, so its constants couldn't be listed.")
        return 1
    listed = movement.build_for(patch)
    print(f"Replay {mid} ({patch}, {info.get('map', '?')}): {len(col.raw)} controller blocks, movement call handle "
          f"{col.rpc}, controller id {col.guid} ({time.time() - t0:.0f} s)", flush=True)
    if col.rpc is None or col.guid is None or not col.raw:
        print("The replay controller or its movement call wasn't found: the replay's layout has changed.")
        return 1
    moving = [b for b in col.raw if MOVEMENT_BITS[0] <= b[0] < MOVEMENT_BITS[1]]
    sample = moving[::max(1, len(moving) // SAMPLE)][:SAMPLE]

    t1 = time.time()
    fit, votes = find_steps(sample, col.rpc, args.slots)
    best = max(votes.values(), default=0)
    if best < max(8, 0.75 * len(sample)):
        print(f"No step list fits most blocks (best fits {best} of {len(sample)}): the transform or the movement "
              f"call's layout has changed beyond what this script knows.")
        return 1
    tied = sorted((ops for ops, v in votes.items() if v == best), key=lambda o: (len(o), repr(o)))
    classes = _classes(tied)[:MAX_CLASSES]
    print(f"Steps: {best} of {len(sample)} sample blocks fit {_fmt(classes[0])}"
          + (f" ({len(tied)} ways of writing it tie" if len(tied) > 1 else "")
          + (f"; they do {len(classes)} different things to later words, each tried in turn" if len(classes) > 1
             else "") + (")" if len(tied) > 1 else "") + f" ({time.time() - t1:.0f} s)", flush=True)

    score = build = None
    checked = set()
    usable_for = {}
    for search in (find_addends_by_rule, find_addends):  # the rule first: it is quicker and leaves fewer look-alikes
        label = "with the offset rule" if search is find_addends_by_rule else "assuming nothing about the offset"
        for ops in classes:
            if ops not in usable_for:
                usable_for[ops] = _usable(moving, ops, col.rpc)
                print(f"Movement blocks whose first word unscrambles to a known start with {_fmt(ops)}: "
                      f"{_pct(len(usable_for[ops]), len(moving))}", flush=True)
            usable = usable_for[ops]
            if len(usable) < 50:
                continue
            t2 = time.time()
            print(f"Addend search, {label}" + (f", steps {_fmt(ops)}" if len(classes) > 1 else "") + ":", flush=True)
            pairs = search(usable, ops, jobs)
            if not pairs:
                print("  no addend fits", flush=True)
                continue
            ranking = usable[:: max(1, len(usable) // RANK)]
            ranked = rank(pairs, ranking, ops)
            print(f"  {len(pairs)} (addend, offset) pairs fit; on {len(ranking)} movement blocks' second word the "
                  "best fit " + ", ".join(f"{n} ({_fmt_pair(a, o)})" for n, a, o in ranked[:5])
                  + f" ({time.time() - t2:.0f} s)", flush=True)
            # Look-alike pairs can fit every second word; only the whole replay tells them apart, by how many
            # movement calls and character updates decode (a look-alike loses whole calls before any is tried).
            t3 = time.time()
            for n, addend, o7 in [r for r in ranked if r[0] >= ranked[0][0] * 0.995][:MAX_CHECKS]:
                if (addend, o7, ops) in checked:
                    continue
                checked.add((addend, o7, ops))
                b = _build(addend, o7, ops)
                s = _check(path, b)
                print(f"  whole replay with {_fmt_pair(addend, o7)}: movement calls {_pct(s['moved'], s['calls'])}, "
                      f"character updates {_pct(s['decoded'], s['tried'])}", flush=True)
                if score is None or (s["moved"], s["decoded"], (addend & 127) == o7) > (
                        score["moved"], score["decoded"], (build["addend"] & 127) == _o7(build)):
                    score, build = s, b
                if _full(score):
                    break
            print(f"  ({time.time() - t3:.0f} s)", flush=True)
            if _full(score):
                break
        if _full(score):
            break
    if score is None:
        print("No addend fits: the generator or the movement call's layout has changed.")
        return 1
    full = _full(score)
    print(f"Best: {_fmt_pair(build['addend'], _o7(build))} with {_fmt(build['ops'])}: blocks framed "
          f"{_pct(score['framed'], score['blocks'])}, movement calls {_pct(score['moved'], score['calls'])}, "
          f"character updates {_pct(score['decoded'], score['tried'])}; decoder status: {score['status']}")
    print("Offset is the addend's low 7 bits, as in every published build: "
          + ("yes" if _o7(build) == (build["addend"] & 0x7F) else "NO (check this one with care)"))
    riot = _riot_score(path, mid, patch, build) if score["status"] == "ok" else None
    if riot and "errs" in riot:
        print(f"Riot's positions ({riot['matched']} players matched): " + "; ".join(
            f"{k} n={len(v)} median {v[len(v) // 2] * 100:.1f} cm, max {v[-1] * 100:.1f} cm"
            for k, v in riot["errs"].items() if v))
    elif riot:
        print(f"Riot's positions: not scored ({riot['why']})")
    else:
        print("Riot's positions: not scored (the agent's cached match details are for another match)")
    print(f"Done in {time.time() - t0:.0f} s.\n")

    if listed:
        same = all(movement.unscramble(raw, nb, seed, listed) == movement.unscramble(raw, nb, seed, build)
                   for nb, seed, raw in col.raw[::max(1, len(col.raw) // 3000)])
        print(f"{patch} is already listed; the result {'unscrambles exactly like' if same else 'DIFFERS from'} "
              f"the listed entry on {min(len(col.raw), 3000)} blocks.")
        return 0 if same else 1
    if not full:
        print("Not every character update decoded, so this isn't written. Best guess:")
        print(_entry(patch, build, mid))
        return 1
    print("Add to movement.BUILDS:\n" + _entry(patch, build, mid))
    if args.write:
        ok = _write(patch, build, mid)
        print("\nWritten to movement.py." if ok else "\nWriting to movement.py didn't take: add it by hand.")
        if ok:
            print("Then commit, deploy and restart the agent: saved replays of this patch are read on its next sync.")
        return 0 if ok else 1
    return 0


def _fmt(ops):
    return ", ".join(f"{o} {k}" if o in KEYED else o for o, k in ops)
