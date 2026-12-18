"use strict";
// League of Legends' match page (match_view "league"): a map of the match you can scrub (everyone's position each
// minute, or every half second with every minion and jungle monster when a replay's movement was read; every kill
// where it happened, towers and epic monsters as they fall), what happened, gold over time, the
// lane against your opponent, your build and skill order, your deaths, what a replay you downloaded adds, and the
// scoreboard.

const LOL_SPEEDS = [15, 30, 60, 120];  // seconds of the match per second of playback
const LOL_SPEEDS_EXACT = [2, 8, 30, 60];  // the same, when the replay's movement was read
const LOL_TRAIL = 6;  // seconds of movement drawn behind each champion
const LOL_JUMP = 40;  // map steps (of 1000) between two half-second positions that only a teleport or recall covers
const lolNum = (v) => (v == null ? "–" : Number(v).toLocaleString());
const lolSigned = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toLocaleString()}`);
const LOL_OBJ = { dragon: "D", baron: "B", herald: "H", grubs: "G", atakhan: "A" };
const LOL_ROLES = { TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Mid", BOTTOM: "Bot", UTILITY: "Support" };
let lol = null;  // the map player's state while a League match is open

function lolImg(u, title, cls = "") {
  return safeUrl(u) ? `<img src="${esc(u)}" alt="${esc(title || "")}" title="${esc(title || "")}" class="${cls}" loading="lazy">` : "";
}

// Where a player is at second t. From a replay's movement when there is one (every half second, -1 while dead);
// otherwise the newest minute frame at or before t, unless they died after it (until the next frame they're unknown)
// or the live log says they were dead then. Returns {x, y, age} on the 1000-wide map, or null.
function lolAt(st, pid, t) {
  const pp = st.paths && st.paths.players[pid];
  if (pp) {
    const n = pp.length / 2, k = Math.max(0, t / st.paths.step), i = Math.min(n - 1, Math.floor(k)), f = k - i;
    if (!n || pp[2 * i] < 0) return null;
    const j = Math.min(n - 1, i + 1), ax = pp[2 * i], ay = pp[2 * i + 1], bx = pp[2 * j], by = pp[2 * j + 1];
    return bx < 0 ? { x: ax, y: ay, age: 0 } : { x: ax + (bx - ax) * f, y: ay + (by - ay) * f, age: 0 };
  }
  const frames = st.tracks.t, pos = st.tracks.players[pid] || [];
  let i = -1;
  for (let k = 0; k < frames.length && frames[k] <= t; k++) i = k;
  if (i < 0 || !pos[i]) return null;
  if (st.deaths[pid] && st.deaths[pid].some((d) => d > frames[i] && d <= t)) return null;
  if ((st.tracks.dead[pid] || []).some(([a, b]) => a <= t && t < b)) return null;
  return { x: pos[i][0] * 1000, y: pos[i][1] * 1000, age: t - frames[i] };
}

// A replay's minions and monsters (summary.py's "mobs"), unpacked into seconds and sorted by when each appears.
function lolMobs(raw) {
  return (raw || []).map((r) => {
    const ts = [], xs = [], ys = [];
    let t = r[1];
    for (let i = 3; i + 2 < r.length; i += 3) { t += r[i]; ts.push(t / 10); xs.push(r[i + 1]); ys.push(r[i + 2]); }
    return { kind: r[0], born: r[1] / 10, end: r[2] < 0 ? Infinity : (r[1] + r[2]) / 10, ts, xs, ys };
  }).filter((m) => m.ts.length).sort((a, b) => a.born - b.born);
}

// Where a minion or monster is at second t: straight between its stored points.
function lolMobAt(m, t) {
  const ts = m.ts;
  let lo = 0, hi = ts.length - 1;
  if (t <= ts[0]) return [m.xs[0], m.ys[0]];
  if (t >= ts[hi]) return [m.xs[hi], m.ys[hi]];
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (ts[mid] <= t) lo = mid; else hi = mid; }
  const f = (t - ts[lo]) / (ts[hi] - ts[lo] || 1);
  return [m.xs[lo] + (m.xs[hi] - m.xs[lo]) * f, m.ys[lo] + (m.ys[hi] - m.ys[lo]) * f];
}

// Every minion and monster alive at the current second: dots for minions, diamonds for monsters, one path per kind.
function lolMobsDraw(st) {
  const d = ["", "", "", ""];
  if (st.showMobs) {
    for (const m of st.mobs) {
      if (m.born > st.t) break;
      if (st.t >= m.end) continue;
      const [x, y] = lolMobAt(m, st.t);
      if (m.kind < 2) d[m.kind] += `M${(x - 6).toFixed(1)},${y.toFixed(1)}a6,6 0 1,0 12,0a6,6 0 1,0 -12,0`;
      else { const r = m.kind === 3 ? 15 : 9; d[m.kind] += `M${x.toFixed(1)},${(y - r).toFixed(1)}l${r},${r}l${-r},${r}l${-r},${-r}z`; }
    }
  }
  st.mobEls.forEach((el, k) => el.setAttribute("d", d[k]));
}

// The last few seconds of each champion's movement, broken where they were dead or jumped (a teleport or recall).
function lolTrails(st) {
  if (!st.paths) return "";
  const step = st.paths.step, i1 = Math.floor(st.t / step), i0 = Math.max(0, i1 - Math.round(LOL_TRAIL / step));
  let out = "";
  for (const p of st.players) {
    const pp = st.paths.players[p.pid];
    if (!pp) continue;
    let pts = [], last = null;
    const flush = () => { if (pts.length > 1) out += `<polyline class="lol-trail ${p.pid === st.me ? "me" : st.team[p.pid]}" points="${pts.join(" ")}"/>`; pts = []; };
    const add = (x, y) => {
      if (last && Math.hypot(x - last[0], y - last[1]) > LOL_JUMP) flush();
      pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
      last = [x, y];
    };
    for (let i = i0; i <= Math.min(i1, pp.length / 2 - 1); i++) {
      if (pp[2 * i] < 0) { flush(); last = null; } else add(pp[2 * i], pp[2 * i + 1]);
    }
    const now = lolAt(st, p.pid, st.t);
    if (now && pts.length) add(now.x, now.y);
    flush();
  }
  return out;
}

function lolDraw() {
  const st = lol, stage = document.getElementById("lol-stage");
  if (!st || !stage) return;
  if (st.paths) document.getElementById("lol-trails").innerHTML = lolTrails(st);
  if (st.mobs.length) lolMobsDraw(st);
  for (const p of st.players) {
    const pos = lolAt(st, p.pid, st.t);
    p.el.style.display = pos ? "" : "none";
    if (!pos) continue;
    p.el.setAttribute("transform", `translate(${pos.x.toFixed(1)} ${pos.y.toFixed(1)})`);
    p.el.setAttribute("opacity", Math.max(0.45, 1 - pos.age / 110).toFixed(2));  // older fixes fade
  }
  let marks = "";
  for (const [t, , victim, x, y] of st.tracks.kills) {  // a cross where each champion fell, fading over ten seconds
    const age = st.t - t;
    if (age < 0 || age > 10 || x == null) continue;
    const cls = victim === st.me ? "me" : st.team[victim];
    marks += `<path class="lol-x ${cls}" opacity="${(1 - age / 10).toFixed(2)}" d="M${x * 1000 - 14},${y * 1000 - 14} l28,28 m0,-28 l-28,28"/>`;
  }
  for (const o of st.epic) {  // epic monsters flash in their pit for twenty seconds
    const age = st.t - o.t;
    if (age >= 0 && age <= 20) marks += `<g class="lol-epic ${o.team || ""}" opacity="${(1 - age / 20).toFixed(2)}" transform="translate(${o.x * 1000} ${o.y * 1000})"><circle r="22"/><text y="7" text-anchor="middle">${LOL_OBJ[o.kind] || "?"}</text></g>`;
  }
  document.getElementById("lol-fallen").innerHTML = marks;
  stage.querySelectorAll(".lol-bld").forEach((b) => b.classList.toggle("gone", st.t >= Number(b.dataset.t)));
  document.getElementById("lol-clock").textContent = mmss(st.t);
  const seek = document.getElementById("lol-seek");
  if (document.activeElement !== seek || st.playing) seek.value = String(Math.floor(st.t));
}

function lolPlay(on) {
  lol.playing = on && lol.t < lol.len;
  lol.last = performance.now();
  document.getElementById("lol-play").textContent = lol.playing ? "Pause" : "Play";
}

function lolSeek(t, play) {
  lol.t = Math.min(lol.len, Math.max(0, t));
  if (play != null) lolPlay(play);
  lolDraw();
}

function lolFrame(now) {
  const st = lol;
  if (!st || st.nav !== state.nav || !document.getElementById("lol-stage")) return;  // left the page
  if (st.playing) {
    st.t = Math.min(st.len, st.t + ((now - st.last) / 1000) * st.speed);
    if (st.t >= st.len) lolPlay(false);
    lolDraw();
  }
  st.last = now;
  requestAnimationFrame(lolFrame);
}

function lolMapHtml(m, tracks) {
  if (!tracks || !(tracks.t || []).length) return `<p class="muted">The League client had no timeline for this match, so there's no map to play.</p>`;
  const len = m.length_sec || 1, x = (t) => (1000 * t / len).toFixed(1);
  const exact = !!tracks.paths, speeds = exact ? LOL_SPEEDS_EXACT : LOL_SPEEDS, mobs = (tracks.mobs || []).length > 0;
  const sb = m.scoreboard || [], me = sb.find((p) => p.me) || {};
  const teamOf = Object.fromEntries(sb.map((p) => [p.pid, p.team]));
  const ticks = (tracks.kills || []).map(([t, , victim]) => {
    const you = victim === me.pid;
    return `<rect x="${x(t)}" y="${you ? 0 : 8}" width="${you ? 3 : 2}" height="${you ? 24 : 16}" class="${you ? "you" : teamOf[victim]}"/>`;
  }).join("") + (m.objectives || []).filter((o) => o.kind !== "tower").map((o) => `<path d="M${x(o.t)},0 l5,5 l-5,5 l-5,-5 z" class="${o.team === "ally" ? "ally" : "enemy"}"/>`).join("");
  const blds = (m.objectives || []).filter((o) => (o.kind === "tower" || o.kind === "inhibitor") && o.x != null).map((o) => {
    const lost = o.team === "enemy";  // they took it: it was your team's
    const s = o.kind === "inhibitor" ? 22 : 16;
    return `<rect class="lol-bld ${lost ? "ally" : "enemy"}" data-t="${o.t}" x="${o.x * 1000 - s / 2}" y="${o.y * 1000 - s / 2}" width="${s}" height="${s}" transform="rotate(45 ${o.x * 1000} ${o.y * 1000})"><title>${esc(`${o.name}, ${lost ? "lost" : "taken"} ${mmss(o.t)}`)}</title></rect>`;
  }).join("");
  const champs = sb.map((p) => `<g class="lol-p ${p.team}${p.me ? " me" : ""}" data-pid="${p.pid}"><circle r="24"/>
      ${safeUrl(p.champion_icon) ? `<clipPath id="lol-c${p.pid}"><circle r="20"/></clipPath><image href="${esc(p.champion_icon)}" x="-20" y="-20" width="40" height="40" clip-path="url(#lol-c${p.pid})"/>` : `<text y="7" text-anchor="middle">${esc(p.champion.slice(0, 2))}</text>`}</g>`).join("");
  return `<div class="dmap-stage lol-stage" id="lol-stage"><svg viewBox="0 0 1000 1000" role="img" aria-label="Map of the match">
        ${safeUrl(m.map_icon) ? `<image href="${esc(m.map_icon)}" x="0" y="0" width="1000" height="1000"/>` : ""}
        ${blds}${mobs ? `<g id="lol-mobs">${["ally", "enemy", "monster", "epic"].map((k) => `<path class="lol-mob ${k}"/>`).join("")}</g>` : ""}<g id="lol-trails"></g><g id="lol-fallen"></g>${champs}</svg></div>
    <svg class="rp-strip" viewBox="0 0 1000 24" preserveAspectRatio="none" aria-hidden="true">${ticks}</svg>
    <input type="range" class="rp-seek" id="lol-seek" min="0" max="${len}" step="1" value="0" aria-label="Match time">
    <div class="rp-controls"><button class="chip" id="lol-play">Play</button><span class="rp-clock"><b id="lol-clock">0:00</b> / ${mmss(len)}</span>
      <div class="chips" role="group" id="lol-speed" aria-label="Playback speed">${speeds.map((s) => `<button class="chip" data-v="${s}" aria-pressed="${s === speeds[1]}">${s}x</button>`).join("")}</div>
      ${mobs ? `<button class="chip" id="lol-mobs-on" aria-pressed="true">Minions and monsters</button>` : ""}</div>
    <div class="legend"><span><i style="background:${SERIES[0]}"></i>Your team</span><span><i style="background:${SERIES[1]}"></i>Enemy team</span>
      <span><i style="background:#fff"></i>You</span><span class="muted">${exact
        ? `Champions move as your replay recorded them, with the last few seconds trailing behind. A flash, dash or teleport shows up at the champion's next move.${mobs ? " Small dots: minions, in their team's colour. Diamonds: jungle monsters (large: dragon and Baron pit). Each is shown until it dies." : ""}`
        : "Champions are drawn where Riot's timeline last placed them (once a minute; older fixes fade). Download the match's replay in the League client to see everyone move."} Crosses: kills, where they happened. Diamonds on the map: towers and inhibitors, drawn as they fall; above the slider: epic monsters.</span></div>`;
}

function lolWireMap(m, tracks) {
  lol = null;
  const stage = document.getElementById("lol-stage");
  if (!stage) return;
  const sb = m.scoreboard || [];
  const deaths = {};
  for (const [t, , victim] of tracks.kills || []) (deaths[victim] = deaths[victim] || []).push(t);
  const paths = tracks.paths && tracks.paths.step ? tracks.paths : null;
  lol = { nav: state.nav, t: 0, len: m.length_sec || 1, speed: (paths ? LOL_SPEEDS_EXACT : LOL_SPEEDS)[1], playing: false, last: performance.now(),
    tracks: { t: tracks.t || [], players: tracks.players || {}, kills: tracks.kills || [], dead: tracks.dead || {} }, paths,
    deaths, me: (sb.find((p) => p.me) || {}).pid, team: Object.fromEntries(sb.map((p) => [p.pid, p.team])),
    mobs: lolMobs(tracks.mobs), mobEls: [...stage.querySelectorAll(".lol-mob")], showMobs: true,
    epic: (m.objectives || []).filter((o) => LOL_OBJ[o.kind] && o.x != null),
    players: sb.map((p) => ({ pid: p.pid, el: stage.querySelector(`.lol-p[data-pid="${p.pid}"]`) })).filter((p) => p.el) };
  sb.forEach((p) => {
    const el = stage.querySelector(`.lol-p[data-pid="${p.pid}"]`);
    if (!el) return;
    const tip = (ev) => {
      const pos = lolAt(lol, p.pid, lol.t);
      showTip(`<b>${esc(p.champion)}${p.me ? " (you)" : ""}</b>${esc(p.name || "")}${p.name ? "<br>" : ""}${p.team === "ally" ? "Your team" : "Enemy team"}${LOL_ROLES[p.role] ? `, ${LOL_ROLES[p.role].toLowerCase()}` : ""}${pos && pos.age ? `<br><span class="muted">Here at ${mmss(lol.t - pos.age)}</span>` : ""}`, ev.clientX, ev.clientY);
    };
    el.addEventListener("pointermove", tip);
    el.addEventListener("pointerleave", hideTip);
  });
  document.getElementById("lol-play").addEventListener("click", () => { if (!lol.playing && lol.t >= lol.len) lol.t = 0; lolPlay(!lol.playing); });
  document.getElementById("lol-seek").addEventListener("input", (e) => lolSeek(Number(e.target.value)));
  const mobsOn = document.getElementById("lol-mobs-on");
  if (mobsOn) mobsOn.addEventListener("click", () => {
    lol.showMobs = !lol.showMobs;
    mobsOn.setAttribute("aria-pressed", String(lol.showMobs));
    lolDraw();
  });
  document.querySelectorAll("#lol-speed .chip").forEach((b) => b.addEventListener("click", () => {
    lol.speed = Number(b.dataset.v);
    document.querySelectorAll("#lol-speed .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  lolDraw();
  requestAnimationFrame(lolFrame);
}

function lolWireSeek() {
  document.querySelectorAll("[data-seek]").forEach((el) => {
    const go = () => {
      if (!lol) return;
      lolSeek(Number(el.dataset.seek), true);
      if (window.innerWidth < 960) document.getElementById("lol-stage").scrollIntoView({ behavior: "smooth", block: "center" });
    };
    el.addEventListener("click", go);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
}

// Fights, your deaths and kills outside them, and objectives, in match order. Each row plays that moment.
function lolEventsHtml(m) {
  const ev = [];
  (m.fights || []).forEach((f) => {
    const won = f.enemy_deaths > f.ally_deaths, lost = f.enemy_deaths < f.ally_deaths, y = f.you;
    ev.push({ t: f.t0, seek: f.t0 - 8, cls: won ? "won" : lost ? "lost" : "", head: "Team fight", res: `${f.enemy_deaths} killed, ${f.ally_deaths} lost`, tone: won ? "good" : lost ? "bad" : "",
      body: `${esc(f.where || "")}. ${y.there ? `You: ${y.kills} kill${y.kills === 1 ? "" : "s"}, ${y.assists} assist${y.assists === 1 ? "" : "s"}${y.died ? ", died" : ""}` : `<span class="muted">You weren't in it</span>`}`
        + (f.then ? `<div class="muted">Then ${f.then.team === "ally" ? "your team" : "they"} took ${esc(f.then.name)}</div>` : "") });
  });
  (m.deaths_at || []).filter((d) => d.fight == null).forEach((d) => ev.push({ t: d.t, seek: d.t - 10, cls: "lost", head: "You died", res: `to ${esc(d.by)}`, tone: "bad",
    body: `${esc(d.where || "")}${d.helpers && d.helpers.length ? `, with ${d.helpers.map(esc).join(", ")}` : ""}. ${d.allies} all${d.allies === 1 ? "y" : "ies"} in the fight`
      + (d.gold != null ? `<div class="muted">${lolNum(d.gold)} gold unspent</div>` : "") }));
  (m.kills_at || []).filter((k) => k.fight == null).forEach((k) => ev.push({ t: k.t, seek: k.t - 8, cls: "won", head: k.solo ? "Solo kill" : "Kill", res: `on ${esc(k.victim)}`, tone: "good", body: esc(k.where || "") }));
  (m.objectives || []).forEach((o) => ev.push({ t: o.t, seek: o.t - 12, cls: "", head: o.team === "ally" ? "Took" : o.team === "enemy" ? (o.kind === "tower" || o.kind === "inhibitor" ? "Lost" : "They took") : "", res: esc(o.name), tone: o.team === "ally" ? "good" : o.team === "enemy" ? "bad" : "", body: o.you ? "You helped" : "" }));
  ev.sort((a, b) => a.t - b.t);
  return ev.map((e) => `<li class="round ${e.cls}" data-seek="${Math.max(0, e.seek)}" tabindex="0" role="button">
      <div class="rhead"><span class="rnum">${mmss(e.t)}</span><span class="res">${e.head}</span><span class="${e.tone}">${e.res}</span></div>
      ${e.body ? `<div class="rbody">${e.body}</div>` : ""}</li>`).join("") || `<li class="muted" style="padding:10px">No timeline for this match.</li>`;
}

// A line chart over the match's minutes: series [[values, label, colour]], one y axis. tip(i) gives extra tooltip rows.
function lolLineChart(el, ts, series, opts = {}) {
  if (ts.length < 2) { el.innerHTML = `<p class="muted">${esc(opts.empty || "No timeline for this match.")}</p>`; return; }
  const W = Math.max(300, el.clientWidth), H = 220, L = 52, R = 10, T = 8, B = 24;
  const vals = series.flatMap(([v]) => v);
  let lo = Math.min(0, ...vals), hi = Math.max(1, ...vals);
  const span = hi - lo, step = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000].find((s) => span / s <= 6) || 100000;
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const end = ts[ts.length - 1];
  const x = (t) => L + (W - L - R) * (t / end), y = (v) => T + (H - T - B) * (1 - (v - lo) / Math.max(1, hi - lo));
  const fmt = (v) => (Math.abs(v) >= 1000 ? `${v / 1000}k` : `${v}`);
  let svg = `<g class="grid">`, axis = `<g class="axis">`;
  for (let v = lo; v <= hi; v += step) { svg += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"${v === 0 && lo < 0 ? ' class="zero"' : ""}/>`; axis += `<text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`; }
  for (let t = 0; t <= end; t += end > 1800 ? 600 : 300) axis += `<text x="${x(t)}" y="${H - 6}" text-anchor="middle">${t / 60}m</text>`;
  svg += `</g>${axis}</g>`;
  series.forEach(([v, , c]) => { svg += `<path fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round" d="${ts.map((t, i) => `${i ? "L" : "M"}${x(t)},${y(v[i])}`).join(" ")}"/>`; });
  svg += `<line class="lol-cross" id="${el.id}-cross" x1="0" x2="0" y1="${T}" y2="${H - B}" style="display:none"/>`;
  ts.forEach((t, i) => {
    const w = (W - L - R) / Math.max(1, ts.length - 1);
    svg += `<rect class="hit" data-i="${i}" x="${x(t) - w / 2}" y="${T}" width="${w}" height="${H - T - B}"/>`;
  });
  el.innerHTML = `<div class="legend">${series.map(([, l, c]) => `<span><i style="background:${c}"></i>${esc(l)}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.label || "")}">${svg}</svg>`;
  const cross = document.getElementById(`${el.id}-cross`);
  el.querySelectorAll(".hit").forEach((h) => {
    const i = Number(h.dataset.i);
    const tip = (ev) => {
      cross.style.display = "";
      cross.setAttribute("x1", x(ts[i])); cross.setAttribute("x2", x(ts[i]));
      showTip(`<b>${mmss(ts[i])}</b>${series.map(([v, l, c]) => `<div class="row"><span><i style="background:${c}"></i>${esc(l)}</span><span>${lolNum(v[i])}</span></div>`).join("")}${opts.tip ? opts.tip(i) : ""}`, ev.clientX, ev.clientY);
    };
    h.addEventListener("pointermove", tip);
    h.addEventListener("pointerdown", tip);
    h.addEventListener("pointerleave", () => { cross.style.display = "none"; hideTip(); });
  });
}

