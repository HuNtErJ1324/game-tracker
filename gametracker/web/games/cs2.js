"use strict";
// CS2's match pages (match_view "cs2"): one for live-tracked matches, one for downloaded demos. A demo's page has a
// top-down replay of every round, drawn from the movement the tracker read out of the demo file.

const CS_SPEEDS = [0.5, 1, 2, 4, 8];
const CS_C4_SEC = 40;  // the bomb's timer in competitive play
let cs = null;         // the round replay's state while a demo match is open

async function csUnpack(b64) {
  const bin = atob(b64), buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new DataView(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream("deflate"))).arrayBuffer());
}

// One player at second t of the round: position on the 1000-wide radar, view direction, health, flags and weapon.
// Null while dead. A sample is 8 bytes: x, y (uint16), yaw, health, flags, weapon (uint8).
function csAt(st, p, t) {
  const v = st.view, n = st.R.len, f = Math.max(0, t * st.tr.hz), i = Math.min(n - 1, Math.floor(f)), o = (p * n + i) * 8;
  if (!v.getUint8(o + 5)) return null;
  const a = { x: v.getUint16(o, true) / 65.535, y: v.getUint16(o + 2, true) / 65.535, yaw: v.getUint8(o + 4) * 360 / 256,
    hp: v.getUint8(o + 5), flags: v.getUint8(o + 6), weapon: st.tr.weapons[v.getUint8(o + 7)] || "" };
  if (i + 1 >= n || !v.getUint8(o + 13)) return a;
  const bx = v.getUint16(o + 8, true) / 65.535, by = v.getUint16(o + 10, true) / 65.535, w = f - i;
  if (Math.hypot(bx - a.x, by - a.y) > 60) return a;  // moved by the game, not on foot
  a.x += (bx - a.x) * w;
  a.y += (by - a.y) * w;
  a.yaw += (((v.getUint8(o + 12) - v.getUint8(o + 4) + 384) % 256) - 128) * 360 / 256 * w;  // the short way round
  return a;
}

