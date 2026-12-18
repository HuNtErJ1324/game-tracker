"""The demo's improvement loop, death reviews, coach conversations and tips.

Everything here is written for the demo from its own numbers, the way the real prompts ask for it: two focus habits
in VALORANT, Claude-style reviews of the newest matches' deaths, earlier coach conversations (on Claude and on GPT
models), and the tips on game pages.
"""
import json
import time

from .common import CS2, DL, ER, FOCUS, LOL, R, VAL


def seed(val_matches, sessions, now):
    _improve(val_matches, now)
    said = _coach(val_matches, now)
    _tips(val_matches, now, said)


# ---------------- improvement loop ----------------

def _improve(val_matches, now):
    """Two focus habits started a couple of weeks ago (one graduated before that), and Claude-style reviews of the
    newest matches' deaths. The reviews are written here from each death's facts, the way the review prompt asks."""
    from .. import db, improve
    ms = [dict(r["data"], _id=r["id"], _ts=r["ts"]) for r in db.matches(VAL, 60)]
    with db.connect() as con:
        con.execute("INSERT INTO improve_focus (game_id, habit, baseline, target, started, status, ended) "
                    "VALUES (?, 'first_death', 24.0, 18, ?, 'done', ?)", (VAL, now - 33 * 86400, now - 21 * 86400))
        for habit, (days, _, _) in FOCUS.items():
            started = now - days * 86400
            before = {h["id"]: h for h in improve.habit_table(VAL, [m for m in ms if m["start"] < started])}
            base = (before.get(habit) or {}).get("recent")
            target = improve.HABIT[habit]["target"] if base is None else round(max(improve.HABIT[habit]["target"], base * 0.75))
            con.execute("INSERT INTO improve_focus (game_id, habit, baseline, target, started, status) VALUES (?,?,?,?,?, 'active')",
                        (VAL, habit, base, target, started))
        reviewed = [m for m in ms if m["queue"] == "Competitive" and m.get("rounds")][:4]
        marks = iter([1, -1, 1])
        for m in reviewed:
            for r in m["rounds"]:
                if not r["death"]:
                    continue
                tags, verdict, fix = _review(r)
                fb = next(marks, None) if R.random() < 0.15 else None
                con.execute("INSERT INTO death_reviews (match_id, round_n, game_id, tags, verdict, fix, model, ts, feedback, video) "
                            "VALUES (?,?,?,?,?,?,?,?,?, NULL)", (m["_id"], r["n"], VAL, json.dumps(tags), verdict, fix,
                                                                 "claude-haiku-5-5", m["start"] + m["length_sec"] + 120, fb))


def _review(r):
    d, f = r["death"], r["death"]["facts"]
    area, by = d.get("area") or "site", d["by"]
    tags, lines = [], []
    if f.get("ally_m") and f["ally_m"] > 15 and f.get("allies_alive"):
        tags.append("isolated")
        lines.append((f"Took the fight at {area} {f['ally_m']} m from the nearest teammate, so nobody could trade.",
                      f"Play {area} with a teammate in trade range, or give it up."))
    if (f.get("facing") or 0) > 60:
        tags.append("caught")
        lines.append((f"Facing {f['facing']} degrees away when {by} shot from {f['killer_m']} m at {area}.",
                      f"Clear the angle {by} came from before turning to the next one."))
    if f.get("shot_2s") is False:
        tags.append("no_shot")
        lines.append((f"Died at {area} without firing; {by} had the first shot from {f['killer_m']} m.",
                      "Hold the likely angle with your crosshair ready instead of walking into it."))
    if (f.get("after_kill_s") or 99) <= 5:
        tags.append("repeek")
        lines.append((f"Re-peeked {f['after_kill_s']}s after your kill and {by} was ready for it at {area}.",
                      "After a kill, reposition or fall back before swinging the same angle."))
    if r["fd"]:
        tags.append("first_death")
        lines.append((f"First death of the round at {area}, so your team played the rest of it 4v5.",
                      "Let the entry or utility take the first contact here."))
    if f.get("allies_alive") is not None and f["allies_alive"] + 1 < f.get("enemies_alive", 0):
        tags.append("outnumbered")
    if f.get("util_before") == 0 and f.get("allies_alive"):
        tags.append("no_utility")
    if not r["traded"] and f.get("allies_alive") and "untraded" not in tags:
        tags.append("untraded")
    if not lines:
        tags = ["fair_fight"] + tags[:1]
        lines.append((f"Even duel with {by} at {f['killer_m']} m on {area}; nothing obvious went wrong.",
                      "Keep the crosshair at head height and take the same fight again."))
    return tags[:3], lines[0][0], lines[0][1]