function lolCharts(m) {
  const tl = m.timeline || {}, ts = tl.t || [], opp = m.opponent;
  const row = (l, v, tone) => `<div class="row"><span>${esc(l)}</span><span class="${tone || ""}">${v}</span></div>`;
  lolLineChart(document.getElementById("lol-gold"), ts, [[tl.ally || [], "Your team", SERIES[0]], [tl.enemy || [], "Enemy team", SERIES[1]]], {
    label: "Each team's total gold over the match",
    tip: (i) => { const lead = tl.ally[i] - tl.enemy[i]; return row("Lead", lolSigned(lead), lead >= 0 ? "good" : "bad") + row("You", `${lolNum(tl.gold[i])} gold, ${tl.cs[i]} CS, level ${tl.level[i] ?? "?"}`); } });
  const lane = document.getElementById("lol-lane");
  if (!lane) return;
  lolLineChart(lane, ts, [[tl.gold || [], "You", "#ffffff"], [tl.opp_gold || [], opp ? opp.champion : "Opponent", SERIES[1]]], {
    label: "Your gold and your lane opponent's over the match",
    tip: (i) => row("CS", `${tl.cs[i]} vs ${tl.opp_cs[i]}`, tl.cs[i] >= tl.opp_cs[i] ? "good" : "bad") + row("XP", `${lolNum(tl.xp[i])} vs ${lolNum(tl.opp_xp[i])}`, tl.xp[i] >= tl.opp_xp[i] ? "good" : "bad") });
}

