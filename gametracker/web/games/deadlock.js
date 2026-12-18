"use strict";
// Deadlock's match page (match_view "deadlock"): a top-down replay of the match drawn from everyone's recorded
// movement, the soul graph, your build, every death, the scoreboard and what the replay file added.

const DL_SPEEDS = [15, 30, 60, 120];  // seconds of the match per second of playback
const dlNum = (v) => Number(v || 0).toLocaleString();
let dl = null;  // the replay player's state while a Deadlock match is open

function dlDecode(tracks) {
  const out = {};
  for (const [slot, b64] of Object.entries((tracks || {}).players || {})) {
    const bin = atob(b64), buf = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    out[slot] = new DataView(buf.buffer);
  }
  return out;
}

// One player at second t: {x, y} on the 1000-wide map and hp 0..100, or null while dead.
function dlAt(view, step, t) {
  const n = Math.floor(view.byteLength / 5), f = t / step, i = Math.min(n - 1, Math.max(0, Math.floor(f)));
  const s = (k) => ({ x: view.getUint16(k * 5, true) / 65.535, y: view.getUint16(k * 5 + 2, true) / 65.535, hp: view.getUint8(k * 5 + 4) });
  const a = s(i);
  if (!a.hp) return null;
  if (i + 1 >= n) return a;
  const b = s(i + 1), w = f - i;
  if (!b.hp || Math.hypot(b.x - a.x, b.y - a.y) > 150) return a;  // died or teleported: don't glide across the map
  return { x: a.x + (b.x - a.x) * w, y: a.y + (b.y - a.y) * w, hp: a.hp + (b.hp - a.hp) * w };
}

function dlDraw() {
  const st = dl, stage = document.getElementById("dl-stage");
  if (!st || !stage) return;
  for (const p of st.players) {
    const pos = st.views[p.slot] ? dlAt(st.views[p.slot], st.step, st.t) : null;
    p.el.style.display = pos ? "" : "none";
    if (!pos) continue;
    p.el.setAttribute("transform", `translate(${pos.x.toFixed(1)} ${pos.y.toFixed(1)})`);
    p.hp.setAttribute("width", (0.44 * pos.hp).toFixed(1));
  }
  let marks = "";
  for (const [t, , victim] of st.kills) {  // a cross where each hero fell, fading over eight seconds
    const age = st.t - t;
    if (age < 0 || age > 8 || !st.views[victim]) continue;
    const pos = dlAt(st.views[victim], st.step, Math.max(0, t - st.step));
    if (pos) marks += `<path class="dl-x ${st.team[victim]}" opacity="${(1 - age / 8).toFixed(2)}" d="M${pos.x - 16},${pos.y - 16} l32,32 m0,-32 l-32,32"/>`;
  }
  document.getElementById("dl-fallen").innerHTML = marks;
  stage.querySelectorAll(".dl-obj").forEach((o) => o.classList.toggle("gone", st.t >= Number(o.dataset.t)));
  document.getElementById("dl-clock").textContent = mmss(st.t);
  const seek = document.getElementById("dl-seek");
  if (document.activeElement !== seek || st.playing) seek.value = String(Math.floor(st.t));
}

function dlPlay(on) {
  dl.playing = on && dl.t < dl.len;
  dl.last = performance.now();
  document.getElementById("dl-play").textContent = dl.playing ? "Pause" : "Play";
}

function dlSeek(t, play) {
  dl.t = Math.min(dl.len, Math.max(0, t));
  if (play != null) dlPlay(play);
  dlDraw();
}

function dlFrame(now) {
  const st = dl;
  if (!st || st.nav !== state.nav || !document.getElementById("dl-stage")) return;  // left the page
  if (st.playing) {
    st.t = Math.min(st.len, st.t + ((now - st.last) / 1000) * st.speed);
    if (st.t >= st.len) dlPlay(false);
    dlDraw();
  }
  st.last = now;
  requestAnimationFrame(dlFrame);
}

