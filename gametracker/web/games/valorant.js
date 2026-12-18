"use strict";
// VALORANT's match page (match_view "valorant"). A match still in Riot's recent history has a top-down replay of
// every round: Riot records where every living player stood (and faced) at each kill, the plant and the defuse, and
// between those moments the page routes each player along the map's corridors. When the match's replay file was
// saved, everyone's utility, ultimates and ult orbs are drawn too, and each ability someone threw is one more place
// they are known to have stood. On game patches whose replay scramble is known, the tracker also reads everyone's
// movement out of the replay (extra.paths): those rounds are drawn from exact positions eight times a second instead.

const VAL_SPEEDS = [0.5, 1, 2, 4];
const VAL_RUN = 6.75;  // metres a second, running with a knife out
const VAL_GRID = 200;  // routing grid: cells per side of the minimap
const VAL_NOT_AT_THROWER = /Secondary|Spawner|Dart|ForObservers/;  // projectiles that don't start in the thrower's hand
let vr = null;         // the round replay's state while a VALORANT match is open

// ---------------- routing between known positions ----------------

// The minimap's opaque pixels are the floor. Read once per map (served by the tracker, so its pixels can be read).
// In the demo /valmap/ redirects to valorant-api.com, which sends its CORS header only to requests that ask (and
// doesn't say Vary: Origin): the copy an ordinary <image> of the same minimap left in the browser's cache has none,
// and reading the pixels through it would fail. So this read goes past the cache, as a CORS request of its own.
const valGrids = {};
function valGrid(uuid) {
  if (!/^[0-9a-f-]{36}$/.test(uuid || "")) return Promise.resolve(null);
  if (!valGrids[uuid]) {
    valGrids[uuid] = fetch(`/valmap/${uuid}.png`, { cache: "no-store" })
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => (b ? createImageBitmap(b) : null))
      .then((img) => {
        if (!img) return null;
        const c = document.createElement("canvas");
        c.width = c.height = VAL_GRID;
        const g = c.getContext("2d", { willReadFrequently: true });
        g.drawImage(img, 0, 0, VAL_GRID, VAL_GRID);
        const px = g.getImageData(0, 0, VAL_GRID, VAL_GRID).data, walk = new Uint8Array(VAL_GRID * VAL_GRID);
        let n = 0;
        for (let i = 0; i < walk.length; i++) n += (walk[i] = px[i * 4 + 3] > 90 ? 1 : 0);
        return n > walk.length * 0.05 ? walk : null;  // a minimap without transparency: no routing
      })
      .catch(() => null);
  }
  return valGrids[uuid];
}

const VAL_CELL = 1000 / VAL_GRID;
const valCx = (c) => (c % VAL_GRID + 0.5) * VAL_CELL, valCy = (c) => (Math.floor(c / VAL_GRID) + 0.5) * VAL_CELL;

// The walkable cell nearest a point (positions on ledges and stairs can fall just off the floor), or -1.
function valSnap(walk, x, y) {
  const N = VAL_GRID, cx = Math.min(N - 1, Math.max(0, Math.floor(x / VAL_CELL))), cy = Math.min(N - 1, Math.max(0, Math.floor(y / VAL_CELL)));
  for (let r = 0; r <= 8; r++) {
    let best = -1, bd = Infinity;
    for (let dy = -r; dy <= r; dy++) {
      for (let dx = -r; dx <= r; dx++) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
        const nx = cx + dx, ny = cy + dy;
        if (nx < 0 || ny < 0 || nx >= N || ny >= N || !walk[ny * N + nx]) continue;
        const d = dx * dx + dy * dy;
        if (d < bd) { bd = d; best = ny * N + nx; }
      }
    }
    if (best >= 0) return best;
  }
  return -1;
}

function valLos(walk, x0, y0, x1, y1) {
  const N = VAL_GRID, n = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / VAL_CELL * 2));
  for (let i = 0; i <= n; i++) {
    const x = Math.floor((x0 + (x1 - x0) * i / n) / VAL_CELL), y = Math.floor((y0 + (y1 - y0) * i / n) / VAL_CELL);
    if (x < 0 || y < 0 || x >= N || y >= N || !walk[y * N + x]) return false;
  }
  return true;
}

const VAL_NB = [[1, 0, 1], [-1, 0, 1], [0, 1, 1], [0, -1, 1], [1, 1, Math.SQRT2], [1, -1, Math.SQRT2], [-1, 1, Math.SQRT2], [-1, -1, Math.SQRT2]];
let valBuf = null;

// A* over the grid: the cells from a to b, or null.
function valAstar(walk, a, b) {
  const N = VAL_GRID;
  if (!valBuf) valBuf = { g: new Float32Array(N * N), from: new Int32Array(N * N), seen: new Uint32Array(N * N), stamp: 0 };
  const B = valBuf, st = ++B.stamp, bx = b % N, by = Math.floor(b / N);
  const h = (c) => { const dx = Math.abs(c % N - bx), dy = Math.abs(Math.floor(c / N) - by); return Math.max(dx, dy) + 0.4142 * Math.min(dx, dy); };
  const heap = [], fs = [];
  const push = (c, f) => {
    let i = heap.length;
    heap.push(c); fs.push(f);
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (fs[p] <= f) break;
      heap[i] = heap[p]; fs[i] = fs[p]; i = p;
    }
    heap[i] = c; fs[i] = f;
  };
  const pop = () => {
    const c = heap[0], f = fs[0], lc = heap.pop(), lf = fs.pop();
    if (heap.length) {
      let i = 0;
      for (;;) {
        const l = 2 * i + 1, r = l + 1;
        let m = i, mf = lf;
        if (l < heap.length && fs[l] < mf) { m = l; mf = fs[l]; }
        if (r < heap.length && fs[r] < mf) { m = r; mf = fs[r]; }
        if (m === i) break;
        heap[i] = heap[m]; fs[i] = fs[m]; i = m;
      }
      heap[i] = lc; fs[i] = lf;
    }
    return [c, f];
  };
  B.seen[a] = st; B.g[a] = 0; B.from[a] = -1;
  push(a, h(a));
  let expanded = 0;
  while (heap.length) {
    const [c, f] = pop();
    if (c === b) break;
    if (f > B.g[c] + h(c) + 1e-3) continue;  // a stale entry
    if (++expanded > 40000) return null;
    const cx = c % N, cy = Math.floor(c / N);
    for (const [dx, dy, w] of VAL_NB) {
      const nx = cx + dx, ny = cy + dy;
      if (nx < 0 || ny < 0 || nx >= N || ny >= N) continue;
      const nc = ny * N + nx;
      if (!walk[nc] || (dx && dy && (!walk[cy * N + nx] || !walk[ny * N + cx]))) continue;  // no cutting corners
      const ng = B.g[c] + w;
      if (B.seen[nc] === st && ng >= B.g[nc]) continue;
      B.seen[nc] = st; B.g[nc] = ng; B.from[nc] = c;
      push(nc, ng + h(nc));
    }
  }
  if (B.seen[b] !== st) return null;
  const cells = [];
  for (let c = b; c !== -1; c = B.from[c]) cells.push(c);
  return cells.reverse();
}