# ---------------- coach history ----------------

# The coach runs on Claude (API key) or on GPT models with a ChatGPT plan, through prime-agent; each answer is labelled
# with the model that wrote it, as coach.py does.
CLAUDE = "claude-opus-5-5 via prime-agent"
GPT = "gpt-5.5 via prime-agent (ChatGPT)"

def _coach(val_matches, now):
    """A few earlier conversations, written for the demo from its own numbers, plus notes the coach saved. Returns
    what the VALORANT answer called the stronger side and the weakest map, for the tips next to it."""
    from .. import db
    from ..games.valorant import stats
    asked = now - 6 * 86400  # the VALORANT conversation only knows the matches before it
    comp = [m for m in val_matches if m["queue"] == "Competitive" and m["start"] < asked][::-1]
    recent = comp[:20]
    st = stats.round_stats(recent)
    wins = sum(1 for m in recent if m["won"])
    k, d = sum(m["kills"] for m in recent), sum(m["deaths"] for m in recent)
    maps = _maps(recent)
    worst = maps[0]
    # Its best map, but not the one the tips on the same page now call the weakest: a week on, that can have turned,
    # and side by side the two would read as a contradiction.
    weakest_now = _maps(_tips_window(val_matches))[0][0]
    best = next((t for t in reversed(maps) if t[0] != weakest_now and len(t[1]) > 1 and _rate(t) > 0.5), None)
    side = max(st["sides"], key=lambda s: st["sides"][s]["won"] / max(1, st["sides"][s]["rounds"]))
    fd_side = max(st["sides"], key=lambda s: st["sides"][s]["fd"])
    died = [r for m in recent for r in m["rounds"] if r["death"]]
    iso = sum(1 for r in died if (r["death"]["facts"].get("ally_m") or 0) > 15) / max(1, len(died))
    shots = [m["shots"] for m in recent if m.get("shots")]
    moving = sum(s["moving_first"] for s in shots) / max(1, sum(s["engagements"] for s in shots))
    areas = {}
    for m in recent:
        for r in m["rounds"] if m["map"] == worst[0] else ():
            if r["death"]:
                areas[r["death"]["area"]] = areas.get(r["death"]["area"], 0) + 1
    spots = sorted(areas, key=lambda a: -areas[a])[:2] or ["the same spots"]
    week = {}
    for m in val_matches:
        if asked - 7 * 86400 < m["start"] < asked:
            week[m["map"]] = week.get(m["map"], 0) + 1
    convos = [
        (VAL, 1, asked, CLAUDE, "Look at my recent performance. What am I doing well, what are my biggest weaknesses, "
         "and what 2-3 concrete things should I focus on next session?", f"""## Where you stand

Over your last {len(recent)} competitive matches you're {wins}W {len(recent) - wins}L with a **{k / max(1, d):.2f} K/D**. \
Your KAST is **{100 * st['kast']:.0f}%** and you take the first kill in {100 * st['fk']:.0f}% of rounds.

## What's going well

- **{side.title()} rounds**: {st['sides'][side]['won']} of {st['sides'][side]['rounds']} won, your stronger side.
{f"- **{best[0]}**: {_record(best)} games. Keep queuing it." if best else ""}

## What's costing you rounds

- **Dying alone.** {100 * iso:.0f}% of your deaths are more than 15 m from your nearest teammate, and only \
{100 * st['traded']:.0f}% of your deaths get traded.
- **First deaths** in {100 * st['fd']:.0f}% of rounds, more of them on {fd_side}.
- **Moving shots.** {100 * moving:.0f}% of the fights you finish start with a shot on the move.
- **{worst[0]}** is your weakest map: {_record(worst)}.

## For your next session

1. Before you take a fight, check that a teammate can swing right after you. If not, fall back.
2. Use your Owl Drone *before* the first contact, not after it.
3. Stop before the first shot: tap the opposite strafe key, then fire.

I'll keep an eye on the isolated-deaths number in your next matches."""),
        (VAL, 1, asked + 240, CLAUDE, "Which map should I practise first?", f"""**{worst[0]}.** It's where you lose most \
({_record(worst)}), so it's where practice pays off first.

- Learn two Recon Bolt lineups for each site, one for attack and one for retakes. Write them down as you go.
- On defense, play the site next to your team's sentinel rather than alone at the far angle.
- Watch one of your losses there round by round (open the match and click through the rounds). Your deaths there \
cluster at {' and '.join(spots)}.

Your matches this week: {', '.join(f'{mp} {n}' for mp, n in sorted(week.items(), key=lambda t: -t[1])) or 'none yet'}."""),
        (ER, 1, db.sessions(ER, limit=1)[0]["end_ts"] + 900, GPT, "Based on my progress, where am I in the story right now, and what "
         "can I do next? Cover the main "
         "path, worthwhile side content to do at this point, and anything missable soon.", """## Where you are

You've beaten **Rykard** and **Radahn**, and your notes say you've just reached the capital. Your achievements match \
that: everything up to Mt. Gelmir is done, and *Shardbearer Morgott* is the most common one you don't have yet (37.7% of \
players). I'm fairly confident you're at the start of Leyndell.

## The main path

- Work through Leyndell to the **Erdtree** at its centre. There's one big fight on the way in.
- Then the throne room, where the area's lord waits. Level 92 with a greatsword is comfortably on curve.

## Worth doing now

- **Caelid**: you skipped most of it. Its dungeons have the best talismans for a strength build.
- **Volcano Manor** questline: finish it now if you haven't, before things change in the capital.
- Upgrade one spirit ash all the way rather than several halfway: it's the cheapest boost for the fights ahead.

## Missable soon

- Some side quests in the capital can't be finished once the city changes later. Talk to everyone at the Roundtable \
Hold before you go further.

*Light spoilers: nothing beyond the next area is named.*"""),
        ("*", 1, now - 1 * 86400, CLAUDE, "Based on what I've been playing and what's in my library, what should I play next, and why?",
         """You've been splitting evenings between **VALORANT** and **ELDEN RING**, with **Hades II** and **Balatro** in \
between.

- **Finish ELDEN RING first.** You're close to the end of the main path and you're playing it steadily.
- **Then Hollow Knight.** You stopped about five months ago with 46 hours in. If you liked Elden Ring's bosses, the end \
of Hollow Knight is a good follow-up and doesn't take long.
- **Keep Balatro for short nights.** Your sessions there are about half an hour, which suits it.

You haven't touched **Valheim** in almost a year. It's best with friends, so I'd leave it until someone asks."""),
    ]
    convos += _league_convo(now) + _cs2_convo(now)
    with db.connect() as con:
        for gid, gen, ts, model, q, a in convos:
            con.execute("INSERT INTO coach (game_id, ts, model, spoiler, question, content, gen) VALUES (?,?,?,?,?,?,?)",
                        (gid, ts, model, "light", q, a, gen))
        for gid in sorted({c[0] for c in convos}):
            con.execute("INSERT INTO coach_threads (game_id, gen) VALUES (?, 1)", (gid,))
    notes = [
        ("Sova", "Owl Drone before first contact", ["Fly the drone into the space you're about to take, not after the fight starts.",
                                                    "Tag one enemy, then let your duelist swing on the tag."]),
        ("Sova", "Learn two Recon Bolt lineups per site", ["One for taking the site, one for the retake.",
                                                           "Bounce bolts off high walls so they're harder to shoot."]),
        ("Trading", "Stay in trade range", ["Take fights where a teammate can swing right after you: within 10-15 m.",
                                            "If nobody is close, fall back and wait for them."]),
        (worst[0], "Don't hold the far angle alone", ["Play close to site with your sentinel's utility.",
                                                      "Give up space early and retake with the team."]),
    ]
    for i, (topic, title, points) in enumerate(notes):
        db.kb_add_coach_note(VAL, topic, title, points)
    with db.connect() as con:
        con.execute("UPDATE kb_notes SET ts = ? - id * 3600 WHERE game_id = ?", (now - 6 * 86400, VAL))
    return {"stronger": side, "weakest": worst[0]}