function lolLaneTable(m) {
  const at = m.at || {}, mins = ["5", "10", "15", "20"].filter((k) => at[k]);
  if (!mins.length || !m.opponent) return "";
  const cell = (v, d) => `${lolNum(v)} <span class="${d > 0 ? "good" : d < 0 ? "bad" : "muted"}">${lolSigned(d)}</span>`;
  return `<div class="table-wrap"><table><thead><tr><th>At</th><th>CS</th><th>Gold</th><th>XP</th><th>Level</th><th>Team gold</th></tr></thead><tbody>
    ${mins.map((k) => { const a = at[k]; return `<tr><td>${k} min</td><td>${cell(a.cs, a.csd)}</td><td>${cell(a.gold, a.gd)}</td><td>${cell(a.xp, a.xpd)}</td><td>${a.level ?? "–"}</td><td><span class="${a.team_gd > 0 ? "good" : a.team_gd < 0 ? "bad" : ""}">${lolSigned(a.team_gd)}</span></td></tr>`; }).join("")}</tbody></table></div>
    <p class="note">Yours, with the difference to ${esc(m.opponent.champion)} (the enemy ${esc((m.role_name || "").toLowerCase())}) beside it.</p>`;
}

// Purchases grouped into shopping trips (buys within 40 s of each other).
function lolTrips(build) {
  const trips = [];
  for (const b of build || []) {
    const last = trips[trips.length - 1];
    if (last && b.t - last.t <= 40) last.items.push(b); else trips.push({ t: b.t, items: [b] });
  }
  return trips.map((tr) => `<li><time>${mmss(tr.t)}</time><span class="lol-items">${tr.items.map((b) =>
    `<span class="lol-it ${esc(b.kind)}${b.sold ? " sold" : ""}" title="${esc(`${b.name}, ${lolNum(b.gold)} gold${b.sold ? `, sold ${mmss(b.sold)}` : ""}`)}">${lolImg(b.icon, b.name)}</span>`).join("")}</span></li>`).join("");
}