// The shortest way along the floor from one point to another, as [x0, y0, x1, y1, ...]. A straight line when the
// map can't be read or there is no way round (a teleporter, a drop the minimap draws as a wall).
function valRoute(walk, ax, ay, bx, by) {
  const straight = [ax, ay, bx, by];
  if (!walk) return straight;
  const a = valSnap(walk, ax, ay), b = valSnap(walk, bx, by);
  if (a < 0 || b < 0 || a === b || valLos(walk, valCx(a), valCy(a), valCx(b), valCy(b))) return straight;
  const cells = valAstar(walk, a, b);
  if (!cells) return straight;
  const out = [ax, ay];
  let i = 0;
  while (i < cells.length - 1) {  // pull the grid path tight: corners only
    let j = i + 1;
    while (j + 1 < cells.length && valLos(walk, valCx(cells[i]), valCy(cells[i]), valCx(cells[j + 1]), valCy(cells[j + 1]))) j++;
    if (j < cells.length - 1) out.push(valCx(cells[j]), valCy(cells[j]));
    i = j;
  }
  out.push(bx, by);
  return out;
}

// ---------------- one round's movement ----------------

// Each player's known positions this round, the stretches they're dead, and the routes between positions.
function valBuildRound(st, R, rep) {
  const tr = st.tr, m = tr.m || 8, walk = st.walk;
  const fixes = tr.players.map(() => []);
  for (const [t, p, x, y, v] of R.pos) fixes[p].push({ t, x, y, v, src: "riot" });
  const deaths = tr.players.map(() => []);
  for (const k of R.kills) if (k[2] != null && k[2] >= 0) deaths[k[2]].push(k[0]);
  const deadAt = (p, t) => deaths[p].some((d) => t > d && !fixes[p].some((f) => f.src === "riot" && f.t > d && f.t <= t));
  const sides = { ally: R.side, enemy: R.side === "attack" ? "defense" : R.side === "defense" ? "attack" : null };
  const spawnOf = (p) => (tr.spawn || {})[sides[tr.players[p].team]];
  for (const u of (rep && rep.utility) || []) {  // where someone threw something from is where they stood
    if (u.kind !== "thrown" || !u.who || u.x == null || u.t < 0 || VAL_NOT_AT_THROWER.test(u.what || "")) continue;
    const p = st.byWho[`${u.who}|${u.agent}`];
    if (p == null || deadAt(p, u.t)) continue;
    const x = u.x * 1000, y = u.y * 1000, sp = spawnOf(p);
    // keep it only if a runner could get there from their spawn and every position Riot recorded (a rocket can
    // start metres away; with both teams on one agent, a cast can be credited to the wrong one)
    if (fixes[p].every((f) => f.src !== "riot" || Math.hypot(f.x - x, f.y - y) <= m * (3 + 9 * Math.abs(f.t - u.t)))
        && (!sp || Math.hypot(sp[0] - x, sp[1] - y) <= m * (15 + 9 * u.t))) {
      fixes[p].push({ t: u.t, x, y, v: null, src: "cast", what: u.what });
    }
  }
  const slot = { ally: 0, enemy: 0 };
  return tr.players.map((pl, p) => {
    const F = fixes[p].sort((a, b) => a.t - b.t);
    const sp = spawnOf(p), k = slot[pl.team]++;
    if (sp && !(F.length && F[0].t <= 0.5)) {  // the barriers just dropped: everyone is at their spawn
      const ang = k * 2 * Math.PI / 5;
      F.unshift({ t: 0, x: sp[0] + Math.cos(ang) * 2.5 * m, y: sp[1] + Math.sin(ang) * 2.5 * m, v: null, src: "spawn" });
    }
    const dead = deaths[p].map((d) => { const back = F.find((f) => f.t > d + 0.01); return [d, back ? back.t : Infinity]; });
    const segs = [];
    for (let i = 0; i + 1 < F.length; i++) {
      const a = F[i], b = F[i + 1];
      if (dead.some(([d0, d1]) => d0 < b.t && d1 > a.t)) continue;  // dead in between: nothing to draw
      const pts = valRoute(walk, a.x, a.y, b.x, b.y), cum = [0];
      for (let j = 2; j < pts.length; j += 2) cum.push(cum[cum.length - 1] + Math.hypot(pts[j] - pts[j - 2], pts[j + 1] - pts[j - 1]));
      const len = cum[cum.length - 1];
      // out of spawn, players run to their spot and wait there; otherwise they move at a steady pace
      const arrive = a.src === "spawn" ? Math.min(b.t, a.t + len / (VAL_RUN * m)) : b.t;
      segs.push({ t0: a.t, t1: b.t, arrive, pts, cum, len });
    }
    return { fixes: F, dead, segs, known: F.filter((f) => f.src !== "spawn") };
  });
}

// One player at second t: {x, y, sure: seconds to the nearest known position, view, viewAge} or null while dead.
const VAL_ABSENT = { absent: true, known: [], fixes: [], dead: [], segs: [] };  // matched, but not in this round

function valAt(P, t) {
  if (P.absent) return null;
  if (P.exact) return valAtExact(P, t);
  if (P.dead.some(([d0, d1]) => t > d0 && t < d1)) return null;
  const F = P.fixes;
  if (!F.length) return null;
  let x, y;
  const seg = P.segs.find((s) => t >= s.t0 && t < s.t1);
  if (seg) {
    const f = seg.arrive > seg.t0 ? Math.min(1, (t - seg.t0) / (seg.arrive - seg.t0)) : 1, want = f * seg.len;
    let j = 1;
    while (j < seg.cum.length - 1 && seg.cum[j] < want) j++;
    const span = seg.cum[j] - seg.cum[j - 1], w = span > 0 ? (want - seg.cum[j - 1]) / span : 1;
    x = seg.pts[2 * j - 2] + (seg.pts[2 * j] - seg.pts[2 * j - 2]) * w;
    y = seg.pts[2 * j - 1] + (seg.pts[2 * j + 1] - seg.pts[2 * j - 1]) * w;
  } else {  // before the first position, after the last, or across a death and revive: where they last were
    const f = F.filter((q) => q.t <= t).pop() || F[0];
    x = f.x; y = f.y;
  }
  let sure = Infinity, view = null, viewAge = Infinity;
  for (const f of P.known) {
    const d = Math.abs(f.t - t);
    if (d < sure) sure = d;
    if (f.v != null && d < viewAge) { viewAge = d; view = f.v; }
  }
  return { x, y, sure, view, viewAge };
}