def _league_convo(now):
    """A League conversation on a GPT model, from the demo's own League matches."""
    from .. import db
    ms = [r["data"] for r in db.matches(LOL, 80) if r["data"].get("map_id") == 11]
    ahri = [m for m in ms if m["champion"] == "Ahri" and m["start"] < now - 2 * 86400]
    if len(ahri) < 2:
        return []
    at = lambda m, k, f: ((m.get("at") or {}).get(k) or {}).get(f)
    n, wins = len(ahri), sum(1 for m in ahri if m["won"])
    csd = [x for x in (at(m, "10", "csd") for m in ahri) if x is not None]
    early = sum(1 for m in ahri for d in m.get("deaths_at") or [] if d["t"] < 600)
    cs_min = sum(m["cs_min"] for m in ahri) / n
    banked = [m["live"]["banked_sec"] for m in ahri if m.get("live")]
    opp = {}
    for m in ahri:
        if m.get("opponent"):
            opp.setdefault(m["opponent"]["champion"], []).append(m["won"])
    hard = min(opp.items(), key=lambda t: (sum(t[1]) / len(t[1]), -len(t[1])))[0] if opp else "assassins"
    ts = max(m["start"] + m["length_sec"] for m in ahri) + 1800
    return [(LOL, 1, ts, GPT, "How's my laning on Ahri, and what should I change first?", f"""## Your Ahri lane, {n} games

You've won **{wins} of {n}**, at **{cs_min:.1f} CS per minute**. At 10 minutes you're \
{'ahead of' if csd and sum(csd) / len(csd) >= 0 else 'behind'} your lane opponent by \
**{abs(sum(csd) / max(1, len(csd))):.1f} CS** on average, and you died **{early}** times before 10 minutes across those games.

## What to change first

1. **Charm, then commit.** Most of your early deaths come from walking up to trade with Charm still on cooldown. \
Trade only after Charm lands, and back off for the next eight seconds when it misses.
2. **Spend your gold.** {f"You held 1,500+ gold for about {round(sum(banked) / len(banked) / 60, 1)} minutes a game while alive. " if banked else ""}\
Back on a crashed wave as soon as you can finish a component.
3. **{hard} is your hardest matchup** here. Take Exhaust or Barrier into it, and give up the cannon wave before level 6.

OP.GG's Ahri build is on the champion page next to yours, if you want to compare item orders.""")]