function csDraw() {
  const st = cs;
  if (!st || !st.view) return;
  const R = st.R, t = st.t, tr = st.tr, unit = tr.unit, fast = Math.max(1, st.speed), f1 = (v) => v.toFixed(1);
  const pos = st.pos = tr.players.map((_, p) => (st.team[p] ? csAt(st, p, t) : null));
  let carried = false;
  st.nodes.forEach((nd, p) => {
    const a = pos[p];
    const cls = !a ? "cs-p gone" : `cs-p ${st.team[p]}${tr.players[p].me ? " me" : ""}${a.flags & 2 ? " flashed" : ""}${a.flags & 1 ? " lower" : ""}${a.flags & 4 ? " has-bomb" : ""}`;
    if (cls !== nd.cls) { nd.el.setAttribute("class", cls); nd.cls = cls; }
    if (!a) return;
    nd.el.setAttribute("transform", `translate(${f1(a.x)} ${f1(a.y)})`);
    nd.cone.setAttribute("transform", `rotate(${(-a.yaw).toFixed(0)})`);
    nd.hp.setAttribute("width", f1(0.28 * a.hp));
    if (a.flags & 4) carried = true;
  });

  let under = "", marks = "", over = "";
  for (const g of R.nades) {
    if (t < g.t0) continue;
    const x = g.x * 1000, y = g.y * 1000;
    if (g.p && t < g.t1) {  // in the air: the path so far and the grenade itself
      const n = g.p.length / 2, u = Math.min(n - 1, (t - g.t0) / Math.max(0.01, g.t1 - g.t0) * (n - 1)), i = Math.floor(u), j = Math.min(n - 1, i + 1), w = u - i;
      const px = g.p[2 * i] + (g.p[2 * j] - g.p[2 * i]) * w, py = g.p[2 * i + 1] + (g.p[2 * j + 1] - g.p[2 * i + 1]) * w;
      let d = `M${g.p[0]},${g.p[1]}`;
      for (let k = 1; k <= i; k++) d += ` L${g.p[2 * k]},${g.p[2 * k + 1]}`;
      under += `<path class="cs-trail" d="${d} L${f1(px)},${f1(py)}"/>`;
      over += `<circle class="cs-nade ${g.k}" cx="${f1(px)}" cy="${f1(py)}" r="6"/>`;
    } else if (g.dud) {
      continue;
    } else if (g.k === "smoke" && t < g.t2) {
      under += `<circle class="cs-smoke" cx="${x}" cy="${y}" r="${f1(144 * unit)}" opacity="${Math.min(1, (g.t2 - t) / 1.5).toFixed(2)}"/>`;
    } else if (g.k === "molotov" && t < g.t2) {
      under += `<circle class="cs-fire" cx="${x}" cy="${y}" r="${f1(110 * unit)}" opacity="${Math.min(1, (g.t2 - t) / 0.8).toFixed(2)}"/>`;
    } else if ((g.k === "flash" || g.k === "he") && t - g.t1 < 0.45 * fast) {
      const a = (t - g.t1) / (0.45 * fast);
      over += `<circle class="cs-pop ${g.k}" cx="${x}" cy="${y}" r="${f1(10 + a * (g.k === "he" ? 45 : 32))}" opacity="${(1 - a).toFixed(2)}"/>`;
    }
  }
  const b = R.bomb || {};
  if (b.plant && t >= b.plant.t) {
    const x = b.plant.x * 1000, y = b.plant.y * 1000;
    const done = b.defused != null && t >= b.defused ? "defused" : b.exploded != null && t >= b.exploded ? "exploded" : "";
    const defusing = !done && (b.defusing || []).some(([dt, p, kit]) => t >= dt && t <= dt + (kit ? 5 : 10) && pos[p] && Math.hypot(pos[p].x - x, pos[p].y - y) < 60);
    const left = Math.max(0, (b.exploded != null ? b.exploded : b.plant.t + CS_C4_SEC) - t);
    under += `<rect class="cs-c4 planted ${done}" x="${x - 11}" y="${y - 8}" width="22" height="16"/>`;
    over += `<text class="cs-c4-text ${done}" x="${x}" y="${y + 46}" text-anchor="middle">${done === "defused" ? "Defused" : done ? "Exploded" : `${defusing ? "Defusing, " : ""}${Math.ceil(left)} s`}</text>`;
    if (done === "exploded" && t - b.exploded < 1.2 * fast) {
      const a = (t - b.exploded) / (1.2 * fast);
      over += `<circle class="cs-pop he" cx="${x}" cy="${y}" r="${f1(20 + a * 1750 * unit)}" opacity="${(1 - a).toFixed(2)}"/>`;
    }
  } else if (!carried && b.drops) {  // on the ground where its carrier left it
    const d = b.drops.filter((d) => d[0] <= t).pop();
    if (d) under += `<rect class="cs-c4" x="${d[1] * 1000 - 9}" y="${d[2] * 1000 - 7}" width="18" height="14"><title>The bomb, dropped</title></rect>`;
  }
  const feed = [];
  for (const k of R.kills) {
    if (k[0] > t) break;
    const age = t - k[0], killer = k[1] >= 0 ? tr.players[k[1]] : null, victim = tr.players[k[2]];
    if (k[5] != null) {
      const vx = k[5] * 1000, vy = k[6] * 1000;
      marks += `<path class="cs-x ${st.team[k[2]] || ""}${k[2] === st.me ? " me" : ""}" d="M${f1(vx - 9)},${f1(vy - 9)} l18,18 m0,-18 l-18,18"/>`;
      const from = killer && age < 1.2 * fast && k[1] !== k[2] ? csAt(st, k[1], k[0]) : null;
      if (from) marks += `<line class="cs-kill ${st.team[k[1]] || ""}" x1="${f1(from.x)}" y1="${f1(from.y)}" x2="${f1(vx)}" y2="${f1(vy)}" opacity="${(1 - age / (1.2 * fast)).toFixed(2)}"/>`;
    }
    if (age < 6 * fast) feed.push(`<li><span class="${killer ? st.team[k[1]] || "" : "muted"}">${esc(killer ? killer.name : "World")}</span> <span class="muted">${esc(k[3])}${k[4] ? ", headshot" : ""}</span> <span class="${st.team[k[2]] || ""}">${esc(victim ? victim.name : "?")}</span></li>`);
  }
  const S = R.shots, win = 0.1 * fast;
  for (let i = 0; i < S.length; i += 2) {  // a streak ahead of whoever is firing
    const ts = S[i] / 16;
    if (ts > t) break;
    const a = t - ts <= win ? pos[S[i + 1]] : null;
    if (!a) continue;
    const c = Math.cos(a.yaw * Math.PI / 180), s = -Math.sin(a.yaw * Math.PI / 180);
    over += `<line class="cs-shot" x1="${f1(a.x + 15 * c)}" y1="${f1(a.y + 15 * s)}" x2="${f1(a.x + 75 * c)}" y2="${f1(a.y + 75 * s)}"/>`;
  }
  st.els.under.innerHTML = under;
  st.els.marks.innerHTML = marks;
  st.els.over.innerHTML = over;

  const feedHtml = feed.slice(-5).join("");
  if (feedHtml !== st.feedHtml) st.els.feed.innerHTML = st.feedHtml = feedHtml;
  for (const side of ["ally", "enemy"]) {
    const rows = st.order[side].map((p) => {
      const a = pos[p], name = esc(tr.players[p].name);
      return a ? `<li class="${tr.players[p].me ? "me" : ""}"><span class="nm">${name}</span><span class="wp">${a.flags & 4 ? `<span class="badge">Bomb</span> ` : ""}${esc(a.weapon)}</span><span class="bar"><i style="width:${a.hp}%"></i></span><b>${a.hp}</b></li>`
        : `<li class="dead"><span class="nm">${name}</span><span class="wp"></span><span class="bar"></span><b>dead</b></li>`;
    }).join("");
    const html = `<h3>${st.heads[side]} <span>${st.order[side].filter((p) => pos[p]).length} alive</span></h3><ol>${rows}</ol>`;
    if (html !== st.rosterHtml[side]) st.els[side].innerHTML = st.rosterHtml[side] = html;
  }
  st.els.clock.textContent = mmss(t);
  if (document.activeElement !== st.els.seek || st.playing) st.els.seek.value = String(t);
}