// ---------------- exact movement from a saved replay ----------------

async function valInflate(b64) {
  const bin = atob(b64), buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream("deflate"))).arrayBuffer());
}

// One round of extra.paths unpacked (see paths.py _encode): per player its x, y in minimap units (-1 while dead or
// not in the replay, -2 while alive but off the map) and facing in degrees, `s` samples `hz` a second from `t0`
// seconds after the barriers dropped. A player the replay has nothing on this round is null: the caller routes them.
async function valExactRound(st, R, pr) {
  const n = st.tr.players.length, s = pr.s, bytes = await valInflate(pr.d), half = n * 2 * s, scale = 1000 / 65534;
  if (!s || bytes.length !== n * 5 * s) throw new Error("unexpected size");
  const { hz, t0 } = st.paths, jump = 5 * (st.tr.m || 8);  // 5 m in 1/8 s is a teleport (Waylay dashes 3.4 m)
  return st.tr.players.map((pl, p) => {
    const xs = new Float32Array(s), ys = new Float32Array(s), fs = new Float32Array(s);
    [xs, ys].forEach((out, c) => {
      const k0 = (p * 2 + c) * s;
      let acc = 0;
      for (let i = 0; i < s; i++) {
        acc = (acc + ((bytes[k0 + i] << 8) | bytes[half + k0 + i])) & 0xffff;
        out[i] = acc === 0xffff ? -1 : acc === 0xfffe ? -2 : acc * scale;
      }
    });
    let acc = 0, onMap = false, last = -1;
    for (let i = 0, k0 = 2 * half + p * s; i < s; i++) {
      acc = (acc + bytes[k0 + i]) & 0xff;
      fs[i] = acc * 360 / 256;
      if (xs[i] >= 0) onMap = true;
      if (xs[i] !== -1) last = i;
    }
    if (!onMap) return null;
    // The replay can stop before playback does (the last round), or the next round's reset can come first: someone
    // still alive at the end stays where they were.
    const lastT = t0 + last / hz;
    const hold = lastT >= R.end - 0.25 && !R.kills.some((k) => k[2] === p && k[0] >= lastT - 0.5) ? last : -1;
    const known = R.pos.filter((q) => q[1] === p).map(([t, , x, y, v]) => ({ t, x, y, v, src: "riot" }));
    return { exact: true, xs, ys, fs, s, hz, t0, hold, jump, known, fixes: known, dead: [], segs: [] };
  });
}

// A player at second t from exact samples (eased between neighbours), or null while dead or not in the replay.
// Off the map (Iso's duel, a fall) they are shown faded where they left it.
function valAtExact(P, t) {
  const f = (t - P.t0) * P.hz, held = P.hold >= 0 && Math.floor(f) > P.hold, i = held ? P.hold : Math.floor(f);
  if (i < 0 || i >= P.s || P.xs[i] === -1) return null;
  if (P.xs[i] === -2) {
    let k = i;
    while (k >= 0 && P.xs[k] === -2) k--;
    return k >= 0 && P.xs[k] >= 0 ? { x: P.xs[k], y: P.ys[k], sure: Infinity, view: null, viewAge: Infinity, off: true } : null;
  }
  let x = P.xs[i], y = P.ys[i], view = P.fs[i];
  if (!held && i + 1 < P.s && P.xs[i + 1] >= 0 && Math.hypot(P.xs[i + 1] - x, P.ys[i + 1] - y) <= P.jump) {
    const w = f - i, turn = ((P.fs[i + 1] - view + 540) % 360) - 180;
    x += (P.xs[i + 1] - x) * w;
    y += (P.ys[i + 1] - y) * w;
    view = (view + turn * w + 360) % 360;
  }
  return { x, y, sure: 0, view, viewAge: 0 };
}

// The last two seconds of a player's exact path, ending where they are now, as SVG points. It starts afresh after
// a gap (died and came back) or a teleport.
function valTrail(P, t, now) {
  const cur = Math.floor((t - P.t0) * P.hz), i1 = Math.min(P.s - 1, P.hold >= 0 ? P.hold : Infinity, cur), pts = [];
  let px = 0, py = 0;
  for (let i = Math.max(0, cur - 2 * P.hz); i <= i1; i++) {  // held at the end: the trail runs out as for anyone still
    if (P.xs[i] < 0) { pts.length = 0; continue; }
    if (pts.length && Math.hypot(P.xs[i] - px, P.ys[i] - py) > P.jump) pts.length = 0;
    px = P.xs[i];
    py = P.ys[i];
    pts.push(`${px.toFixed(1)},${py.toFixed(1)}`);
  }
  if (pts.length && Math.hypot(now.x - px, now.y - py) <= P.jump) pts.push(`${now.x.toFixed(1)},${now.y.toFixed(1)}`);
  return pts.length > 1 ? pts.join(" ") : "";
}

// ---------------- utility from a saved replay ----------------

// Riot's object names, sorted into what they look like on the map. Order matters: a "FlameWall" is fire, a
// "WallTrap" a trap, a "Teleporter Tether" a device.
const VAL_UTIL_KINDS = [
  [/Flame|Molotov|Fire|Incendiar|Snake|Acid|Mosh|Nanoswarm|Hot/i, "fire"],
  [/Smoke|Cloud|Cove|Nebula|Dome|Shroud/i, "smoke"],
  [/Heal|ResTarget|Revive/i, "heal"],
  [/Trap|Wire|Alarm|Turret|Camera|Teleporter|Mine|Barb|Bot\b|Totem/i, "trap"],
  [/Slow|Tether|Decay|Net\b|NetToss|RemovableNet|Fissure|Quake|Shockwave|Seize/i, "slow"],
  [/Flash|Flare|Blind|Curve|Nearsight/i, "flash"],
  [/Ping|Reveal|Sonar|WaveForm|LoS|Haunt|Recon|Prowl|Pulse/i, "reveal"],
  [/Wall|Barrier|Segment/i, "wall"],
];
function valUtilKind(u) {
  if (u.kind === "unit") return "unit";
  const hit = VAL_UTIL_KINDS.find(([re]) => re.test(u.what || ""));
  return hit ? hit[1] : "other";
}
// Riot's internal names, tidied: "FlameWallManager Production" -> "Flame Wall".
function valUtilName(what) {
  const noise = /^(Production|Synced|Right|Left|Fortifying|Manager|Source|Arming|Reactivate|ForObservers|Projectile|Primary|Production|New|PDS|GameObject|\d+)$/i;
  const words = String(what || "").replace(/([a-z])([A-Z][a-z])/g, "$1 $2").replace(/([A-Z])([A-Z][a-z])/g, "$1 $2").replace(/([a-z])([A-Z]{2,})(?![a-z])/g, "$1 $2")
    .split(/[\s_]+/).filter((w) => w && !noise.test(w));
  return words.filter((w, i) => words.indexOf(w) === i).join(" ") || String(what || "?");
}