def _cs2_convo(now):
    """A CS2 conversation on Claude, from the demo's own CS2 matches."""
    from .. import db
    ms = [r["data"] for r in db.matches(CS2, 40) if r["data"].get("rounds")]
    if len(ms) < 2:
        return []
    rounds = [r for m in ms for r in m["rounds"]]
    pistols = [r for r in rounds if r.get("buy") == "pistol"]
    after = [r for m in ms for a, r in zip(m["rounds"], m["rounds"][1:]) if a.get("buy") == "pistol" and not a["won"]]
    adr = sum(m["adr"] for m in ms) / len(ms)
    ts = max(m["start"] + m["length_sec"] for m in ms) + 2400
    return [(CS2, 1, ts, CLAUDE, "Why do I lose so many rounds right after the pistol round?", f"""Over your last {len(ms)} \
matches you won **{sum(r['won'] for r in pistols)} of {len(pistols)}** pistol rounds, and after a lost pistol round you \
won **{sum(r['won'] for r in after)} of {len(after)}** of the next ones.

- **Buy with your team.** After a lost pistol round your gear is often worth more than your teammates': that splits \
the economy for the next two rounds. Save fully and buy together in round 3 instead.
- **Play for picks on a save.** With a pistol against rifles, hold a close angle together and take one trade, then fall \
back.
- Your **{adr:.0f} ADR** is fine. The rounds go on the economy, not your aim.""")]


# ---------------- tips on game pages ----------------