function csPlay(on) {
  cs.playing = Boolean(on) && Boolean(cs.view) && cs.t < cs.len;
  cs.last = performance.now();
  cs.els.play.textContent = cs.playing ? "Pause" : "Play";
}

function csSeek(t, play) {
  cs.t = Math.min(cs.len, Math.max(0, t));
  if (play != null) csPlay(play);
  csDraw();
}

function csFrame(now) {
  const st = cs;
  if (!st || st.nav !== state.nav || !document.getElementById("cs-stage")) return;  // left the page
  if (st.playing) {
    st.t = Math.min(st.len, st.t + (Math.min(250, now - st.last) / 1000) * st.speed);
    if (st.t >= st.len) csPlay(false);
    csDraw();
  }
  st.last = now;
  requestAnimationFrame(csFrame);
}

function csCaption() {
  const st = cs, r = st.m.rounds.find((x) => x.n === st.R.n) || {};
  document.getElementById("mm-caption").textContent = `Round ${st.R.n + 1} of ${st.tr.rounds.length}${r.side ? `, ${r.won ? "won" : "lost"}${r.end ? ` (${r.end})` : ""}` : ""}`;
}

// Show round n at second t of it, playing or paused. The round's movement is unpacked the first time it is opened.
async function csLoad(n, t = 0, play = false) {
  const st = cs, R = st && st.tr.rounds.find((r) => r.n === n);
  if (!R) return;
  const r = st.m.rounds.find((x) => x.n === n) || {}, mine = R.sides[st.me] || r.side, upper = (s) => (s ? s.toUpperCase() : "?");
  Object.assign(st, { R, round: n, view: null, t: 0, playing: false, len: Math.max(1 / st.tr.hz, (R.len - 1) / st.tr.hz), feedHtml: null, rosterHtml: {} });
  st.team = R.sides.map((s) => (s ? (s === mine ? "ally" : "enemy") : null));
  st.order = { ally: [], enemy: [] };
  st.team.forEach((side, p) => { if (side) st.order[side].push(p); });
  st.order.ally.sort((a, b) => (b === st.me) - (a === st.me));
  st.heads = { ally: `Your team, ${upper(mine)}`, enemy: `Enemy team, ${upper(mine === "ct" ? "t" : mine === "t" ? "ct" : null)}` };
  const x = (s) => (1000 * s / st.len).toFixed(1), bomb = R.bomb || {};
  st.els.strip.innerHTML = R.kills.map((k) => (k[2] === st.me ? `<rect x="${x(k[0])}" y="0" width="4" height="24" class="you"/>` : `<rect x="${x(k[0])}" y="8" width="3" height="16" class="${st.team[k[2]] || ""}"/>`)).join("")
    + (bomb.plant ? `<path d="M${x(bomb.plant.t)},0 l6,6 l-6,6 l-6,-6 z" class="c4"/>` : "") + `<rect x="${x(R.end)}" y="0" width="1.5" height="24" class="end"/>`;
  st.els.seek.max = String(st.len);
  st.els.len.textContent = mmss(st.len);
  st.els.prev.disabled = !st.tr.rounds.some((q) => q.n < n);
  st.els.next.disabled = !st.tr.rounds.some((q) => q.n > n);
  st.els.play.textContent = "Play";
  if (st.shown) csCaption();
  const token = st.token = (st.token || 0) + 1;
  try {
    st.cache[n] = st.cache[n] || await csUnpack(R.d);
  } catch (e) {
    if (cs === st && st.token === token) st.els.feed.innerHTML = `<li class="bad">This round's movement couldn't be unpacked.</li>`;
    return;
  }
  if (cs !== st || st.token !== token) return;  // another round was picked meanwhile
  st.view = st.cache[n];
  csSeek(t, play);
}

