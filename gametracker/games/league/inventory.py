"""Everyone's item purchases from a League replay (gaming PC), from the file alone.

The game server tells every client when an item goes into a player's inventory slot and when a slot is emptied, in
two packet types of their own. Most of their fields stay scrambled; three are read:

- the item number, a little-endian base-128 varint (7 bits a byte, the top bit says another byte follows), each
  byte scrambled: on 16.23 as ((x ^ 0x0F) + 0xE9) & 0xFF, on 16.24 by a table with no formula behind it;
- the slot it went into: a 3-bit code that names slots 0-2, or else one more byte after the item number (at the end
  of an emptying packet) that names the other slots (6 is the trinket; 7 is a hidden slot: Viego's passive on 16.23,
  the role quest's on 16.24);
- where the item number starts: four bytes earlier when the packet's first byte says the optional field before it
  is left out (and on 16.24, one byte later when the byte before it says an extra byte comes first).

Worked out on patch 16.23 against the item lists the game's own Live Client Data API reported, every second, while a
replay of the same match played (the game serves that API during replays too, once EnableReplayApi=1 is set in its
game.cfg; nothing reads the game's memory): 184 of 190 item packets matched the item a player gained right then,
and inventories rebuilt from the packets alone matched the live lists slot for slot in 90% of the snapshots (used-up
consumables and slot swaps make the rest). Patch 16.24 was worked out from nine of your own games' live logs (every
player's items every 2 s) and each replay's final items, without watching a replay: the item table holds only the
bytes those games' items used, so an item no one bought in them yet doesn't read. Each replay is checked against
itself before its purchases are used: the rebuilt inventories must hold the players' final items from the replay's
stats block. A patch whose packets differ fails that check (or isn't listed), and the match keeps the live log's
purchases, if any.

What counts as a purchase: an item put in a slot that didn't already hold it (after an undo and a rebuy the server
sends the slot again), taking the packets of a moment in the order they came. The same item taken out of another
slot at that moment was moved, not bought. An item taken out at the same moment another goes in was built into it;
taken out on its own it was sold, undone or used up (replay.py tells a sale from a jungle pet growing up by where
its owner was: you can only sell in your fountain or while dead). Viego's possessions swap his whole inventory at one
moment (three or more slots emptied and two or more filled): those are neither purchases nor sales. On 16.24 the
role quest's slot holds a hidden quest item from the start, then a support's control wards and a marksman's boots
once moved there: what's put in it is never a purchase. Not read: the undo packet itself, potion charges, slot
swaps.
"""
from collections import Counter


def _bytes(hexes):
    """A 256-entry unscramble table from 512 hex digits, "--" for a byte value no game has shown yet."""
    return tuple(None if hexes[i:i + 2] == "--" else int(hexes[i:i + 2], 16) for i in range(0, 512, 2))


# Per patch: the item-into-slot and slot-emptied packet types; how a scrambled byte of the item number unscrambles;
# where the item number starts ("short": (mask, value) on the first byte means 4 rather than 8; "push": codes in
# bits 4-6 of the byte before it that move it one byte later); the slot codes ("low": (shift, {3-bit code in the
# byte two before the start: slot 0-2}), "ext": {the byte after the item number: slot}, "hidden": extra bytes
# whose slot isn't one of the player's, "quest": slots whose items aren't bought); and in a slot-emptied packet
# ("empty_low": (byte, shift, {code: slot}); a 7-byte one names its slot by its last byte, from "ext").
PATCHES = {
    "16.23": {"put": 0x0348, "empty": 0x031D, "bytes": tuple(((c - 0xE9) & 0xFF) ^ 0x0F for c in range(256)),
              "short": (0x38, 0x20), "push": (), "low": (0, {5: 0, 1: 1, 7: 2}),
              "ext": {0x9E: 3, 0x24: 4, 0x50: 5, 0xF6: 6, 0x83: 7}, "hidden": (), "quest": (),
              "empty_low": (0, 3, {5: 0, 1: 1, 7: 2})},
    "16.24": {"put": 0x0508, "empty": 0x00E1, "bytes": _bytes(
                  "9b96c834c7--eb----be--------d8bda7db--91--8b--------------8d----"
                  "--dc--ef--------8f--81--3e--a2--a9abe694cc------fd------10--ba--"
                  "a8b4----17------f4--86------cba5--caece0--------a6--d9a4--------"
                  "------------9f--d288--ff----e9--fbf3d1--80ae1bd3--33----bf------"
                  "--e3--12--9d--89----99--31----------------0f--ce----------------"
                  "d6--f5----a3--c9--d5------f1----e2e7----fa--d718fe93--a09ec6----"
                  "------------9acfac--ee--1e828ed407--1fc1--24e585------08------13"
                  "da84----83--c08c87aa----f6------------97--19--90e41dd092f99c--1a"),
              "short": (0x0F, 0x06), "push": (3, 5, 6, 7), "low": (1, {7: 0, 1: 1, 3: 2}),
              "ext": {0x40: 3, 0xCB: 4, 0xB0: 5, 0x32: 6, 0x77: 7}, "hidden": (0x34,), "quest": (7,),
              "empty_low": (1, 0, {7: 0, 4: 1, 5: 2})},
}
SWAP = (3, 2)        # slots emptied and filled at one moment: Viego swapping his whole inventory, not a shop visit
MATCH = 0.85         # share of the players' final items the rebuilt inventories must hold
HIDDEN = "hidden"    # a packet about a slot that isn't one of the player's