def _tips(val_matches, now, said):
    """The tips section on each main game's page, as tips.py stores an update (stamped current, so nothing is
    rewritten: the demo has no API key anyway). On the VALORANT page they sit next to the coach's week-old answer
    (`said`), which covers other matches: a strength it would seem to contradict is left out."""
    from .. import db
    from ..games.league import opgg
    from ..games.valorant import stats
    comp = _tips_window(val_matches)
    died = [r for m in comp for r in m["rounds"] if r["death"]]
    iso = sum(1 for r in died if (r["death"]["facts"].get("ally_m") or 0) > 15) / max(1, len(died))
    shots = [m["shots"] for m in comp if m.get("shots")]
    moving = sum(s["moving_first"] for s in shots) / max(1, sum(s["engagements"] for s in shots))
    maps = _maps(comp)
    worst, good = maps[0], maps[-1]
    wins = sum(1 for m in comp if m["won"])
    st = stats.round_stats(comp)  # the strengths, from the same matches, when they hold
    side = max(st["sides"], key=lambda s: st["sides"][s]["won"] / max(1, st["sides"][s]["rounds"]))
    kd = sum(m["kills"] for m in comp) / max(1, sum(m["deaths"] for m in comp))
    strengths = [line for ok, line in (
        (st["fk"] > st["fd"], "You take the first kill in more rounds than you give up the first death."),
        (kd >= 1, f"You win more fights than you lose: a {kd:.2f} K/D over these matches."),
        (side == said["stronger"], f"Your {side} rounds are your stronger half: {st['sides'][side]['won']} of "
                                   f"{st['sides'][side]['rounds']} won."),
        (good[0] not in (worst[0], said["weakest"]) and len(good[1]) > 1 and _rate(good) > 0.5,
         f"{good[0]} is going well: {_record(good)}."),
    ) if ok]
    last = val_matches[-1]
    lol = (db.snapshots(LOL, "lol_rank", 1) or [{}])[0].get("data") or {}
    solo = next((q for q in lol.get("queues") or [] if q.get("queue") == "RANKED_SOLO_5x5"), {})
    dl = [r["data"] for r in db.matches(DL, 50)]
    dl_hero = max(sorted({m["hero"] for m in dl}), key=lambda h: sum(m["hero"] == h for m in dl)) if dl else "Seven"
    dl_lane = max(sorted({m["lane"] for m in dl if m["hero"] == dl_hero and m.get("lane")} or {"Blue"}),
                  key=lambda l: sum(m["hero"] == dl_hero and m["lane"] == l for m in dl))
    sets = {
        VAL: ("after your match on " + last["map"], {
            "headline": f"{last.get('rank') or 'Gold'} and steady: {wins} wins in your last {len(comp)} competitive "
                        f"matches, with most lost rounds starting from a death away from your team.",
            "tips": [
                {"title": "Take fights a teammate can trade", "area": "Trading",
                 "why": f"{100 * iso:.0f}% of your deaths in the last {len(comp)} matches came 15+ m from the nearest ally; "
                        "two weeks ago it was 43%.",
                 "how": "Before you peek, find a teammate on the minimap who can swing within two seconds. If none can, fall back.",
                 "status": "improving", "link": ""},
                {"title": "Stop before your first shot", "area": "Aim",
                 "why": f"{100 * moving:.0f}% of your fights open with a shot on the move, against a target of 15%.",
                 "how": "Tap the opposite strafe key, then fire. Practise it for five minutes in the Range before queuing.",
                 "status": "ongoing", "link": ""},
                {"title": "Drone the space before you take it", "area": "Utility",
                 "why": "You used Owl Drone after the first contact in most rounds you died with it unused.",
                 "how": "On attack, fly the drone into the site's first corner as your team moves in, and call the tag.",
                 "status": "new", "link": ""},
                *([{"title": f"Play {worst[0]} defense next to your sentinel", "area": "Maps",
                    "why": f"{worst[0]} is your weakest map lately: {_record(worst)}.",
                    "how": "Stand where your sentinel's utility covers you, and give up the far angle early.",
                    "status": "ongoing", "link": ""}] if _rate(worst) < 0.5 else []),
            ],
            "strengths": strengths,
            "cleared": [{"title": "Survive the first 20 seconds of a round", "why": "First deaths fell from 24% to 17% of rounds."}],
        }),
        ER: ("after your session", {
            "headline": "Level 92 with a strength build, just into the capital after Rykard and Radahn.",
            "tips": [
                {"title": "Finish Volcano Manor before Leyndell", "area": "Next up",
                 "why": "Its questline is the last thing left before the capital changes, and your achievements show Rykard done.",
                 "how": "Talk to the manor's host again and finish the last letter before you go further into the city.",
                 "status": "new", "link": ""},
                {"title": "Upgrade one spirit ash all the way", "area": "Build",
                 "why": "You've spread upgrades across several spirits; none is past +6.",
                 "how": "Pick one tanky spirit and put every Grave Glovewort into it before the next boss.",
                 "status": "ongoing", "link": ""},
                {"title": "Clear Caelid's dungeons for talismans", "area": "Exploration",
                 "why": "You skipped most of Caelid, and its dungeons hold the best talismans for a greatsword.",
                 "how": "Spend one session there between story steps; it's comfortably under your level now.",
                 "status": "new", "link": ""},
            ],
            "strengths": ["Steady progress: about two sessions a week, each moving the story on."],
            "cleared": [],
        }),
        LOL: ("after your match", {
            "headline": f"{(solo.get('tier') or 'GOLD').title()} in Solo/Duo on a mostly-Ahri pool, about even in lane at "
                        "10 minutes and losing it to early deaths.",
            "tips": [
                {"title": "Trade only after Charm lands", "area": "Laning",
                 "why": "Most of your deaths before 10 minutes come right after a missed Charm.",
                 "how": "Hold your trade until Charm hits; when it misses, step back until it's ready again.",
                 "status": "ongoing", "link": ""},
                {"title": "Back as soon as you can finish a component", "area": "Economy",
                 "why": "You sit on 1,500+ gold for minutes at a time while alive in most matches.",
                 "how": "Crash the wave, then recall when your gold covers Lost Chapter or Blasting Wand.",
                 "status": "new", "link": ""},
                {"title": "Try OP.GG's Ahri item order", "area": "Build",
                 "why": "Your most common first three items differ from OP.GG's pick for Ahri mid this patch.",
                 "how": "Open the champion page and compare its build table with yours; try its core for five games.",
                 "status": "new", "link": opgg.page("Ahri", "mid")},
            ],
            "strengths": ["Steady farm: around seven CS a minute in your mid games."],
            "cleared": [],
        }),
        CS2: ("after your match", {
            "headline": "Even on aim and damage; rounds slip away after lost pistol rounds and split buys.",
            "tips": [
                {"title": "Save with your team after a lost pistol", "area": "Economy",
                 "why": "After lost pistol rounds you often half-buy alone, and those rounds are mostly lost.",
                 "how": "Drop to a full save with your team in round 2 and buy together in round 3.",
                 "status": "new", "link": ""},
                {"title": "Hold close angles on a save", "area": "Positioning",
                 "why": "On eco rounds you die at long range to rifles more than anywhere else.",
                 "how": "Play close corners with a teammate and take one trade, then fall back.",
                 "status": "new", "link": ""},
            ],
            "strengths": ["Damage per round is steady from match to match."],
            "cleared": [],
        }),
        DL: ("after your match", {
            "headline": f"Mostly {dl_hero} in the {dl_lane} lane, with souls falling behind after 20 minutes.",
            "tips": [
                {"title": "Last-hit every orb in lane", "area": "Laning",
                 "why": "Your souls per minute fall behind your lane opponent's in most matches by the 10-minute mark.",
                 "how": "Shoot the soul orbs before your opponent can deny them, and stay in the lane until Guardians fall.",
                 "status": "new", "link": ""},
                {"title": "Buy a defensive item before 20 minutes", "area": "Build",
                 "why": "Most of your deaths after 15 minutes come in fights where you had no vitality item.",
                 "how": "Pick up Extra Health or Bullet Resilience before your second big spirit item.",
                 "status": "new", "link": ""},
            ],
            "strengths": ["You're there for most of your team's big fights."],
            "cleared": [],
        }),
    }
    store_tips(sets, now, R)