// Anyone else's purchases, picked from the other nine (your lane opponent first). Older matches only kept your lane
// opponent's.
const lolIsOpp = (m, p) => !!m.opponent && p.team === "enemy" && p.champion === m.opponent.champion && p.name === m.opponent.name;
function lolOthersHtml(m) {
  const others = (m.scoreboard || []).filter((p) => !p.me && (p.build || []).length);
  if (!others.length) {
    return m.opponent && (m.opp_build || []).length
      ? `<h3>${esc(m.opponent.champion)}'s purchases (your lane opponent)</h3><ol class="lol-build">${lolTrips(m.opp_build)}</ol>` : "";
  }
  const first = others.find((p) => lolIsOpp(m, p)) || others.find((p) => p.team === "enemy") || others[0];
  const chip = (p) => `<button class="chip lol-pick" type="button" data-pid="${p.pid}" aria-pressed="${p === first}" title="${esc(p.name || p.champion)}">
      ${lolImg(p.champion_icon, "")}${esc(p.champion)}${lolIsOpp(m, p) ? `<span class="muted">Opp.</span>` : ""}</button>`;
  const group = (team, label) => { const ps = others.filter((p) => p.team === team); return ps.length ? `<div class="lol-picks-row"><span class="label">${label}</span><div class="chips">${ps.map(chip).join("")}</div></div>` : ""; };
  return `<h3>Everyone else's purchases</h3>
    <div class="lol-picks" role="group" aria-label="Whose purchases to show">${group("ally", "Your team")}${group("enemy", "Enemy team")}</div>
    <ol class="lol-build" id="lol-other-build" aria-live="polite">${lolTrips(first.build)}</ol>`;
}

