"""Stored CS2 matches come from two sources: live tracking (GSI, round totals) and downloaded demos (positions too)."""
from ... import db
from .common import GAME_ID


def kills_in(r):
    """Kills in a round: a number for live-tracked rounds, a list (with positions) for demo rounds."""
    k = r.get("kills")
    return len(k) if isinstance(k, list) else (k or 0)


def hs_in(r):
    k = r.get("kills")
    return sum(1 for x in k if x.get("hs")) if isinstance(k, list) else (r.get("hs") or 0)


def merge_demo_matches():
    """A parsed demo replaces the live-tracked (GSI) copy of the same match: same map, score and K/D."""
    rows = db.matches(GAME_ID, 300)
    gsi = [r for r in rows if (r["data"] or {}).get("source") == "gsi"]
    for d in rows:
        dd = d["data"] or {}
        if dd.get("source") != "demo":
            continue
        for g in gsi:
            gd = g["data"]
            if (gd.get("map_raw") == dd.get("map_raw")
                    and sorted([gd.get("rounds_won") or 0, gd.get("rounds_lost") or 0]) == sorted([dd["rounds_won"], dd["rounds_lost"]])
                    and gd.get("kills") == dd.get("kills") and gd.get("deaths") == dd.get("deaths")):
                if not dd.get("start_exact"):
                    dd["start"] = gd["start"]  # the demo file's time is when it was downloaded
                dd["queue"] = gd.get("queue") or dd.get("queue")
                dd["merged_from"] = g["id"]
                db.ingest([], [{"id": d["id"], "game_id": GAME_ID, "ts": dd["start"], "data": dd}])
                db.delete_match(g["id"])
                gsi.remove(g)
                break