def store_tips(sets, now, rand):
    """Store {game id: (why, tips data)} the way tips.py stores an update, stamped with the game's data as it is now
    (so call it once a game's data is all written). `rand` is the caller's random source."""
    from .. import db, tips
    rows = []
    for gid, (why, data) in sets.items():
        game = db.get_game(gid)
        ms = db.matches(gid, 1)
        data = dict(data, last_match_ts=ms[0]["ts"] if ms else None, notes_hash=tips._notes_hash(game))
        rows.append((gid, now - rand.uniform(1200, 7200), tips._stamp(game), why, json.dumps(data), "claude-opus-5-5"))
    with db.connect() as con:
        con.executemany("INSERT INTO tips (game_id, ts, stamp, why, data, model) VALUES (?,?,?,?,?,?)", rows)


def _tips_window(val_matches):
    """The matches the VALORANT tips are written from: the last 10 competitive ones."""
    return [m for m in val_matches if m["queue"] == "Competitive"][-10:]


def _maps(ms):
    """[(map, [won, ...])], weakest record first (more games first among equal records). A draw isn't a win."""
    by_map = {}
    for m in ms:
        by_map.setdefault(m["map"], []).append(bool(m["won"]))
    return sorted(by_map.items(), key=lambda t: (_rate(t), -len(t[1])))


def _rate(t):
    return sum(t[1]) / len(t[1])


def _record(t):
    """'2 wins from 3' for a (map, [won, ...]) from _maps."""
    won = sum(t[1])
    return f"{won} win{'' if won == 1 else 's'} from {len(t[1])}"