// ---------------- drawing ----------------

function valDraw() {
  const st = vr;
  if (!st || !st.P) return;
  const R = st.R, t = st.t, tr = st.tr, m = tr.m || 8, fast = Math.max(1, st.speed), f1 = (v) => v.toFixed(1), rep = st.rep;
  const pos = st.pos = st.P.map((P) => valAt(P, t));
  st.nodes.forEach((nd, p) => {
    const a = pos[p];
    const cls = !a ? "val-p gone" : `val-p ${tr.players[p].team}${tr.players[p].me ? " me" : ""}${a.sure > 0.35 ? " guess" : ""}`;
    if (cls !== nd.cls) { nd.el.setAttribute("class", cls); nd.cls = cls; }
    if (!a) return;
    nd.el.setAttribute("transform", `translate(${f1(a.x)} ${f1(a.y)})`);
    nd.el.style.opacity = a.sure <= 0.35 ? "1" : Math.max(0.42, 1 - (a.sure - 0.35) * 0.14).toFixed(2);
    const showView = a.view != null && a.viewAge < 1.5 * fast;
    nd.cone.style.display = showView ? "" : "none";
    if (showView) {
      nd.cone.setAttribute("transform", `rotate(${a.view})`);
      nd.cone.style.opacity = (0.75 * (1 - a.viewAge / (1.5 * fast))).toFixed(2);
    }
  });

  let under = "", marks = "", over = "";
  const end = R.end + 3, events = [];
  st.P.forEach((P, p) => {
    const pts = P.exact && pos[p] ? valTrail(P, t, pos[p]) : "";
    if (pts) under += `<polyline class="val-trail ${tr.players[p].team}${tr.players[p].me ? " me" : ""}" points="${pts}"/>`;
  });
  for (const [i, u] of ((rep && rep.utility) || []).entries()) {
    if (u.x == null || t < u.t) continue;
    const x = u.x * 1000, y = u.y * 1000, side = u.who === "enemy" ? "enemy" : u.who ? "ally" : "either", k = valUtilKind(u);
    if (u.kind === "thrown") {  // a cast: a ring round the thrower for a moment
      const age = t - u.t;
      if (age < 0.8 * fast) over += `<circle class="val-cast ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(14 + age / (0.8 * fast) * 22)}" opacity="${(1 - age / (0.8 * fast)).toFixed(2)}"/>`;
      continue;
    }
    const until = u.dur != null ? u.t + Math.max(u.dur, 0.7 * fast) : end;
    if (t > until) continue;
    const fade = Math.min(1, (until - t) / 0.8).toFixed(2), d = `data-u="${i}"`;
    if (k === "smoke") under += `<circle ${d} class="val-u smoke ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(4.3 * m)}" opacity="${fade}"/>`;
    else if (k === "fire") under += `<circle ${d} class="val-u fire ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(3.5 * m)}" opacity="${fade}"/>`;
    else if (k === "slow") under += `<circle ${d} class="val-u slow ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(3.5 * m)}" opacity="${fade}"/>`;
    else if (k === "heal") under += `<circle ${d} class="val-u heal ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(1.6 * m)}" opacity="${fade}"/>`;
    else if (k === "flash" || (u.dur != null && u.dur < 1)) {
      const a = Math.min(1, (t - u.t) / (0.7 * fast));
      over += `<circle ${d} class="val-u pop ${k} ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(8 + a * 3 * m)}" opacity="${(1 - a).toFixed(2)}"/>`;
    } else if (k === "reveal") {
      const a = ((t - u.t) % 1.2) / 1.2;
      marks += `<circle ${d} class="val-u reveal ${side}" cx="${f1(x)}" cy="${f1(y)}" r="${f1(6 + a * 3 * m)}" opacity="${(Math.min(1, +fade) * (1 - a)).toFixed(2)}"/>`;
    } else if (k === "wall") marks += `<rect ${d} class="val-u wall ${side}" x="${f1(x - 7)}" y="${f1(y - 7)}" width="14" height="14" opacity="${fade}"/>`;
    else if (k === "unit") marks += `<path ${d} class="val-u unit ${side}" d="M${f1(x)},${f1(y - 11)} l11,11 l-11,11 l-11,-11 z" opacity="${fade}"/>`;
    else marks += `<rect ${d} class="val-u ${k} ${side}" x="${f1(x - 6)}" y="${f1(y - 6)}" width="12" height="12" opacity="${fade}"/>`;
  }
  for (const o of (rep && rep.orbs) || []) {
    if (o.x == null || t > (o.taken != null ? o.taken : end)) continue;
    marks += `<path class="val-orb" d="M${f1(o.x * 1000)},${f1(o.y * 1000 - 9)} l9,9 l-9,9 l-9,-9 z"/>`;
  }
  for (const u of (rep && rep.ults) || []) if (u.t <= t) events.push([u.t, `<span class="${u.who === "enemy" ? "enemy" : "ally"}">${esc(u.who === "me" ? "You" : u.agent || "?")}</span> <span class="muted">ultimate</span>`]);

  const plant = R.plant, defuse = R.defuse;
  if (plant && plant.at && t >= plant.t) {
    const [x, y] = plant.at, boom = plant.t + 45, blown = /detonated/i.test(R.result || "");
    const done = defuse && t >= defuse.t ? "defused" : blown && t >= boom ? "exploded" : "";
    under += `<rect class="cs-c4 planted ${done}" x="${f1(x - 11)}" y="${f1(y - 8)}" width="22" height="16"/>`;
    over += `<text class="cs-c4-text ${done}" x="${f1(x)}" y="${f1(y + 40)}" text-anchor="middle">${done === "defused" ? "Defused" : done ? "Detonated" : `${Math.ceil(Math.max(0, boom - t))} s`}</text>`;
    if (done === "exploded" && t - boom < 1.2 * fast) {
      const a = (t - boom) / (1.2 * fast);
      over += `<circle class="cs-pop he" cx="${f1(x)}" cy="${f1(y)}" r="${f1(20 + a * 30 * m)}" opacity="${(1 - a).toFixed(2)}"/>`;
    }
    events.push([plant.t, `<span class="${plant.p != null ? tr.players[plant.p].team : ""}">${esc(plant.p != null ? valWho(tr, plant.p) : "?")}</span> <span class="muted">planted ${esc(plant.site)}</span>`]);
    if (defuse && t >= defuse.t) events.push([defuse.t, `<span class="${defuse.p != null ? tr.players[defuse.p].team : ""}">${esc(defuse.p != null ? valWho(tr, defuse.p) : "?")}</span> <span class="muted">defused</span>`]);
  }
  for (const k of R.kills) {
    if (k[0] > t) break;
    const age = t - k[0], killer = k[1] >= 0 ? tr.players[k[1]] : null, victim = tr.players[k[2]];
    if (k[4] != null && victim) {
      const vx = k[4], vy = k[5];
      marks += `<path class="cs-x ${victim.team}${victim.me ? " me" : ""}" d="M${f1(vx - 9)},${f1(vy - 9)} l18,18 m0,-18 l-18,18"/>`;
      const KP = killer && age < 1.4 * fast && k[1] !== k[2] ? st.P[k[1]] : null;
      const from = !KP ? null : KP.exact ? valAt(KP, k[0]) : KP.known.find((f) => f.src === "riot" && Math.abs(f.t - k[0]) < 0.01);
      if (from) marks += `<line class="cs-kill ${killer.team}" x1="${f1(from.x)}" y1="${f1(from.y)}" x2="${f1(vx)}" y2="${f1(vy)}" opacity="${(1 - age / (1.4 * fast)).toFixed(2)}"/>`;
    }
    events.push([k[0], `<span class="${killer ? killer.team : "muted"}">${esc(killer ? valWho(tr, k[1]) : "World")}</span> <span class="muted">${esc(k[3])}</span> <span class="${victim ? victim.team : ""}">${esc(victim ? valWho(tr, k[2]) : "?")}</span>`]);
  }
  st.els.under.innerHTML = under;
  st.els.marks.innerHTML = marks;
  st.els.over.innerHTML = over;

  const feedHtml = events.filter(([et]) => t - et < 6 * fast).sort((a, b) => a[0] - b[0]).slice(-5).map(([, h]) => `<li>${h}</li>`).join("");
  if (feedHtml !== st.feedHtml) st.els.feed.innerHTML = st.feedHtml = feedHtml;
  for (const side of ["ally", "enemy"]) {
    const rows = st.order[side].map((p) => {
      const pl = tr.players[p], a = pos[p], e = R.eco[p] || [], kills = R.kills.filter((k) => k[1] === p && k[2] !== p && k[0] <= t).length;
      return `<li class="${pl.me ? "me" : ""}${a ? "" : " dead"}">${safeUrl(pl.icon) ? `<img src="${esc(pl.icon)}" alt="">` : "<span></span>"}<span class="nm">${esc(pl.name)}</span>
        <span class="wp" title="${esc(e[1] ? `${e[1]} shields` : "No shields")}">${esc(e[0] || "")}</span><b>${kills ? `${kills}K` : ""}</b><b>${R.dmg[p] || 0}</b></li>`;
    }).join("");
    const html = `<h3>${st.heads[side]} <span>${st.order[side].filter((p) => pos[p]).length} alive</span></h3><ol>${rows}</ol>`;
    if (html !== st.rosterHtml[side]) st.els[side].innerHTML = st.rosterHtml[side] = html;
  }
  st.els.clock.textContent = mmss(t);
  if (document.activeElement !== st.els.seek || st.playing) st.els.seek.value = String(t);
}