function dlPlayerHtml(m, tracks) {
  if (!tracks) return `<p class="muted">Movement isn't stored for this match, so there's no replay to play.</p>`;
  const len = m.length_sec || 1, x = (t) => (1000 * t / len).toFixed(1);
  const teamOf = Object.fromEntries(m.scoreboard.map((p) => [p.slot, p.team]));
  const me = m.scoreboard.find((p) => p.me);
  const ticks = (tracks.kills || []).map(([t, , victim]) =>
    `<rect x="${x(t)}" y="${victim === me.slot ? 0 : 8}" width="${victim === me.slot ? 3 : 2}" height="${victim === me.slot ? 24 : 16}" class="${victim === me.slot ? "you" : teamOf[victim]}"/>`).join("")
    + (m.objectives || []).map((o) => `<path d="M${x(o.t)},0 l5,5 l-5,5 l-5,-5 z" class="${o.lost ? "ally" : "enemy"}"/>`).join("");
  const objs = (m.objectives || []).filter((o) => o.x != null).map((o) =>
    `<rect class="dl-obj ${o.lost ? "ally" : "enemy"}" data-t="${o.t}" x="${o.x * 1000 - 13}" y="${o.y * 1000 - 13}" width="26" height="26"><title>${esc(`${o.lane ? `${o.lane} ` : ""}${o.name}, destroyed ${mmss(o.t)}`)}</title></rect>`).join("");
  const heroes = m.scoreboard.map((p) => `<g class="dl-p ${p.team}${p.me ? " me" : ""}" data-slot="${p.slot}"><circle r="25"/>
      ${safeUrl(p.mm_icon) ? `<image href="${esc(p.mm_icon)}" x="-21" y="-21" width="42" height="42"/>` : `<text y="7" text-anchor="middle">${esc(p.hero.slice(0, 2))}</text>`}
      <rect class="hp-bg" x="-22" y="29" width="44" height="6"/><rect class="hp" x="-22" y="29" width="44" height="6"/></g>`).join("");
  return `<div class="dmap-stage dl-stage" id="dl-stage"><svg viewBox="0 0 1000 1000" role="img" aria-label="Top-down replay of the match">
        ${safeUrl(m.map_icon) ? `<image href="${esc(m.map_icon)}" x="0" y="0" width="1000" height="1000"/>` : ""}
        ${objs}<g id="dl-fallen"></g>${heroes}</svg></div>
    <svg class="rp-strip" viewBox="0 0 1000 24" preserveAspectRatio="none" aria-hidden="true">${ticks}</svg>
    <input type="range" class="rp-seek" id="dl-seek" min="0" max="${len}" step="1" value="0" aria-label="Match time">
    <div class="rp-controls"><button class="chip" id="dl-play">Play</button><span class="rp-clock"><b id="dl-clock">0:00</b> / ${mmss(len)}</span>
      <div class="chips" role="group" id="dl-speed" aria-label="Playback speed">${DL_SPEEDS.map((s) => `<button class="chip" data-v="${s}" aria-pressed="${s === 30}">${s}x</button>`).join("")}</div></div>
    <div class="legend"><span><i style="background:${SERIES[0]}"></i>Your team</span><span><i style="background:${SERIES[1]}"></i>Enemy team</span>
      <span><i style="background:#fff"></i>You</span><span class="muted">Bars above the slider: deaths. Diamonds and squares: objectives.</span></div>`;
}