function lolWirePicks(m) {
  const box = document.getElementById("lol-other-build");
  if (!box) return;
  document.querySelectorAll(".lol-pick").forEach((b) => b.addEventListener("click", () => {
    const p = (m.scoreboard || []).find((x) => String(x.pid) === b.dataset.pid);
    if (!p) return;
    document.querySelectorAll(".lol-pick").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    box.innerHTML = lolTrips(p.build);
  }));
}

// Your purchases and anyone else's, then the skill order grid.
function lolBuildHtml(m) {
  const buys = lolTrips(m.build);
  const oppBuys = lolOthersHtml(m);
  const skills = m.skills || [];
  const grid = skills.length ? `<table class="lol-skills"><tbody>${["Q", "W", "E", "R"].map((k) => `<tr><th>${k}</th>${Array.from({ length: 18 }, (_, i) => {
    const s = skills[i];
    return `<td class="${s && s.key === k ? "on" : ""}" title="${s && s.key === k ? `Level ${i + 1}, ${mmss(s.t)}` : ""}">${s && s.key === k ? i + 1 : ""}</td>`;
  }).join("")}</tr>`).join("")}</tbody></table>` : "";
  const final = (m.items || []).map((i) => lolImg(i.icon, i.name)).join("") + (m.trinket ? lolImg(m.trinket.icon, m.trinket.name, "trinket") : "");
  const runes = [m.keystone, m.secondary].filter(Boolean).map((r) => lolImg(r.icon, r.name)).join("") + (m.spells || []).map((s) => lolImg(s.icon, s.name)).join("");
  return `<div class="lol-final"><div><h3>Final items</h3><span class="lol-items big">${final || `<span class="muted">None</span>`}</span></div>
      <div><h3>Runes and spells</h3><span class="lol-items big">${runes}</span><div class="muted lol-runes">${esc((m.runes || []).join(", "))}</div></div></div>
    ${buys ? `<h3>Purchases</h3><ol class="lol-build">${buys}</ol>` : ""}
    ${oppBuys}
    ${grid ? `<h3>Skill order</h3><div class="table-wrap" style="margin-top:0">${grid}</div>` : ""}
    ${!buys || !grid ? `<p class="note">${buys ? "" : "Purchases come from the tracker's live log when it runs during the match, or from the replay once you download it. "}${grid ? "" : "The skill order is only recorded for matches played while the tracker runs on your PC. "}The League client's match history leaves ${!buys && !grid ? "both" : "it"} out.</p>` : ""}`;
}