const valWho = (tr, p) => (tr.players[p].me ? "You" : tr.players[p].agent);

function valPlay(on) {
  vr.playing = Boolean(on) && Boolean(vr.P) && vr.t < vr.len;
  vr.last = performance.now();
  vr.els.play.textContent = vr.playing ? "Pause" : "Play";
}

function valSeek(t, play) {
  vr.t = Math.min(vr.len, Math.max(0, t));
  if (play != null) valPlay(play);
  valDraw();
}

function valFrame(st, now) {
  if (vr !== st || st.nav !== state.nav || !document.getElementById("val-stage")) return;  // left the page
  if (st.playing) {
    st.t = Math.min(st.len, st.t + (Math.min(250, now - st.last) / 1000) * st.speed);
    if (st.t >= st.len) valPlay(false);
    valDraw();
  }
  st.last = now;
  requestAnimationFrame((t) => valFrame(st, t));
}

function valCaption() {
  const st = vr, R = st.R;
  document.getElementById("mm-caption").textContent = `Round ${R.n + 1} of ${st.tr.rounds.length}${R.side ? `, ${R.side}` : ""}, ${R.won ? "won" : "lost"}${R.result ? ` (${R.result.toLowerCase()})` : ""}`;
}

// Show round n at second t of it, playing or paused. A round's routes are worked out the first time it is opened.
async function valLoad(n, t = 0, play = false) {
  const st = vr, R = st && st.tr.rounds.find((r) => r.n === n);
  if (!R) return;
  const mine = R.side, other = mine === "attack" ? "defense" : mine === "defense" ? "attack" : null, cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
  Object.assign(st, { R, round: n, P: null, t: 0, playing: false, len: R.end + 3, feedHtml: null, rosterHtml: {} });
  st.rep = st.reps[n] || null;
  st.heads = { ally: `Your team${mine ? `, ${cap(mine)}` : ""}`, enemy: `Enemy team${other ? `, ${cap(other)}` : ""}` };
  const x = (s) => (1000 * s / st.len).toFixed(1);
  st.els.strip.innerHTML = R.kills.map((k) => (st.tr.players[k[2]] && st.tr.players[k[2]].me ? `<rect x="${x(k[0])}" y="0" width="4" height="24" class="you"/>`
    : `<rect x="${x(k[0])}" y="8" width="3" height="16" class="${(st.tr.players[k[2]] || {}).team || ""}"/>`)).join("")
    + (R.plant ? `<path d="M${x(R.plant.t)},0 l6,6 l-6,6 l-6,-6 z" class="c4"/>` : "") + `<rect x="${x(R.end)}" y="0" width="1.5" height="24" class="end"/>`;
  st.els.seek.max = String(st.len);
  st.els.len.textContent = mmss(st.len);
  const order = st.tr.rounds.map((r) => r.n);
  st.els.prev.disabled = order.indexOf(n) <= 0;
  st.els.next.disabled = order.indexOf(n) >= order.length - 1;
  st.els.play.textContent = "Play";
  if (st.shown) valCaption();
  const token = st.token = (st.token || 0) + 1;
  st.nodes.forEach((nd) => { nd.el.setAttribute("class", "val-p gone"); nd.cls = "val-p gone"; });  // the old round goes now
  st.els.under.innerHTML = st.els.marks.innerHTML = st.els.over.innerHTML = st.els.feed.innerHTML = "";
  st.els.ally.innerHTML = st.els.enemy.innerHTML = "";
  st.rosterHtml = {};
  st.els.clock.textContent = mmss(t);
  st.els.seek.value = String(t);
  let P = st.cache[n];
  if (!P) {
    const pr = st.paths && st.paths.byN[n];
    if (pr) P = await valExactRound(st, R, pr).catch(() => null);  // can't be unpacked: route it like any other round
    // Someone the replay has nothing on this round is routed between Riot's positions when the replay couldn't be
    // matched to them or Riot saw them this round; otherwise they weren't in it (left the match) and aren't drawn.
    const routeIt = (p) => st.paths.has[p] === false || R.pos.some((q) => q[1] === p) || R.kills.some((k) => k[1] === p || k[2] === p);
    if (!P || P.some((e, p) => !e && routeIt(p))) {
      st.walk = await st.grid;
      const routed = valBuildRound(st, R, st.rep);
      P = P ? P.map((e, p) => e || (routeIt(p) ? routed[p] : VAL_ABSENT)) : routed;
    } else {
      P = P.map((e) => e || VAL_ABSENT);
    }
    if (vr !== st || st.token !== token) return;  // another round was picked meanwhile
    st.cache[n] = P;
  }
  st.P = P;
  if (st.paths && st.els.guess) {  // on an exact page the faded look needs explaining only when this round has it
    st.els.guess.hidden = !P.some((e) => (!e.exact && !e.absent) || (e.exact && e.xs.indexOf(-2) >= 0));
  }
  valSeek(t, play);
}