def _item(pl, at, k):
    """(item id, index after it) from the scrambled varint at pl[at], or (None, None)."""
    v = shift = 0
    for i in range(at, min(len(pl), at + 4)):
        b = k["bytes"][pl[i]]
        if b is None:
            return None, None  # a byte no game has shown yet
        v |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return v, i + 1
    return None, None


def _put(pl, k):
    """(slot, item id) from an item-into-slot packet, HIDDEN, or None."""
    mask, value = k["short"]
    base = 4 if pl and (pl[0] & mask) == value else 8
    if len(pl) <= base:
        return None
    at = base + 1 if (pl[base - 1] >> 4) & 7 in k["push"] else base
    item, end = _item(pl, at, k)
    if not item:
        return None
    shift, low = k["low"]
    slot = low.get((pl[base - 2] >> shift) & 7)
    if slot is None and end < len(pl):
        if pl[end] in k["hidden"]:
            return HIDDEN
        slot = k["ext"].get(pl[end])
    return None if slot is None else (slot, item)


def _empty(pl, k):
    """The slot a slot-emptied packet names, HIDDEN, or None."""
    at, shift, low = k["empty_low"]
    if len(pl) > 6 and (pl[6] in k["ext"] or pl[6] in k["hidden"]):
        return HIDDEN if pl[6] in k["hidden"] else k["ext"][pl[6]]
    return low.get((pl[at] >> shift) & 7) if len(pl) > at else None


def read(walk, heroes, patch, finals):
    """({hero index: [[t, item id, when it was taken out on its own or None]]}, how) for the champions (network ids
    in the stats block's order), or (None, why not). walk(visit) calls visit(t, type, sender, data, offset, length)
    for every packet; finals: each player's final items (ITEM0-6 from the stats block), the check."""
    k = PATCHES.get(patch)
    if not k:
        return None, f"items: no item packets known for patch {patch} yet"
    idx = {h: i for i, h in enumerate(heroes)}
    moments, bad = {}, 0  # (t, hero index) -> [("put", slot, item) | ("empty", slot)], in the order they came

    def visit(t, typ, param, data, p, size):
        nonlocal bad
        if param not in idx or typ not in (k["put"], k["empty"]):
            return
        pl = bytes(data[p:p + size])
        got = _put(pl, k) if typ == k["put"] else _empty(pl, k)
        if got is None:
            bad += 1
        elif got != HIDDEN:
            op = ("put",) + got if typ == k["put"] else ("empty", got)
            moments.setdefault((round(t, 2), idx[param]), []).append(op)

    walk(visit)
    inv = [{} for _ in heroes]     # slot -> item
    whose = [{} for _ in heroes]   # slot -> index in buys of the purchase that put its item there
    buys = [[] for _ in heroes]
    for (t, i), ops in sorted(moments.items()):
        emptied = sum(op[0] == "empty" for op in ops)
        put = len(ops) - emptied
        swap = emptied >= SWAP[0] and put >= SWAP[1]  # Viego taking or leaving a body
        gone = []  # [slot, item, purchase] taken out this moment
        for op in ops:
            s = op[1]
            if op[0] == "empty":
                if s in inv[i]:
                    gone.append([s, inv[i].pop(s), whose[i].pop(s, None)])
                continue
            item = op[2]
            if inv[i].get(s) == item:
                continue  # sent again (after an undo and a rebuy, say)
            inv[i][s] = item
            whose[i].pop(s, None)
            if swap:
                continue
            moved = next((g for g in gone if g[1] == item and g[0] != s), None)
            if moved:  # the same item out of another slot at the same moment: moved there, not bought
                gone.remove(moved)
                if moved[2] is not None:
                    whose[i][s] = moved[2]
            elif s not in k["quest"]:
                whose[i][s] = len(buys[i])
                buys[i].append([round(t, 1), item, None])
        if not put and not swap:
            for s, item, b in gone:
                if b is not None:
                    buys[i][b][2] = round(t, 1)  # taken out on its own: sold, undone or used up
    have = total = 0
    for i, fin in enumerate(finals[:len(heroes)]):
        want = Counter(x for x in fin if x)
        have += sum((want & Counter(inv[i].values())).values())
        total += sum(want.values())
    n = sum(len(b) for b in buys)
    if not total or have < MATCH * total:
        return None, (f"items: the item packets don't rebuild the players' final items ({have} of {total} held"
                      + (f"; {bad} packets unread" if bad else "") + ")")
    return ({i: b for i, b in enumerate(buys)},
            f"{have} of {total} final items in the inventories rebuilt from {n} purchases "
            f"(types {k['put']:#06x}, {k['empty']:#06x})")