function csReplayHtml(m, tracks) {
  const short = (s) => (s.length > 10 ? `${s.slice(0, 9)}…` : s);
  // Zoom to the part of the radar the match was played on: most radars have wide empty margins.
  const [x0, y0, x1, y1] = tracks.box || [0, 0, 1000, 1000], side = Math.min(1000, Math.max(x1 - x0, y1 - y0) + 110);
  const corner = (a, b) => Math.round(Math.min(1000 - side, Math.max(0, (a + b - side) / 2)));
  const players = tracks.players.map((p, i) => `<g class="cs-p gone" data-p="${i}"><path class="cone" d="M0,0 L36,-18 A40,40 0 0,1 36,18 Z"/><circle r="12"/><rect class="c4" x="8" y="-23" width="13" height="10"/>
      <text y="-18" text-anchor="middle">${esc(short(p.name))}</text><rect class="hp-bg" x="-14" y="16" width="28" height="5"/><rect class="hp" x="-14" y="16" width="28" height="5"/></g>`).join("");
  return `<div id="cs-replay">
    <div class="dmap-stage cs-stage" id="cs-stage"><svg viewBox="${corner(x0, x1)} ${corner(y0, y1)} ${side} ${side}" role="img" aria-label="Top-down replay of the round">
        ${safeUrl(m.map_icon) ? `<image href="${esc(m.map_icon)}" x="0" y="0" width="1000" height="1000"/>` : ""}
        <g id="cs-under"></g><g id="cs-marks"></g>${players}<g id="cs-over"></g></svg>
      <ol class="cs-feed" id="cs-feed" aria-live="off"></ol></div>
    <svg class="rp-strip" id="cs-strip" viewBox="0 0 1000 24" preserveAspectRatio="none" aria-hidden="true"></svg>
    <input type="range" class="rp-seek" id="cs-seek" min="0" max="1" step="0.05" value="0" aria-label="Round time">
    <div class="rp-controls"><button class="chip" id="cs-prev" aria-label="Previous round">&lsaquo;</button><button class="chip" id="cs-play">Play</button><button class="chip" id="cs-next" aria-label="Next round">&rsaquo;</button>
      <span class="rp-clock"><b id="cs-clock">0:00</b> / <span id="cs-len">0:00</span></span>
      <div class="chips" role="group" id="cs-speed" aria-label="Playback speed">${CS_SPEEDS.map((s) => `<button class="chip" data-v="${s}" aria-pressed="${s === 2}">${s === 0.5 ? "½" : s}x</button>`).join("")}</div></div>
    <div class="cs-roster"><div id="cs-ally"></div><div id="cs-enemy"></div></div>
    <div class="legend"><span><i style="background:${SERIES[0]}"></i>Your team</span><span><i style="background:${SERIES[1]}"></i>Enemy team</span>
      <span><i class="ring" style="border-color:#fff"></i>You</span><span><i class="cs-l-smoke"></i>Smoke</span><span><i class="cs-l-fire"></i>Fire</span><span><i class="cs-l-c4"></i>Bomb</span>
      <span class="muted">White dot: flashed. Bars above the slider: deaths.</span></div></div>`;
}