function dlWirePlayer(m, tracks) {
  dl = null;
  if (!tracks || !document.getElementById("dl-stage")) return;
  const stage = document.getElementById("dl-stage");
  dl = { nav: state.nav, t: 0, len: m.length_sec || 1, step: tracks.step || 2, speed: 30, playing: false, last: performance.now(),
    views: dlDecode(tracks), kills: tracks.kills || [], team: Object.fromEntries(m.scoreboard.map((p) => [p.slot, p.team])),
    players: m.scoreboard.map((p) => { const el = stage.querySelector(`.dl-p[data-slot="${p.slot}"]`); return { slot: p.slot, el, hp: el.querySelector(".hp") }; }) };
  m.scoreboard.forEach((p) => {
    const el = stage.querySelector(`.dl-p[data-slot="${p.slot}"]`);
    const tip = (ev) => showTip(`<b>${esc(p.hero)}${p.me ? " (you)" : ""}</b>${esc(p.name || "")}${p.name ? "<br>" : ""}${p.team === "ally" ? "Your team" : "Enemy team"}`, ev.clientX, ev.clientY);
    el.addEventListener("pointermove", tip);
    el.addEventListener("pointerleave", hideTip);
  });
  document.getElementById("dl-play").addEventListener("click", () => { if (!dl.playing && dl.t >= dl.len) dl.t = 0; dlPlay(!dl.playing); });
  document.getElementById("dl-seek").addEventListener("input", (e) => dlSeek(Number(e.target.value)));
  document.querySelectorAll("#dl-speed .chip").forEach((b) => b.addEventListener("click", () => {
    dl.speed = Number(b.dataset.v);
    document.querySelectorAll("#dl-speed .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  document.querySelectorAll("[data-seek]").forEach((el) => {
    const go = () => { dlSeek(Number(el.dataset.seek), true); if (window.innerWidth < 960) stage.scrollIntoView({ behavior: "smooth", block: "center" }); };
    el.addEventListener("click", go);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
  dlDraw();
  requestAnimationFrame(dlFrame);
}

// Fights, your deaths and kills outside them, objectives and Mid Boss, in match order. Each row jumps the replay there.
function dlEventsHtml(m) {
  const rep = m.replay || {}, ev = [];
  (m.fights || []).forEach((f, i) => {
    const r = (rep.fights || {})[i], won = f.enemy_deaths > f.ally_deaths, y = f.you;
    ev.push({ t: f.t0, seek: f.t0 - 8, cls: won ? "won" : f.enemy_deaths < f.ally_deaths ? "lost" : "", head: `Team fight`, res: `${f.enemy_deaths} killed, ${f.ally_deaths} lost`, tone: won ? "good" : f.enemy_deaths < f.ally_deaths ? "bad" : "",
      body: `${esc(f.where)}. ${y.there ? `You: ${y.kills} kill${y.kills === 1 ? "" : "s"}${y.died ? ", died" : ""}` : `<span class="muted">You weren't there</span>`}`
        + (r ? `<div class="muted">Hero damage ${dlNum(r.ally_damage)} vs ${dlNum(r.enemy_damage)}${y.there ? `; you dealt ${dlNum(r.dealt)}, took ${dlNum(r.taken)}` : ""}${r.casts.length ? `; used ${r.casts.map((c) => `${esc(c.name)}${c.n > 1 ? ` x${c.n}` : ""}`).join(", ")}` : ""}</div>` : "") });
  });
  (m.deaths_at || []).filter((d) => d.fight == null).forEach((d) => {
    const r = (rep.deaths || {})[d.t];
    ev.push({ t: d.t, seek: d.t - 10, cls: "lost", head: "You died", res: `to ${esc(d.by)}`, tone: "bad",
      body: `${esc(d.where)}. ${d.allies} all${d.allies === 1 ? "y" : "ies"} and ${d.enemies} enem${d.enemies === 1 ? "y" : "ies"} nearby`
        + (r ? `<div class="muted">Last 10 s: ${r.taken.length ? r.taken.map((x) => `${dlNum(x.damage)} from ${esc(x.hero)}`).join(", ") : "no hero damage"}; ${r.casts.length ? `you used ${r.casts.map((c) => esc(c.name)).join(", ")}` : "you used nothing"}</div>` : "") });
  });
  (m.kills_at || []).filter((k) => k.fight == null).forEach((k) => ev.push({ t: k.t, seek: k.t - 8, cls: "won", head: "Kill", res: `on ${esc(k.victim)}`, tone: "good", body: esc(k.where) }));
  (m.objectives || []).forEach((o) => ev.push({ t: o.t, seek: o.t - 10, cls: "", head: o.lost ? "Lost" : "Took", res: esc(`${o.lane ? `${o.lane} ` : ""}${o.name}`), tone: o.lost ? "bad" : "good", body: "" }));
  (m.mid_boss || []).forEach((b) => ev.push({ t: b.t, seek: b.t - 15, cls: "", head: "Mid Boss", res: b.yours ? "your team" : "enemy team", tone: b.yours ? "good" : "bad", body: "" }));
  ev.sort((a, b) => a.t - b.t);
  return ev.map((e) => `<li class="round ${e.cls}" data-seek="${Math.max(0, e.seek)}" tabindex="0" role="button">
      <div class="rhead"><span class="rnum">${mmss(e.t)}</span><span class="res">${e.head}</span><span class="${e.tone}">${e.res}</span></div>
      ${e.body ? `<div class="rbody">${e.body}</div>` : ""}</li>`).join("");
}

function dlSoulChart(el, m) {
  const tl = m.timeline || {}, ts = tl.t || [];
  if (ts.length < 2) { el.innerHTML = `<p class="muted">No soul history for this match.</p>`; return; }
  const series = [["ally", "Your team", SERIES[0]], ["enemy", "Enemy team", SERIES[1]]];
  const W = Math.max(300, el.clientWidth), H = 220, L = 46, R = 10, T = 8, B = 24;
  const top = Math.max(1000, ...series.flatMap(([k]) => tl[k])), end = ts[ts.length - 1];
  const x = (t) => L + (W - L - R) * (t / end), y = (v) => T + (H - T - B) * (1 - v / top);
  const step = top > 400000 ? 100000 : top > 150000 ? 50000 : top > 60000 ? 20000 : 10000;
  let svg = `<g class="grid">`, axis = `<g class="axis">`;
  for (let v = 0; v <= top; v += step) { svg += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/>`; axis += `<text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v / 1000}k</text>`; }
  for (let t = 0; t <= end; t += end > 1800 ? 600 : 300) axis += `<text x="${x(t)}" y="${H - 6}" text-anchor="middle">${t / 60}m</text>`;
  svg += `</g>${axis}</g>`;
  series.forEach(([k, , c]) => {
    svg += `<path fill="none" stroke="${c}" stroke-width="2" d="M${x(0)},${y(0)} ${ts.map((t, i) => `L${x(t)},${y(tl[k][i])}`).join(" ")}"/>`;
  });
  ts.forEach((t, i) => {
    const w = (W - L - R) / ts.length;
    svg += `<rect class="hit" data-i="${i}" x="${x(t) - w / 2}" y="${T}" width="${w}" height="${H - T - B}"/>`;
  });
  el.innerHTML = `<div class="legend">${series.map(([, l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Team souls over the match">${svg}</svg>`;
  el.querySelectorAll(".hit").forEach((h) => {
    const i = Number(h.dataset.i), lead = tl.ally[i] - tl.enemy[i];
    const tip = (ev) => showTip(`<b>${mmss(ts[i])}</b>${series.map(([k, l, c]) => `<div class="row"><span><i style="background:${c}"></i>${l}</span><span>${dlNum(tl[k][i])}</span></div>`).join("")}
      <div class="row"><span>Lead</span><span class="${lead >= 0 ? "good" : "bad"}">${lead >= 0 ? "+" : ""}${dlNum(lead)}</span></div>
      <div class="row"><span>You</span><span>${dlNum(tl.souls[i])} souls, ${tl.kills[i]}/${tl.deaths[i]} K/D</span></div>`, ev.clientX, ev.clientY);
    h.addEventListener("pointermove", tip);
    h.addEventListener("pointerdown", tip);
    h.addEventListener("pointerleave", hideTip);
  });
}

function dlScoreboardHtml(sb) {
  const img = (u, title, cls = "") => (safeUrl(u) ? `<img src="${esc(u)}" alt="${esc(title)}" title="${esc(title)}" class="${cls}" loading="lazy">` : "");
  const table = (rows, title, souls) => `<div class="table-wrap"><h3>${title} <span class="muted">${dlNum(souls)} souls</span></h3><table class="scoreboard dl-sb"><thead><tr>
      <th>Player</th><th>Lane</th><th>K</th><th>D</th><th>A</th><th>Souls</th><th>Last hits</th><th>Denies</th><th>Hero dmg</th><th>Obj dmg</th><th>Healing</th><th>Items</th></tr></thead>
    <tbody>${rows.map((p) => `<tr class="${p.me ? "me" : ""}">
      <td><span class="ic">${img(p.hero_icon, p.hero)}${esc(p.hero)}${p.name ? ` <span class="muted">${esc(p.name)}</span>` : ""}${p.me ? ` <span class="badge">You</span>` : ""}</span></td>
      <td>${esc(p.lane || "")}</td><td>${p.kills}</td><td>${p.deaths}</td><td>${p.assists}</td><td>${dlNum(p.souls)}</td><td>${p.last_hits}</td><td>${p.denies}</td>
      <td>${dlNum(p.player_damage)}</td><td>${dlNum(p.obj_damage)}</td><td>${dlNum(p.healing)}</td>
      <td><span class="dl-items">${(p.items || []).map((i) => img(i.icon, i.name, `slot-${i.slot || ""}`)).join("")}</span></td></tr>`).join("")}</tbody></table></div>`;
  const side = (t) => sb.filter((p) => p.team === t);
  const sum = (t) => side(t).reduce((a, p) => a + p.souls, 0);
  return table(side("ally"), "Your team", sum("ally")) + table(side("enemy"), "Enemy team", sum("enemy"));
}

function viewDeadlockMatch(res, mid) {
  const m = res.match.data, gid = res.game.id, tracks = (res.extra || {}).tracks, rep = m.replay;
  const tone = m.won ? "good" : "bad";
  const fact = (v, l) => `<div><b>${v}</b><span>${l}</span></div>`;
  // The teams' average ranks go next to the queue: as a tile, "Ritualist 5 v Ritualist 4" is too long for the strip.
  const rank = m.ally_rank || m.enemy_rank ? ` (average rank ${esc(m.ally_rank || "?")} v ${esc(m.enemy_rank || "?")})` : "";
  const build = (m.build || []).map((b) => `<li class="slot-${esc(b.slot || "")}${b.sold ? " sold" : ""}" title="${esc(`${b.name}, ${dlNum(b.cost)} souls${b.sold ? `, sold at ${mmss(b.sold)}` : ""}`)}">
      ${safeUrl(b.icon) ? `<img src="${esc(b.icon)}" alt="" loading="lazy">` : ""}<span>${esc(b.name)}</span><time>${mmss(b.t)}</time></li>`).join("");
  const deaths = (m.deaths_at || []).map((d) => {
    const r = ((rep || {}).deaths || {})[d.t];
    return `<tr class="rowlink" data-seek="${Math.max(0, d.t - 10)}" tabindex="0" title="Play this in the replay"><td>${mmss(d.t)}</td>
      <td><span class="ic">${safeUrl(d.by_icon) ? `<img src="${esc(d.by_icon)}" alt="">` : ""}${esc(d.by)}</span></td><td>${esc(d.where || "")}</td>
      <td><span class="${d.enemies > d.allies + 1 ? "bad" : ""}">${d.allies + 1} v ${d.enemies}</span></td><td>${d.fight != null ? `Fight at ${mmss(m.fights[d.fight].t0)}` : `<span class="muted">No</span>`}</td><td>${d.respawn ?? "?"} s</td>
      ${rep ? `<td>${r ? (r.taken.map((x) => `${dlNum(x.damage)} ${esc(x.hero)}`).join(", ") || "–") : "–"}</td><td>${r ? dlNum(r.dealt) : "–"}</td><td>${r ? (r.casts.map((c) => esc(c.name)).join(", ") || `<span class="bad">Nothing</span>`) : "–"}</td>` : ""}</tr>`;
  }).join("");
  const bar = (title, rows, label) => barsHtml({ title, items: rows.map((x) => ({ label: x[label], value: x.damage ?? x.n, display: x.damage != null ? dlNum(x.damage) : `${x.n}` })) });
  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(res.game.name || "Deadlock")}</a>, ${esc(m.queue || "")}${rank}, ${new Date(m.start * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}${rep ? ", replay read" : ""}</div>
      <h1 class="with-icon">${safeUrl(m.hero_icon) ? `<img src="${esc(m.hero_icon)}" alt="">` : ""}<span><span class="${tone}">${m.won ? "Victory" : "Defeat"}</span> as ${esc(m.hero)}</span></h1>
      <div class="facts">
        ${fact(`${m.kills}/${m.deaths}/${m.assists}`, "K / D / A")}${fact(dlNum(m.souls), `Souls, ${dlNum(m.spm)} / min`)}
        ${fact(`${m.last_hits} / ${m.denies}`, "Last hits / denies")}${fact(dlNum(m.player_damage), "Hero damage")}${fact(dlNum(m.obj_damage), "Objective damage")}
        ${fact(dlNum(m.healing), "Healing")}${m.accuracy != null ? fact(`${m.accuracy}%`, "Accuracy") : ""}${fact(esc(m.lane || "?"), "Lane")}${fact(mmss(m.length_sec), "Length")}
      </div>
    </section>
    <section class="match-grid">
      <div class="panel"><div class="section-head"><h2>Match replay</h2><span class="sub">Everyone's position, once every two seconds</span></div>${dlPlayerHtml(m, tracks)}</div>
      <div class="panel"><div class="section-head"><h2>What happened</h2><span class="sub">Select one to play it</span></div>
        <ol class="rounds dl-events">${dlEventsHtml(m)}</ol></div>
    </section>
    <section class="panel chart"><div class="section-head"><h2>Souls</h2><span>Each team's total net worth</span></div><div id="dl-souls"></div></section>
    <section class="panel"><div class="section-head"><h2>Your build</h2><span>In the order you bought it</span></div>
      <ol class="dl-build">${build || `<li class="muted">No items recorded.</li>`}</ol>
      <div class="legend" style="margin-top:12px"><span><i class="slot-weapon"></i>Weapon</span><span><i class="slot-vitality"></i>Vitality</span><span><i class="slot-spirit"></i>Spirit</span><span class="muted">Struck through: sold later</span></div></section>
    ${deaths ? `<section class="panel"><div class="section-head"><h2>Your deaths</h2><span>${m.deaths_at.length} in ${mmss(m.length_sec)}</span></div>
      <div class="table-wrap" style="margin-top:0"><table><thead><tr><th>Time</th><th>Killed by</th><th>Where</th><th>Numbers nearby</th><th>Team fight</th><th>Dead for</th>
        ${rep ? "<th>Hero damage taken, last 10 s</th><th>You dealt</th><th>You used</th>" : ""}</tr></thead><tbody>${deaths}</tbody></table></div>
      ${rep ? "" : `<p class="note">Once this match's replay file has been read, each death also shows who damaged you and what you used.</p>`}</section>` : ""}
    ${rep ? `<section class="panel"><div class="section-head"><h2>From the replay file</h2><span>Hero against hero only</span></div>
      <div class="dl-cols">${bar("What your damage came from", rep.sources || [], "name")}${bar("Who you damaged", rep.dealt || [], "hero")}${bar("Who damaged you", rep.taken || [], "hero")}${bar("What you used", rep.casts || [], "name")}</div></section>` : ""}
    <section class="panel"><div class="section-head"><h2>Scoreboard</h2></div>${dlScoreboardHtml(m.scoreboard || [])}</section>
    ${matchCoachHtml("Reads the whole match: souls, build, every death and fight, and the scoreboard.")}`;
  setBg(document.getElementById("banner"), safeUrl(m.map_icon));
  dlWirePlayer(m, tracks);
  dlSoulChart(document.getElementById("dl-souls"), m);
  wireMatchCoach(gid, mid, res.coach, "The coach is going through the match. This can take a minute or two.");
}

MATCH_VIEWS.deadlock = viewDeadlockMatch;