function valReplayHtml(m, tr, hasReplay, exact, unmatched = []) {
  const pts = tr.rounds.flatMap((r) => r.pos.map((q) => [q[2], q[3]])).concat(Object.values(tr.spawn || {}));
  const xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
  // zoom to where the match was played: minimaps have wide empty margins
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), side = Math.min(1000, Math.max(x1 - x0, y1 - y0) + 120);
  const corner = (a, b) => Math.round(Math.min(1000 - side, Math.max(0, (a + b - side) / 2)));
  const players = tr.players.map((p, i) => `<g class="val-p gone" data-p="${i}"><path class="cone" d="M0,0 L48,-24 A54,54 0 0,1 48,24 Z"/><circle r="20"/>
      ${safeUrl(p.icon) ? `<image href="${esc(p.icon)}" x="-18" y="-18" width="36" height="36" clip-path="url(#val-clip)"/>` : `<text y="6" text-anchor="middle">${esc((p.agent || "?").slice(0, 2))}</text>`}</g>`).join("");
  const map = tr.map ? `/valmap/${tr.map}.png` : m.map_icon;
  return `<div id="val-replay">
    <div class="dmap-stage cs-stage" id="val-stage"><svg viewBox="${corner(x0, x1)} ${corner(y0, y1)} ${side} ${side}" role="img" aria-label="Top-down replay of the round">
        <defs><clipPath id="val-clip"><circle r="17.5"/></clipPath></defs>
        ${safeUrl(map) ? `<image href="${esc(map)}" x="0" y="0" width="1000" height="1000"/>` : ""}
        <g id="val-under"></g><g id="val-marks"></g>${players}<g id="val-over"></g></svg>
      <ol class="cs-feed" id="val-feed" aria-live="off"></ol></div>
    <svg class="rp-strip" id="val-strip" viewBox="0 0 1000 24" preserveAspectRatio="none" aria-hidden="true"></svg>
    <input type="range" class="rp-seek" id="val-seek" min="0" max="1" step="0.05" value="0" aria-label="Round time">
    <div class="rp-controls"><button class="chip" id="val-prev" aria-label="Previous round">&lsaquo;</button><button class="chip" id="val-play">Play</button><button class="chip" id="val-next" aria-label="Next round">&rsaquo;</button>
      <span class="rp-clock"><b id="val-clock">0:00</b> / <span id="val-len">0:00</span></span>
      <div class="chips" role="group" id="val-speed" aria-label="Playback speed">${VAL_SPEEDS.map((s) => `<button class="chip" data-v="${s}" aria-pressed="${s === 2}">${s === 0.5 ? "½" : s}x</button>`).join("")}</div></div>
    <div class="cs-roster val-roster"><div id="val-ally"></div><div id="val-enemy"></div></div>
    <div class="legend"><span><i style="background:${SERIES[0]}"></i>Your team</span><span><i style="background:${SERIES[1]}"></i>Enemy team</span>
      <span><i class="ring" style="border-color:#fff"></i>You</span><span id="val-l-guess"${exact && !unmatched.length ? " hidden" : ""}><i class="val-l-guess"></i>${exact ? "Estimated, or off the map" : "Estimated position"}</span><span><i class="cs-l-c4"></i>Spike</span>
      ${hasReplay ? `<span><i class="cs-l-smoke"></i>Smoke</span><span><i class="cs-l-fire"></i>Fire</span><span><i class="val-l-slow"></i>Slow or tether</span><span><i class="val-l-trap"></i>Trap, wall or device</span><span><i class="val-l-orb"></i>Ult orb</span>` : ""}</div>
    ${exact ? `<p class="note">Everyone's movement comes from your saved replay: exact positions and facing eight times a second.${unmatched.length ? ` ${esc(unmatched.join(" and ").replace(/^./, (c) => c.toUpperCase()))} couldn't be matched to the replay, so positions between kills are estimated for ${unmatched.length === 1 && unmatched[0] === "you" ? "you" : "them"} and drawn faded.` : ""} The cone is where each player was looking and the line behind them is their last two seconds. In the team lists, kills count up as the round plays and damage is the round's total.</p>`
      : `<p class="note">Positions are exact at every kill, plant and defuse, where Riot records all ten players${hasReplay ? " (and wherever someone threw an ability, from your saved replay)" : ""}. In between, each player follows the shortest way along the map and is drawn faded. The cone is where they were looking at that moment. In the team lists, kills count up as the round plays and damage is the round's total.</p>`}
    ${hasReplay ? (exact ? "" : valNoPathsNote(m.replay, Boolean(m.paths_on_server))) : `<p class="note">Download this match's replay from your match history in VALORANT and the tracker adds everyone's movement, smokes, walls, traps, flashes and ultimates here. It reads replays the next time it syncs with the Riot Client open.</p>`}</div>`;
}

// Why a saved replay gave no exact movement (paths.py says), for the note under the replay.
function valNoPathsNote(rep, onServer) {
  const why = (rep || {}).paths;
  if (!why) return `<p class="note">The tracker reads everyone's exact movement from saved replays now. This one was read before that, and is read again the next time the tracker syncs.</p>`;
  if (why === "exact") {
    return !onServer ? `<p class="note">Everyone's exact movement was read from this replay and reaches this page with the tracker's next sync. Until then, positions between kills are estimated.</p>`
      : typeof DecompressionStream !== "function" ? `<p class="note">Everyone's exact movement was read from this replay, but this browser can't unpack it, so positions between kills are estimated.</p>`
      : `<p class="note">Everyone's exact movement was read from this replay, but it doesn't fit this match's list of players, so positions between kills are estimated.</p>`;
  }
  const patch = (why.match(/^release-([\d.]+) can't be read yet/) || [])[1];
  const plain = patch ? `it's from game patch ${patch}, which the tracker can't read yet. Each patch changes how replays are scrambled, and the tracker only reads patches it knows`
    : /didn't unscramble/.test(why) ? "it didn't unscramble with what the tracker knows about its game patch"
    : /couldn't be read|error/.test(why) ? "the tracker hit an error reading it"
    : /could be matched/.test(why) ? "too few of its players could be matched to this match"
    : why.replace(/\s*\([^)]*\)/g, "");
  return `<p class="note">Everyone's exact movement couldn't be read from this replay: ${esc(plain)}. Positions between kills are estimated.</p>`;
}