// What a replay you downloaded adds: your end-of-game extras, the level race against your opponent, ability casts,
// pings, and everyone's level 6, time dead, control wards, invades and plates.
function lolReplayHtml(m) {
  const rp = m.replay, y = rp.you || {}, c = y.casts || {}, opp = m.opponent;
  const tile = (label, value, s) => `<div class="tile"><span class="label">${esc(label)}</span><span class="value">${value}</span>${s ? `<span class="s">${s}</span>` : ""}</div>`;
  const tiles = [
    tile("Control wards placed", lolNum(y.control_wards), m.control_wards != null ? `${lolNum(m.control_wards)} bought` : ""),
    tile("Enemy jungle monsters", lolNum(y.enemy_jungle), `${lolNum(y.own_jungle)} in your own jungle`),
    tile("Turret plates", lolNum(y.plates)),
    tile("Time dead", mmss(y.time_dead || 0), m.length_sec ? `${Math.round((100 * (y.time_dead || 0)) / m.length_sec)}% of the match` : ""),
    tile("Damage to epic monsters", lolNum(y.epic_damage), y.stolen ? `${y.stolen} stolen` : ""),
    (y.shielded || y.healed_allies) ? tile("Shields and heals on allies", lolNum((y.shielded || 0) + (y.healed_allies || 0)), `${lolNum(y.shielded)} shielded, ${lolNum(y.healed_allies)} healed`) : "",
    tile("Items bought", lolNum(y.items_bought), `${lolNum(y.consumables)} consumables`),
    y.disconnected ? tile("Disconnected", mmss(y.disconnected)) : "",
  ].join("");
  const sp = m.spells || [];
  const casts = [["Q", "Q"], ["W", "W"], ["E", "E"], ["R", "R"], ["D", (sp[0] || {}).name || "D"], ["F", (sp[1] || {}).name || "F"]]
    .map(([k, l]) => `<tr><th>${esc(l)}</th><td>${lolNum(c[k])}</td><td class="muted">${m.length_sec && c[k] ? `${(c[k] / (m.length_sec / 60)).toFixed(1)} / min` : ""}</td></tr>`).join("");
  const pings = Object.entries(y.pings || {}).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `<span class="chip">${esc(k.replace(/_/g, " ").replace(/^./, (s) => s.toUpperCase()))}<span class="muted">${v}</span></span>`).join("");
  const diff = (r) => (r.you == null || r.opp == null ? "" : r.opp - r.you);
  const race = (rp.level_race || []).map((r) => { const d = diff(r); return `<tr><td>Level ${r.level}</td><td>${r.you != null ? mmss(r.you) : "–"}</td>${opp ? `<td>${r.opp != null ? mmss(r.opp) : "–"}</td>
      <td>${d === "" ? "–" : `<span class="${d > 0 ? "good" : d < 0 ? "bad" : "muted"}">${d === 0 ? "same time" : `${mmss(Math.abs(d))} ${d > 0 ? "earlier" : "later"}`}</span>`}</td>` : ""}</tr>`; }).join("");
  const rows = (rp.players || []).map((p) => { const s = (m.scoreboard || []).find((x) => x.pid === p.pid) || {}; return `<tr class="${s.me ? "me" : ""}">
      <td><span class="ic">${lolImg(s.champion_icon, p.champion)}${esc(p.champion)}${s.me ? ` <span class="badge">You</span>` : ""}</span></td><td>${esc(LOL_ROLES[s.role] || "")}</td>
      <td>${p.lv6 != null ? mmss(p.lv6) : "–"}</td><td>${p.time_dead != null ? mmss(p.time_dead) : "–"}</td><td>${p.longest_death != null ? `${Math.round(p.longest_death)} s` : "–"}</td>
      <td>${lolNum(p.control_wards)}</td><td>${lolNum(p.enemy_jungle)}</td><td>${lolNum(p.plates)}</td><td>${lolNum(p.epic_damage)}</td><td>${lolNum(p.pings)}</td></tr>`; });
  const ally = (rp.players || []).filter((p) => p.team === "ally").length;
  const head = `<tr><th>Player</th><th>Role</th><th>Level 6</th><th>Time dead</th><th>Longest death</th><th>Control wards</th><th>Enemy jungle</th><th>Plates</th><th>Epic monster dmg</th><th title="From the ping wheel">Pings</th></tr>`;
  const checked = Object.values(rp.checked || {});
  return `<div class="tiles">${tiles}</div>
    <div class="lol-rp">
      ${race ? `<div><h3>Level race${opp ? ` against ${esc(opp.champion)}` : ""}</h3><div class="table-wrap" style="margin-top:0"><table><thead><tr><th></th><th>You</th>${opp ? `<th>${esc(opp.champion)}</th><th>You were</th>` : ""}</tr></thead><tbody>${race}</tbody></table></div></div>` : ""}
      <div><h3>Ability casts</h3><div class="table-wrap" style="margin-top:0"><table class="lol-casts"><tbody>${casts}</tbody></table></div></div>
      <div><h3>Pings</h3>${pings ? `<div class="chips">${pings}</div>` : `<p class="muted">None from the ping wheel.</p>`}</div>
    </div>
    ${rows.length ? `<h3>Everyone</h3><div class="table-wrap" style="margin-top:0"><table class="lol-rp-all"><thead>${head}</thead>
      <tbody>${rows.slice(0, ally).join("")}</tbody><tbody class="enemy">${rows.slice(ally).join("")}</tbody></table></div>` : ""}
    <p class="note">From ${esc(rp.file || "your replay")} (patch ${esc(rp.patch || "?")}).${rp.riot_roles ? " Roles are Riot's own." : ""} The replay's game data is scrambled differently every patch: the tracker reads the end-of-game stats, the timing of its packets${rp.movement ? " and everyone's movement, unscrambled from the replay itself," : ""} and keeps only what agrees with Riot's timeline.${checked.length ? ` Checks: ${esc(checked.join("; "))}.` : ""}</p>`;
}