// Wires the replay built by csReplayHtml and returns the handle the shared round map drives it with.
function csReplay(m, tracks) {
  const stage = document.getElementById("cs-stage"), el = (id) => document.getElementById(id);
  cs = { nav: state.nav, m, tr: tracks, me: tracks.players.findIndex((p) => p.me), cache: {}, speed: 2, shown: true, last: performance.now(),
    nodes: tracks.players.map((_, p) => { const g = stage.querySelector(`.cs-p[data-p="${p}"]`); return { el: g, cone: g.querySelector(".cone"), hp: g.querySelector(".hp"), cls: "cs-p gone" }; }),
    els: { under: el("cs-under"), marks: el("cs-marks"), over: el("cs-over"), feed: el("cs-feed"), strip: el("cs-strip"), seek: el("cs-seek"), play: el("cs-play"),
      prev: el("cs-prev"), next: el("cs-next"), clock: el("cs-clock"), len: el("cs-len"), ally: el("cs-ally"), enemy: el("cs-enemy") } };
  const st = cs, handle = { stage, onRound: null,
    get round() { return st.round; },
    show(on) { st.shown = on; el("cs-replay").hidden = !on; el("mm-stage").hidden = on; if (on) csCaption(); else if (cs === st) csPlay(false); },
    play(n, t) { csLoad(n, Math.max(0, t || 0), true); } };
  st.nodes.forEach((nd, p) => {
    const tip = (ev) => { const a = st.pos && st.pos[p]; if (a) showTip(`<b>${esc(tracks.players[p].name)}${tracks.players[p].me ? " (you)" : ""}</b>${a.hp} health${a.weapon ? `, ${esc(a.weapon)}` : ""}${a.flags & 4 ? "<br>Carrying the bomb" : ""}${a.flags & 2 ? "<br>Flashed" : ""}`, ev.clientX, ev.clientY); };
    nd.el.addEventListener("pointermove", tip);
    nd.el.addEventListener("pointerleave", hideTip);
  });
  st.els.play.addEventListener("click", () => { if (!st.playing && st.t >= st.len) st.t = 0; csPlay(!st.playing); });
  st.els.seek.addEventListener("input", (e) => csSeek(Number(e.target.value)));
  const step = (d) => { const order = tracks.rounds.map((r) => r.n), n = order[order.indexOf(st.round) + d]; if (n == null) return; csLoad(n, 0, st.playing); if (handle.onRound) handle.onRound(n); };
  st.els.prev.addEventListener("click", () => step(-1));
  st.els.next.addEventListener("click", () => step(1));
  document.querySelectorAll("#cs-speed .chip").forEach((b) => b.addEventListener("click", () => {
    st.speed = Number(b.dataset.v);
    document.querySelectorAll("#cs-speed .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  const first = tracks.rounds[0];
  Object.assign(st, { R: first, round: first.n });  // known at once; its movement arrives a moment later
  csLoad(first.n);
  requestAnimationFrame(csFrame);
  return handle;
}

function viewCs2DemoMatch(res, mid) {
  const m = res.match.data, gid = res.game.id, rounds = m.rounds || [];
  const tracks = (res.extra || {}).tracks;
  const replay = Boolean(tracks && tracks.v === 1 && (tracks.rounds || []).length && typeof DecompressionStream === "function");
  cs = null;
  const verdict = m.won ? "Victory" : m.won === false ? "Defeat" : "Draw";
  const tone = m.won ? "good" : m.won === false ? "bad" : "";
  const fact = (v, l, cls = "") => `<div><b class="${cls}">${v}</b><span>${l}</span></div>`;
  const fk = rounds.filter((r) => r.fk).length, fd = rounds.filter((r) => r.fd).length;
  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(res.game.name || "Counter-Strike 2")}</a>, ${esc(m.queue)}, ${new Date(m.start * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}, from demo</div>
      <h1><span class="${tone}">${verdict}</span> ${m.rounds_won}–${m.rounds_lost} on ${esc(m.map)}</h1>
      <div class="facts">
        ${fact(`${m.kills}/${m.deaths}/${m.assists}`, "K / D / A")}${fact(m.adr, "Damage / round")}
        ${m.hs_pct != null ? fact(`${m.hs_pct}%`, "Headshot kills") : ""}${fact(`${fk} / ${fd}`, "First kills / deaths")}
        ${fact(m.mvps || 0, "MVPs")}${fact(rounds.length, "Rounds")}${fact(`${Math.round((m.length_sec || 0) / 60)} min`, "Length")}
      </div>
    </section>
    <section class="match-grid">
      <div class="panel"><div class="section-head"><h2>${replay ? "Round replay" : "Round map"}</h2><span class="sub" id="mm-caption"></span></div>
        <div class="chips" role="group" id="mm-kind">
          ${replay ? `<button class="chip" data-v="replay" aria-pressed="true">Replay</button>` : ""}
          <button class="chip" data-v="death" aria-pressed="${!replay}">Deaths</button>
          <button class="chip" data-v="kill" aria-pressed="false">Kills</button>
          <button class="chip" data-v="utility" aria-pressed="false">Utility</button>
          <button class="chip" data-v="both" aria-pressed="false">Both</button>
        </div>
        ${replay ? csReplayHtml(m, tracks) : ""}
        <div id="mm-stage" class="dmap-stage"${replay ? " hidden" : ""}></div>
      </div>
      <div class="panel"><div class="section-head"><h2>Rounds</h2>${replay ? `<span class="sub">Select a round, or a kill in it, to play it</span>` : ""}<button class="linkish" id="mm-all" hidden>Show all rounds</button></div>
        <ol class="rounds" id="mm-rounds">${roundsListHtml(rounds, { cs2: true, reviews: res.reviews, frames: res.frames })}</ol>
      </div>
    </section>
    <section class="panel chart"><div class="section-head"><h2>Economy</h2><span>Average gear value at the start of each round</span></div><div id="econ"></div></section>
    <section class="panel"><div class="section-head"><h2>Scoreboard</h2></div>${scoreboardHtml(m.scoreboard || [], true, { cs2: true })}</section>
    ${matchCoachHtml("Reads every round of this demo: positions, utility and the full scoreboard.")}`;
  setBg(document.getElementById("banner"), safeUrl(m.map_icon));
  wireRoundMap(m, rounds, replay ? csReplay(m, tracks) : null, { cs2: true });
  drawEconomy(document.getElementById("econ"), rounds);
  wireMatchCoach(gid, mid, res.coach, "The coach is going through the demo. This can take a minute or two.");
}

function viewCs2Match(res, mid) {
  if (res.match.data.source === "demo") return viewCs2DemoMatch(res, mid);
  const m = res.match.data, gid = res.game.id, rounds = m.rounds || [];
  const verdict = m.won ? "Victory" : m.won === false ? "Defeat" : m.partial ? "Unfinished" : "Draw";
  const tone = m.won ? "good" : m.won === false ? "bad" : "";
  const fact = (v, l, cls = "") => `<div><b class="${cls}">${v}</b><span>${l}</span></div>`;
  const BUYS = { pistol: "Pistol", eco: "Eco", half: "Half buy", full: "Full buy" };
  const side = (s) => (s === "ct" ? "CT" : s === "t" ? "T" : "?");
  const frames = res.frames || {};
  let prev = null;
  const list = rounds.map((r) => {
    const sep = prev && r.side !== prev ? `<li class="half-sep">Sides switch</li>` : "";
    prev = r.side;
    const badges = [r.kills >= 3 ? `<span class="badge good">${r.kills}K</span>` : "", r.hs ? `<span class="badge">${r.hs} headshot${r.hs > 1 ? "s" : ""}</span>` : "",
      r.bomb ? `<span class="badge">Bomb ${esc(r.bomb)}</span>` : ""].join("");
    return `${sep}<li class="round ${r.won ? "won" : "lost"}">
      <div class="rhead"><span class="rnum">${r.n + 1}</span><span class="res ${r.won ? "good" : "bad"}">${r.won ? "Won" : "Lost"}</span>
        <span class="muted">${side(r.side)}${r.end ? `, ${esc(r.end)}` : ""}</span>
        <span class="buy">${esc(BUYS[r.buy] || "")}${r.loadout != null ? ` · $${Number(r.loadout).toLocaleString()} gear` : ""}</span></div>
      <div class="rbody"><div>${r.kills} kill${r.kills === 1 ? "" : "s"}, ${r.damage} damage, ${r.survived ? `<span class="good">survived</span>` : "died"}${r.money != null ? `, $${Number(r.money).toLocaleString()} to spend` : ""}</div>
        ${badges ? `<div class="badges">${badges}</div>` : ""}
        ${!r.survived ? framesHtml(frames[r.n], `Round ${r.n + 1}`) : ""}</div></li>`;
  }).join("");
  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(res.game.name || "Counter-Strike 2")}</a>, ${esc(m.queue)}, ${new Date(m.start * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</div>
      <h1><span class="${tone}">${verdict}</span>${m.rounds_won != null ? ` ${m.rounds_won}–${m.rounds_lost}` : ""} on ${esc(m.map)}</h1>
      <div class="facts">
        ${fact(`${m.kills}/${m.deaths}/${m.assists}`, "K / D / A")}${fact(m.adr, "Damage / round")}
        ${m.hs_pct != null ? fact(`${m.hs_pct}%`, "Headshot kills") : ""}${fact(m.mvps || 0, "MVPs")}
        ${m.score != null ? fact(m.score, "Score") : ""}${fact(rounds.length, "Rounds")}${fact(`${Math.round((m.length_sec || 0) / 60)} min`, "Length")}
      </div>
    </section>
    <section class="panel chart"><div class="section-head"><h2>Economy</h2><span>Your gear and money at the start of each round</span></div><div id="econ"></div></section>
    <section class="panel"><div class="section-head"><h2>Rounds</h2><span>${rounds.filter((r) => r.won).length} won of ${rounds.length}</span></div>
      <ol class="rounds cs2-rounds">${list}</ol>
      <p class="muted" style="margin:12px 0 0;font-size:.8rem">A live-tracked match has no positions: CS2 only shares those with spectators. Download this match's demo in the game (Watch &gt; Your Matches) and the tracker adds a death map and a replay of every round.</p></section>
    ${matchCoachHtml("Reads every round of this match.")}`;
  drawEconomy(document.getElementById("econ"), rounds, [["loadout", "Your gear", SERIES[0]], ["money", "Money to spend", SERIES[1]]]);
  wireMatchCoach(gid, mid, res.coach, "The coach is going through the rounds. This can take a minute or two.");
}

MATCH_VIEWS.cs2 = viewCs2Match;