// Wires the replay built by valReplayHtml and returns the handle the shared round map drives it with.
function valReplay(m, tr, pa) {
  const stage = document.getElementById("val-stage"), el = (id) => document.getElementById(id);
  const reps = {};
  for (const r of (m.replay || {}).rounds || []) reps[r.n] = r;
  const paths = pa ? { hz: pa.hz, t0: pa.t0, has: pa.has || [], byN: {} } : null;
  for (const r of (pa && pa.rounds) || []) paths.byN[r.n] = r;
  const byWho = {};
  tr.players.forEach((p, i) => { byWho[`${p.me ? "me" : p.team}|${p.agent}`] = i; });
  vr = { nav: state.nav, m, tr, reps, paths, byWho, cache: {}, speed: 2, shown: true, last: performance.now(), grid: valGrid(tr.map),
    order: { ally: tr.players.map((p, i) => (p.team === "ally" ? i : -1)).filter((i) => i >= 0), enemy: tr.players.map((p, i) => (p.team === "enemy" ? i : -1)).filter((i) => i >= 0) },
    nodes: tr.players.map((_, p) => { const g = stage.querySelector(`.val-p[data-p="${p}"]`); return { el: g, cone: g.querySelector(".cone"), cls: "val-p gone" }; }),
    els: { under: el("val-under"), marks: el("val-marks"), over: el("val-over"), feed: el("val-feed"), strip: el("val-strip"), seek: el("val-seek"), play: el("val-play"),
      prev: el("val-prev"), next: el("val-next"), clock: el("val-clock"), len: el("val-len"), ally: el("val-ally"), enemy: el("val-enemy"),
      guess: el("val-l-guess") } };
  const st = vr, handle = { stage, onRound: null,
    get round() { return st.round; },
    show(on) { st.shown = on; el("val-replay").hidden = !on; el("mm-stage").hidden = on; if (on) valCaption(); else if (vr === st) valPlay(false); },
    play(n, t) { valLoad(n, Math.max(0, t || 0), true); } };
  // what is under the pointer: a player or a piece of utility
  stage.querySelector("svg").addEventListener("pointermove", (ev) => {
    const g = ev.target.closest("[data-p], [data-u]");
    if (!g) return hideTip();
    if (g.dataset.p != null) {
      const p = Number(g.dataset.p), pl = tr.players[p], a = st.P && st.pos && st.pos[p], e = (st.R.eco || [])[p] || [];
      if (!a) return hideTip();
      const last = st.P[p].known.filter((f) => f.t <= st.t + 0.01).pop();
      showTip(`<b>${esc(pl.name)}${pl.me ? " (you)" : ""}</b>${esc(pl.agent)}${e[0] ? `, ${esc(e[0])}` : ""}${e[1] ? `, ${esc(e[1])} shields` : ""}<br>`
        + (a.sure <= 0.35 ? "Exact position" : a.off ? "Off the map (an Iso duel or a fall): shown where they left it" : `Estimated: ${last ? `last seen ${mmss(last.t)}${last.src === "cast" ? " using an ability" : ""}` : "not seen yet this round"}`), ev.clientX, ev.clientY);
    } else {
      const u = ((st.rep || {}).utility || [])[Number(g.dataset.u)];
      if (!u) return hideTip();
      showTip(`<b>${esc(valUtilName(u.what))}</b>${u.who === "me" ? "Yours" : u.who === "ally" ? "Your team's" : u.who === "enemy" ? "Enemy" : "Either team's"} ${esc(u.agent || "")}, ${mmss(Math.max(0, u.t))}${u.dur != null ? ` for ${u.dur} s` : " until the round ended"}${u.area ? `<br>${esc(u.area)}` : ""}`, ev.clientX, ev.clientY);
    }
  });
  stage.querySelector("svg").addEventListener("pointerleave", hideTip);
  st.els.play.addEventListener("click", () => { if (!st.playing && st.t >= st.len) st.t = 0; valPlay(!st.playing); });
  st.els.seek.addEventListener("input", (e) => valSeek(Number(e.target.value)));
  const step = (d) => { const order = tr.rounds.map((r) => r.n), n = order[order.indexOf(st.round) + d]; if (n == null) return; valLoad(n, 0, st.playing); if (handle.onRound) handle.onRound(n); };
  st.els.prev.addEventListener("click", () => step(-1));
  st.els.next.addEventListener("click", () => step(1));
  document.querySelectorAll("#val-speed .chip").forEach((b) => b.addEventListener("click", () => {
    st.speed = Number(b.dataset.v);
    document.querySelectorAll("#val-speed .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  const first = tr.rounds[0];
  Object.assign(st, { R: first, round: first.n });  // known at once; its routes follow a moment later
  valLoad(first.n);
  requestAnimationFrame((t) => valFrame(st, t));
  return handle;
}

// What the player used each round, from the saved replay (one line in the round list).
function valMyUtilityHtml(rep) {
  const mine = ((rep || {}).utility || []).filter((u) => u.who === "me" && u.kind !== "thrown" && !/TrajectoryWarning|Segment/.test(u.what || ""));
  const out = [];
  for (const u of mine) {
    const name = valUtilName(u.what), prev = out[out.length - 1];
    if (prev && prev.name === name && u.t - prev.t < 2) continue;  // one cast that left several objects
    out.push({ name, t: u.t, area: u.area });
  }
  return out.length ? `<div class="muted">Your utility: ${out.map((u) => `${esc(u.name)} ${u.t < 0 ? "in buy phase" : mmss(u.t)}${u.area ? ` <span class="muted">(${esc(u.area)})</span>` : ""}`).join(", ")}</div>` : "";
}

MATCH_VIEWS.valorant = function viewValorantMatch(res, mid) {
  const m = res.match.data, gid = res.game.id;
  const rounds = m.rounds || [];
  const rb = m.round_based !== false && rounds.length > 0;
  const tr = (res.extra || {}).tracks;
  const replay = Boolean(rb && tr && tr.v === 1 && (tr.rounds || []).length && (tr.players || []).length);
  const pa = (res.extra || {}).paths;  // everyone's exact movement from the saved replay, listed in the same player order
  const exact = Boolean(replay && pa && pa.v === 1 && pa.hz > 0 && (pa.rounds || []).length && typeof DecompressionStream === "function"
    && (pa.agents || []).join("|") === tr.players.map((p) => p.agent).join("|"));
  const reps = {};
  for (const r of (m.replay || {}).rounds || []) reps[r.n] = r;
  const hasReplay = Object.keys(reps).length > 0;
  vr = null;
  const verdict = !rb ? `#${m.placement} of ${m.players}` : m.won ? "Victory" : m.won === false ? "Defeat" : "Draw";
  const tone = !rb ? (m.placement === 1 ? "good" : "") : m.won ? "good" : m.won === false ? "bad" : "";
  const fk = rounds.filter((r) => r.fk).length, fd = rounds.filter((r) => r.fd).length;
  const fact = (v, l, cls = "") => `<div><b class="${cls}">${v}</b><span>${l}</span></div>`;
  const hasEconomy = rounds.some((r) => r.loadout != null);
  const ults = hasReplay ? Object.values(reps).reduce((n, r) => n + (r.ults || []).filter((u) => u.who === "me").length, 0) : null;

  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(res.game.name || "VALORANT")}</a>, ${esc(m.queue)}, ${new Date(m.start * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}${hasReplay ? ", replay saved" : ""}</div>
      <h1><span class="${tone}">${verdict}</span>${rb && m.rounds_won != null ? ` ${m.rounds_won}–${m.rounds_lost}` : ""} on ${esc(m.map)}</h1>
      <div class="facts">
        ${fact(`<span class="ic">${safeUrl(m.agent_icon) ? `<img src="${esc(m.agent_icon)}" alt="">` : ""}${esc(m.agent)}</span>`, "Agent")}
        ${fact(`${m.kills}/${m.deaths}/${m.assists}`, "K / D / A")}
        ${m.acs != null && rb ? fact(m.acs, "Combat score") : ""}
        ${m.adr != null && rb ? fact(m.adr, "Damage / round") : ""}
        ${m.hs_pct != null ? fact(`${m.hs_pct}%`, "Headshots") : ""}
        ${rb ? fact(`${fk} / ${fd}`, "First kills / deaths") : ""}
        ${ults ? fact(ults, "Ultimates used") : ""}
        ${m.rr_change != null ? fact(`${m.rr_change > 0 ? "+" : ""}${m.rr_change}`, "RR", m.rr_change > 0 ? "good" : m.rr_change < 0 ? "bad" : "") : ""}
        ${m.rank ? fact(esc(m.rank), "Rank after") : ""}
        ${fact(`${Math.round((m.length_sec || 0) / 60)} min`, "Length")}
      </div>
    </section>
    ${rb ? `<section class="match-grid">
      <div class="panel"><div class="section-head"><h2>${replay ? "Round replay" : "Round map"}</h2><span class="sub" id="mm-caption"></span></div>
        <div class="chips" role="group" id="mm-kind">
          ${replay ? `<button class="chip" data-v="replay" aria-pressed="true">Replay</button>` : ""}
          <button class="chip" data-v="death" aria-pressed="${!replay}">Deaths</button>
          <button class="chip" data-v="kill" aria-pressed="false">Kills</button>
          <button class="chip" data-v="both" aria-pressed="false">Both</button>
        </div>
        ${replay ? valReplayHtml({ ...m, paths_on_server: Boolean(pa && pa.v === 1) }, tr, hasReplay, exact, exact ? (pa.has || []).map((h, i) => (h ? null : tr.players[i].me ? "you" : `${tr.players[i].agent} (${tr.players[i].team === "ally" ? "your team" : "enemy"})`)).filter(Boolean) : []) : ""}
        <div id="mm-stage" class="dmap-stage"${replay ? " hidden" : ""}></div>
        ${!replay ? `<p class="note">The round replay covers matches still in Riot's recent history (your last 25 or so). This one is older, so only its kills and deaths are on the map.</p>` : ""}
      </div>
      <div class="panel"><div class="section-head"><h2>Rounds</h2>${replay ? `<span class="sub">Select a round, or a kill in it, to play it</span>` : ""}<button class="linkish" id="mm-all" hidden>Show all rounds</button></div>
        <ol class="rounds" id="mm-rounds">${roundsListHtml(rounds, { reviews: res.reviews, frames: res.frames, abilities: m.abilities, more: hasReplay ? (r) => valMyUtilityHtml(reps[r.n]) : null })}</ol>
      </div>
    </section>` : ""}
    ${rb && m.abilities ? abilitiesPanelHtml(m.abilities) : ""}
    ${rb && hasEconomy ? `<section class="panel chart"><div class="section-head"><h2>Economy</h2><span class="sub">Average loadout value at the start of each round</span></div><div id="econ"></div></section>` : ""}
    ${m.scoreboard ? `<section class="panel"><div class="section-head"><h2>Scoreboard</h2></div>${scoreboardHtml(m.scoreboard, rb)}</section>`
      : `<section class="panel"><p class="muted" style="margin:0">The full scoreboard, kill feed and team economy appear once the tracker re-downloads this match. That happens on its own the next time VALORANT or the Riot client is open.</p></section>`}
    ${matchCoachHtml(exact ? "Reads every round of this match, with everyone's movement and utility from your saved replay."
      : replay ? `Reads every round of this match, with where all ten players stood at each kill${hasReplay ? " and everyone's utility from your saved replay" : ""}.` : "Reads every round of this match.", "Or ask about this match, e.g. why did we lose the second half?")}`;
  setBg(document.getElementById("banner"), safeUrl(m.map_splash));

  if (rb) {
    wireRoundMap(m, rounds, replay ? valReplay(m, tr, exact ? pa : null) : null);
    if (hasEconomy) drawEconomy(document.getElementById("econ"), rounds);
  }

  wireMatchCoach(gid, mid, res.coach, "The coach is going through the rounds. This can take a minute or two.");
};