function lolScoreboardHtml(m) {
  const sb = m.scoreboard || [];
  const table = (rows, title, extra) => `<div class="table-wrap"><h3>${title} ${extra || ""}</h3><table class="scoreboard lol-sb"><thead><tr>
      <th>Player</th>${m.placement ? "<th>Place</th>" : "<th>Role</th>"}<th>K</th><th>D</th><th>A</th><th>CS</th><th>Gold</th><th>Damage</th><th>Taken</th><th>Vision</th><th>KP</th><th>Items</th></tr></thead>
    <tbody>${rows.map((p) => `<tr class="${p.me ? "me" : ""}">
      <td><span class="ic">${lolImg(p.champion_icon, p.champion)}<span class="lol-who"><span>${esc(p.champion)}${p.me ? ` <span class="badge">You</span>` : ""}</span><span class="muted">${esc(p.name || "")}</span></span>
        <span class="lol-mini">${(p.spells || []).map((s) => lolImg(s.icon, s.name)).join("")}${p.keystone ? lolImg(p.keystone.icon, p.keystone.name) : ""}</span></span></td>
      <td>${m.placement ? `#${p.placement ?? "?"}` : esc(LOL_ROLES[p.role] || "")}</td>
      <td>${p.kills}</td><td>${p.deaths}</td><td>${p.assists}</td><td>${p.cs}</td><td>${lolNum(p.gold)}</td>
      <td>${lolNum(p.damage)}${p.dmg_share != null ? ` <span class="muted">${p.dmg_share}%</span>` : ""}</td><td>${lolNum(p.taken)}</td><td>${p.vision}</td><td>${p.kp != null ? `${p.kp}%` : "–"}</td>
      <td><span class="lol-items">${(p.items || []).map((i) => lolImg(i.icon, i.name)).join("")}${p.trinket ? lolImg(p.trinket.icon, p.trinket.name, "trinket") : ""}</span></td></tr>`).join("")}</tbody></table></div>`;
  if (m.placement) {  // Arena: every duo in finishing order
    return table([...sb].sort((a, b) => (a.placement || 9) - (b.placement || 9)), "All duos");
  }
  const t = m.teams || {};
  const sum = (side) => { const x = t[side] || {}; return `<span class="muted">${lolNum(x.gold)} gold, ${x.towers ?? 0} towers, ${x.dragons ?? 0} dragons, ${x.grubs ?? 0} grubs, ${x.barons ?? 0} barons</span>`; };
  const bans = (side) => ((t[side] || {}).bans || []).map((b) => lolImg(b.icon, `Banned: ${b.champion}`, "ban")).join("");
  return table(sb.filter((p) => p.team === "ally"), `Your team${m.side ? ` (${esc(m.side)})` : ""}`, sum("ally") + `<span class="lol-bans">${bans("ally")}</span>`)
    + table(sb.filter((p) => p.team === "enemy"), "Enemy team", sum("enemy") + `<span class="lol-bans">${bans("enemy")}</span>`);
}

function viewLeagueMatch(res, mid) {
  const m = res.match.data, gid = res.game.id, tracks = (res.extra || {}).tracks;
  if ((m.v || 0) < 2) {
    $app.innerHTML = `<p class="empty">This match was stored before the tracker read League matches in full. It's fetched again on the next sync while it's still in the League client's history. <a href="${gameHref(gid)}">Back to the game</a></p>`;
    return;
  }
  const tone = m.remake ? "" : m.won ? "good" : "bad";
  const fact = (v, l, tone) => `<div><b class="${tone || ""}">${v}</b><span>${l}</span></div>`;
  const opp = m.opponent;
  const result = m.remake ? "Remake" : m.placement ? `#${m.placement} of ${m.players || 8}` : m.won ? "Victory" : "Defeat";
  const deaths = (m.deaths_at || []).map((d) => `<tr class="rowlink" data-seek="${Math.max(0, d.t - 10)}" tabindex="0" title="Play this on the map"><td>${mmss(d.t)}</td>
      <td><span class="ic">${lolImg(d.by_icon, d.by)}${esc(d.by)}</span>${d.helpers && d.helpers.length ? ` <span class="muted">with ${d.helpers.map(esc).join(", ")}</span>` : ""}</td><td>${esc(d.where || "")}</td>
      <td><span class="${d.enemies >= d.allies + 3 ? "bad" : ""}">${d.allies + 1} v ${d.enemies}</span></td><td>${d.fight != null ? `Fight at ${mmss(m.fights[d.fight].t0)}` : `<span class="muted">No</span>`}</td>
      <td>${d.level ?? "–"}</td><td>${d.gold != null ? `<span class="${d.gold >= 1500 ? "bad" : ""}">${lolNum(d.gold)}</span>` : "–"}</td><td>${d.dead != null ? `${d.dead} s` : "–"}</td></tr>`).join("");
  const live = m.live;
  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(res.game.name || "League of Legends")}</a>, ${esc(m.queue || "")}, ${new Date(m.start * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}${m.patch ? `, patch ${esc(m.patch)}` : ""}</div>
      <h1 class="with-icon">${lolImg(m.champion_icon, m.champion)}<span><span class="${tone}">${result}</span> as ${esc(m.champion)}${m.role_name ? ` <span class="muted">${esc(m.role_name)}</span>` : ""}</span></h1>
      <div class="facts">
        ${fact(`${m.kills}/${m.deaths}/${m.assists}`, `K / D / A${m.kp != null ? `, ${m.kp}% KP` : ""}`)}${fact(`${m.cs}`, `CS, ${m.cs_min} / min`)}
        ${fact(lolNum(m.gold), `Gold, ${lolNum(m.gpm)} / min`)}${fact(lolNum(m.damage), `Damage${m.dmg_share != null ? `, ${m.dmg_share}% of team` : ""}`)}
        ${fact(m.vision, `Vision, ${m.wards} wards`)}${fact(mmss(m.length_sec), "Length")}
        ${opp ? fact(`<span class="ic">${lolImg(opp.icon, opp.champion)}${esc(opp.champion)}</span>`, "Lane opponent") : ""}
        ${typeof m.lp_change === "number" ? fact(lolSigned(m.lp_change), "LP", m.lp_change >= 0 ? "good" : "bad") : ""}
        ${live ? fact(mmss(live.banked_sec), "Alive on 1,500+ gold") : ""}
      </div>
    </section>
    <section class="match-grid">
      <div class="panel"><div class="section-head"><h2>Map</h2><span class="sub">${tracks && tracks.paths ? "Everyone's movement from your replay" : "Kills, towers and monsters as they happen"}</span></div>${lolMapHtml(m, tracks)}</div>
      <div class="panel"><div class="section-head"><h2>What happened</h2><span class="sub">Select one to play it</span></div>
        <ol class="rounds dl-events">${lolEventsHtml(m)}</ol></div>
    </section>
    <section class="panel chart"><div class="section-head"><h2>Gold</h2><span>Each team's total, every minute</span></div><div id="lol-gold"></div></section>
    ${opp && (m.timeline || {}).opp_gold ? `<section class="panel chart"><div class="section-head"><h2>Your lane</h2><span>You against ${esc(opp.champion)}</span></div><div id="lol-lane"></div>${lolLaneTable(m)}</section>` : ""}
    <section class="panel"><div class="section-head"><h2>Your build</h2><span>${(m.build || []).length ? `In the order you bought it${m.build_from === "replay" ? ", from the replay" : ""}` : "What you finished with"}</span></div>${lolBuildHtml(m)}</section>
    ${deaths ? `<section class="panel"><div class="section-head"><h2>Your deaths</h2><span>${m.deaths_at.length} in ${mmss(m.length_sec)}</span></div>
      <div class="table-wrap" style="margin-top:0"><table><thead><tr><th>Time</th><th>Killed by</th><th>Where</th><th>You and allies v enemies</th><th>Team fight</th><th>Level</th><th>Gold unspent</th><th>Dead for</th></tr></thead><tbody>${deaths}</tbody></table></div>
      <p class="note">Enemies are the killer and everyone credited with an assist; allies are your teammates who killed, died or assisted close by within 15 seconds.${live ? " Gold and time dead come from the game's live feed." : m.replay ? " Time dead comes from your replay; gold unspent is recorded for matches played while the tracker runs." : " Gold unspent and time dead are recorded for matches played while the tracker runs, or come from a replay you download in the League client."}</p></section>` : ""}
    ${m.replay ? `<section class="panel"><div class="section-head"><h2>From your replay</h2><span>What the League client's match history leaves out</span></div>${lolReplayHtml(m)}</section>` : ""}
    <section class="panel"><div class="section-head"><h2>Scoreboard</h2></div>${lolScoreboardHtml(m)}</section>
    ${matchCoachHtml("Reads the whole match: gold and CS against your opponent each minute, every death and fight, objectives, your build and the scoreboard.")}`;
  setBg(document.getElementById("banner"), safeUrl(m.champion_icon) ? `https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${encodeURIComponent((m.champion_icon.match(/champion\/([A-Za-z0-9]+)\.png$/) || [])[1] || "")}_0.jpg` : null);
  if (tracks) lolWireMap(m, tracks);
  lolWireSeek();
  lolWirePicks(m);
  lolCharts(m);
  wireMatchCoach(gid, mid, res.coach, "The coach is going through the match. This can take a minute or two.");
}

MATCH_VIEWS.league = viewLeagueMatch;
