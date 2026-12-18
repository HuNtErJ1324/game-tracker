"use strict";
// Match pages. Each game's own page is in web/games/ and registers under its plugin's `match_view`;
// the round list, round map, economy chart and scoreboard here are shared by them.

const MATCH_VIEWS = {};  // match_view -> function (res, mid) that draws the page

const mmss = (t) => `${Math.floor((t || 0) / 60)}:${String(Math.floor((t || 0) % 60)).padStart(2, "0")}`;
const BUY = { pistol: "Pistol", eco: "Eco", half: "Half buy", full: "Full buy" };
const credits = (v) => (v == null ? "?" : `${Number(v).toLocaleString()}`);

// A game's sub-page built by its plugin, e.g. one Overwatch hero.
async function viewDetail(gid, key) {
  state.view = "detail";
  $app.innerHTML = `<p class="empty">Loading…</p>`;
  let d;
  try { d = await api(`/api/games/${encodeURIComponent(gid)}/detail/${encodeURIComponent(key)}`); }
  catch (e) { $app.innerHTML = `<p class="empty">${esc(e.message)}. <a href="${gameHref(gid)}">Back to the game</a></p>`; return; }
  const fact = (f) => `<div><b class="${f.tone === "good" ? "good" : f.tone === "bad" ? "bad" : ""}">${esc(f.v)}</b><span>${esc(f.l)}</span></div>`;
  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(d.game.name)}</a>${d.sub ? `, ${esc(d.sub)}` : ""}</div>
      <h1 class="with-icon">${safeUrl(d.icon) ? `<img src="${esc(d.icon)}" alt="">` : ""}${esc(d.title)}</h1>
      ${(d.facts || []).length ? `<div class="facts">${d.facts.map(fact).join("")}</div>` : ""}
    </section>
    <div class="stack">${(d.panels || []).map(panelHtml).join("")}</div>`;
  drawTimelines();
}

async function viewMatch(mid) {
  state.view = "match";
  const nav = state.nav = (state.nav || 0) + 1;
  $app.innerHTML = `<p class="empty">Loading match…</p>`;
  let res;
  try { res = await api(`/api/matches/${encodeURIComponent(mid)}`); }
  catch (e) {
    if (state.nav === nav) $app.innerHTML = `<p class="empty">${esc(e.message)}. <a href="#/library">Back to the library</a></p>`;
    return;
  }
  if (state.nav !== nav) return;  // the user moved on while this loaded (a match page can be large)
  const view = MATCH_VIEWS[res.view];
  if (!view) { $app.innerHTML = `<p class="empty">There's no match page for this game. <a href="${gameHref(res.game.id)}">Back to the game</a></p>`; return; }
  view(res, mid);
}

// `replay` is a game's round replay sharing the panel with the map of marks, when the match has one:
// {round, stage, show(on), play(n, t), onRound}. It is then the first kind, and selecting a round plays it.
// opts.cs2: a CS2 match, where it's the bomb rather than the spike.
function wireRoundMap(m, rounds, replay, opts = {}) {
  state.mm = { m, round: replay ? replay.round : null, kind: replay ? "replay" : "death", plant: plantName(opts) };
  const sync = () => {
    const st = state.mm;
    document.querySelectorAll("#mm-kind .chip").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.v === st.kind)));
    document.querySelectorAll("#mm-rounds .round").forEach((x) => x.classList.toggle("selected", Number(x.dataset.n) === st.round));
    document.getElementById("mm-all").hidden = st.round == null || st.kind === "replay";
    if (replay) replay.show(st.kind === "replay");
    drawMatchMap();
  };
  if (replay) {
    replay.onRound = (n) => {  // it moved to another round by itself
      state.mm.round = n;
      sync();
      const li = document.querySelector(`#mm-rounds .round[data-n="${n}"]`);
      if (li) li.scrollIntoView({ block: "nearest" });
    };
  }
  sync();
  document.querySelectorAll("#mm-kind .chip").forEach((b) => b.addEventListener("click", () => {
    state.mm.kind = b.dataset.v;
    if (state.mm.kind === "replay") state.mm.round = replay.round;
    sync();
  }));
  const pick = (li, ev) => {
    const n = Number(li.dataset.n), st = state.mm;
    if (st.kind === "replay") {
      const kill = ev && ev.target.closest ? ev.target.closest(".feed li[data-t]") : null;  // a line of the round's kill feed
      st.round = n;
      sync();
      replay.play(n, kill ? Number(kill.dataset.t) - 3 : 0);
    } else {
      st.round = st.round === n ? null : n;
      if (st.round != null && st.kind === "death" && !rounds.find((r) => r.n === n).death) st.kind = "both";
      sync();
    }
    if (window.innerWidth < 960) (st.kind === "replay" ? replay.stage : document.getElementById("mm-stage")).scrollIntoView({ behavior: "smooth", block: "center" });
  };
  document.querySelectorAll("#mm-rounds .round").forEach((li) => {
    li.addEventListener("click", (e) => pick(li, e));
    li.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(li); } });
  });
  document.getElementById("mm-all").addEventListener("click", () => {
    state.mm.round = null;
    sync();
  });
}

const KEY_LABEL = { c: "C", q: "Q", e: "E", x: "X" };
const ABILITY_STATUS = { exact: ["good", "matches Riot"], close: ["", "close to Riot"], off: ["bad", "doesn't match Riot"], unknown: ["", "no Riot count"], unrecorded: ["", "key not read then"] };
const abilityKey = (a, k) => ((a || {}).keys || {})[k] || KEY_LABEL[k] || "?";

function abilitiesPanelHtml(a) {
  const keys = ["c", "q", "e", "x"].filter((k) => a.check[k]);
  if (!keys.length) return "";
  const per = a.per_slot || {};
  const tile = (v, l) => `<div class="tile"><span class="label">${l}</span><span class="value">${v}</span></div>`;
  const unread = keys.filter((k) => a.check[k].status === "unrecorded");
  return `<section class="panel"><div class="section-head"><h2>Abilities</h2><span class="${(ABILITY_STATUS[a.status] || ABILITY_STATUS.unknown)[0]}">Timing ${(ABILITY_STATUS[a.status] || ABILITY_STATUS.unknown)[1]}</span></div>
    <div class="tiles">${tile(a.first_s != null ? mmss(a.first_s) : "–", "First ability, typical")}${tile(a.deaths_no_util != null ? `${a.deaths_no_util} / ${a.deaths}` : "–", "Deaths before any ability")}
      ${tile(a.buy_phase, "Cast in buy phase")}${tile(a.ult_rounds.length ? a.ult_rounds.map((n) => `R${n}`).join(" ") : "None", "Ultimate")}</div>
    <div class="table-wrap"><table><thead><tr><th>Ability</th><th>Riot casts</th><th>Timed</th><th>Check</th><th>Usually at</th><th>Rounds used</th></tr></thead><tbody>
    ${keys.map((k) => { const c = a.check[k], st = ABILITY_STATUS[c.status] || ABILITY_STATUS.unknown; return `<tr><td><span class="kbd">${esc(abilityKey(a, k))}</span> ${esc(a.names[k] || "")}</td><td>${c.riot ?? "–"}</td><td>${c.timed ?? "–"}</td>
      <td><span class="${st[0]}">${st[1]}</span></td><td>${(per[k] || {}).median_t != null ? mmss(per[k].median_t) : "–"}</td><td>${(per[k] || {}).rounds ?? 0}</td></tr>`; }).join("")}</tbody></table></div>
    <p class="note">From your ability key presses, ${a.keys ? "read through your own VALORANT keybinds, " : ""}lined up with the match and checked against Riot's count of casts. Times are after the barriers drop.${a.status === "off" ? " Some don't match Riot's count (cancelled casts or re-presses?), so treat those times as rough." : ""}${unread.length ? ` ${unread.map((k) => esc(abilityKey(a, k))).join(" and ")} ${unread.length > 1 ? "weren't" : "wasn't"} being read when this match was played (the tracker has read mouse thumb buttons since November 30), so ${unread.length > 1 ? "those abilities are" : "that ability is"} left out here and in the death reviews.` : ""}</p></section>`;
}

const plantName = (opts) => (opts.cs2 ? "Bomb" : "Spike");

function roundsListHtml(rounds, opts = {}) {
  let prevSide = null;
  return rounds.map((r) => {
    const half = prevSide && r.side !== prevSide ? `<li class="half-sep">Sides switch</li>` : "";
    prevSide = r.side;
    const d = r.death;
    const kills = r.kills.map((k) => `${esc(k.weapon)} on ${esc(k.victim)} <span class="muted">${mmss(k.t)}${k.area ? `, ${esc(k.area)}` : ""}</span>`);
    const badges = [r.fk ? `<span class="badge good">First kill</span>` : "", r.fd ? `<span class="badge bad">First death</span>` : "",
      r.traded ? `<span class="badge">Traded</span>` : "", r.plant ? `<span class="badge">${plantName(opts)} ${esc(r.plant.site)} ${mmss(r.plant.t)}</span>` : ""].join("");
    const feed = (r.feed || []).map((f) => `<li data-t="${Number(f.t) || 0}"><span class="${f.ks}">${esc(f.killer)}</span> <span class="muted">${esc(f.weapon)}</span> <span class="${f.vs}">${esc(f.victim)}</span> <span class="muted">${mmss(f.t)}</span></li>`).join("");
    return `${half}<li class="round ${r.won ? "won" : "lost"}" data-n="${r.n}" tabindex="0" role="button" aria-label="Round ${r.n + 1}">
      <div class="rhead"><span class="rnum">${r.n + 1}</span>
        <span class="res ${r.won ? "good" : "bad"}">${r.won ? "Won" : "Lost"}</span>
        <span class="muted">${esc(["ct", "t"].includes(r.side) ? r.side.toUpperCase() : r.side || "")}${r.end ? `, ${esc(r.end.toLowerCase())}` : ""}</span>
        <span class="buy">${esc(BUY[r.buy] || r.buy || "")}${r.enemy_buy ? ` vs ${esc((BUY[r.enemy_buy] || r.enemy_buy).toLowerCase())}` : ""}</span></div>
      <div class="rbody">
        <div>${r.weapon ? `${esc(r.weapon)}, ` : ""}${opts.cs2 ? `$${credits(r.loadout)} gear` : `${credits(r.loadout)} credits`}${kills.length ? `: ${kills.join("; ")}` : ", no kills"}</div>
        ${Array.isArray(r.abilities) && r.abilities.length ? `<div class="muted">Abilities: ${r.abilities.map((a) => `<span class="kbd">${esc(abilityKey(opts.abilities, a.k))}</span> ${esc(((opts.abilities || {}).names || {})[a.k] || "")} ${a.t < 0 ? "in buy phase" : mmss(a.t)}`).join(", ")}</div>` : ""}
        ${opts.more ? opts.more(r) : ""}
        ${(r.utility || []).length ? `<div class="muted">Utility: ${Object.entries((r.utility || []).reduce((a, u) => ({ ...a, [u.type]: (a[u.type] || 0) + 1 }), {})).map(([t, c]) => `${c} ${t === "he" ? "HE" : esc(t)}`).join(", ")}</div>` : ""}
        <div>${d ? `Died ${mmss(d.t)} to ${esc(d.by)} (${esc(d.weapon)})${d.area ? ` at ${esc(d.area)}` : ""}` : `<span class="good">Survived</span>`}</div>
        ${d && opts.reviews && opts.reviews[r.n] ? `<div class="rv"><b>Review:</b> ${esc(opts.reviews[r.n].verdict)} <span class="muted">Fix: ${esc(opts.reviews[r.n].fix)}</span>${opts.reviews[r.n].video ? `<br><span class="muted">Video: ${esc(opts.reviews[r.n].video)}</span>` : ""}</div>` : ""}
        ${d && opts.frames ? framesHtml(opts.frames[r.n], `Round ${r.n + 1}`) : ""}
        ${badges ? `<div class="badges">${badges}</div>` : ""}
        ${feed ? `<ol class="feed">${feed}</ol>` : ""}
      </div></li>`;
  }).join("");
}

function drawMatchMap() {
  const st = state.mm, m = st.m, el = document.getElementById("mm-stage");
  if (!el || st.kind === "replay") return;
  const rounds = m.rounds.filter((r) => st.round == null || r.n === st.round);
  const D = SERIES[1], K = SERIES[0];
  let lines = "", marks = "", n = 0;
  const pts = [];
  const num = (x, y, label, fill, first) => (first
    ? `<rect x="${x - 21}" y="${y - 21}" width="42" height="42" transform="rotate(45 ${x} ${y})" fill="${fill}" class="pt"/>`
    : `<circle cx="${x}" cy="${y}" r="25" fill="${fill}" class="pt"/>`)
    + `<text x="${x}" y="${y + 9}" text-anchor="middle" class="ptn big">${label}</text>`;
  const showD = ["death", "both"].includes(st.kind), showK = ["kill", "both"].includes(st.kind), showU = st.kind === "utility";
  const U = SERIES[2], NADE = { smoke: "S", flash: "F", he: "H", molotov: "M" };
  for (const r of rounds) {
    const d = r.death;
    if (showU) {
      for (const u of r.utility || []) {
        if (u.x == null) continue;
        const x = u.x * 1000, y = u.y * 1000;
        marks += `<g data-p="${pts.length}"><rect x="${x - 16}" y="${y - 16}" width="32" height="32" fill="${U}" class="pt"/><text x="${x}" y="${y + 7}" text-anchor="middle" class="ptn">${NADE[u.type] || "?"}</text></g>`;
        pts.push(`<b>Round ${r.n + 1}: ${esc(u.type)}</b>landed at ${mmss(u.t)}${u.lower ? " (lower level)" : ""}`);
        n++;
      }
    }
    if (showD && d && d.x != null) {
      const x = d.x * 1000, y = d.y * 1000;
      if (d.kx != null) {
        lines += `<line x1="${d.kx * 1000}" y1="${d.ky * 1000}" x2="${x}" y2="${y}" class="kline" stroke="${D}"/>`
          + `<circle cx="${d.kx * 1000}" cy="${d.ky * 1000}" r="13" class="kpos" stroke="${D}"/>`;
      }
      marks += `<g data-p="${pts.length}">${num(x, y, r.n + 1, D, r.fd)}</g>`;
      pts.push(`<b>Round ${r.n + 1}: died ${mmss(d.t)}</b>${esc(d.by)} with ${esc(d.weapon)}${d.area ? `, ${esc(d.area)}` : ""}${r.fd ? ", first death" : ""}${r.traded ? ", traded" : ""}${d.kx != null ? "<br>Ring and line: where they shot from" : ""}`);
      n++;
    }
    if (showK) {
      for (const k of r.kills || []) {
        if (k.x == null) continue;
        const x = k.x * 1000, y = k.y * 1000;
        if (k.vx != null) {
          lines += `<line x1="${x}" y1="${y}" x2="${k.vx * 1000}" y2="${k.vy * 1000}" class="kline" stroke="${K}"/>`
            + `<circle cx="${k.vx * 1000}" cy="${k.vy * 1000}" r="13" class="kpos" stroke="${K}"/>`;
        }
        marks += `<g data-p="${pts.length}">${num(x, y, r.n + 1, K, false)}</g>`;
        pts.push(`<b>Round ${r.n + 1}: kill ${mmss(k.t)}</b>${esc(k.weapon)} on ${esc(k.victim)}${k.area ? `, from ${esc(k.area)}` : ""}${k.vx != null ? "<br>Ring and line: where they were" : ""}`);
        n++;
      }
    }
    if (st.round != null && r.plant && r.plant.x != null) {
      const x = r.plant.x * 1000, y = r.plant.y * 1000;
      marks += `<g data-p="${pts.length}"><rect x="${x - 12}" y="${y - 12}" width="24" height="24" rx="4" class="plant"/><text x="${x}" y="${y + 6}" text-anchor="middle" class="ptn dark">${st.plant[0]}</text></g>`;
      pts.push(`<b>${st.plant} planted on ${esc(r.plant.site)}</b>at ${mmss(r.plant.t)}`);
    }
  }
  const legend = [
    showD ? `<span><i style="background:${D}"></i>Your death (round number)</span><span><i class="diamond" style="background:${D}"></i>First death of the round</span>` : "",
    showD && m.rounds.some((r) => r.death && r.death.kx != null) ? `<span><i class="ring" style="border-color:${D}"></i>Where your killer was</span>` : "",
    showK ? `<span><i style="background:${K}"></i>Your kill (where you stood)</span>` : "",
    showK && m.rounds.some((r) => (r.kills || []).some((k) => k.vx != null)) ? `<span><i class="ring" style="border-color:${K}"></i>Where your victim was</span>` : "",
    showU ? `<span><i style="background:${U}"></i>Your utility: S smoke, F flash, H HE, M molotov</span>` : "",
  ].join("");
  el.innerHTML = `<svg viewBox="0 0 1000 1000" role="img" aria-label="${esc(m.map)} minimap">
      ${safeUrl(m.map_icon) ? `<image href="${esc(m.map_icon)}" x="0" y="0" width="1000" height="1000"/>` : ""}${lines}${marks}</svg>
    <div class="legend">${legend}</div>`;
  document.getElementById("mm-caption").textContent = st.round == null ? `All ${m.rounds.length} rounds` : `Round ${st.round + 1}`;
  el.querySelectorAll("g[data-p]").forEach((g) => {
    const tip = (ev) => showTip(pts[Number(g.dataset.p)], ev.clientX, ev.clientY);
    g.addEventListener("pointermove", tip);
    g.addEventListener("pointerdown", tip);
    g.addEventListener("pointerleave", hideTip);
  });
  if (!n && st.round != null) el.insertAdjacentHTML("afterbegin", `<p class="muted" style="text-align:center">Nothing to plot for this round.</p>`);
}

function drawEconomy(el, rounds, seriesOverride) {
  const team = rounds.some((r) => r.team_loadout != null);
  const series = seriesOverride || (team ? [["team_loadout", "Your team", SERIES[0]], ["enemy_loadout", "Enemy team", SERIES[1]]] : [["loadout", "Your loadout", SERIES[0]]]);
  const W = Math.max(300, el.clientWidth), H = 200, L = 40, B = 30, T = 8;
  const max = Math.max(1000, ...rounds.flatMap((r) => series.map(([k]) => r[k] || 0)));
  const top = Math.ceil(max / 1000) * 1000;
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const colW = (W - L) / rounds.length, gap = 2, barW = Math.min(14, (colW * 0.8 - gap) / series.length);
  let svg = `<g class="grid">`;
  for (let v = 0; v <= top; v += 1000) svg += `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/>`;
  svg += `</g><g class="axis">`;
  for (let v = 0; v <= top; v += 1000) svg += `<text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v / 1000}k</text>`;
  rounds.forEach((r, i) => {
    if (colW < 18 && i % 2) return;
    svg += `<text x="${L + colW * i + colW / 2}" y="${H - 16}" text-anchor="middle">${r.n + 1}</text>`;
  });
  svg += `</g><g>`;
  rounds.forEach((r, i) => {
    const x0 = L + colW * i + (colW - (barW * series.length + gap * (series.length - 1))) / 2;
    series.forEach(([k, , c], j) => {
      const v = r[k] || 0, x = x0 + j * (barW + gap), yt = y(v), h = Math.max(1, y(0) - yt), rad = Math.min(3, h, barW / 2);
      svg += `<path fill="${c}" d="M${x},${y(0)} V${yt + rad} Q${x},${yt} ${x + rad},${yt} H${x + barW - rad} Q${x + barW},${yt} ${x + barW},${yt + rad} V${y(0)} Z"/>`;
    });
    const cx = L + colW * i + colW / 2;
    svg += r.won ? `<rect x="${cx - 4}" y="${H - 10}" width="8" height="8" rx="2" fill="var(--good)"/>`
      : `<rect x="${cx - 3.5}" y="${H - 9.5}" width="7" height="7" rx="2" fill="none" stroke="var(--muted)" stroke-width="1.5"/>`;
  });
  svg += `</g><g>`;
  rounds.forEach((r, i) => { svg += `<rect class="hit" data-i="${i}" x="${L + colW * i}" y="${T}" width="${colW}" height="${H - T}"/>`; });
  svg += `</g>`;
  el.innerHTML = `<div class="legend">${series.map(([, l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}<span><i style="background:var(--good)"></i>Round won</span><span><i style="border:1.5px solid var(--muted)"></i>Round lost</span></div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Loadout value per round">${svg}</svg>`;
  el.querySelectorAll(".hit").forEach((h) => {
    const r = rounds[Number(h.dataset.i)];
    const tip = (ev) => showTip(`<b>Round ${r.n + 1}, ${r.won ? "won" : "lost"}</b>${series.map(([k, l, c]) => `<div class="row"><span><i style="background:${c}"></i>${l}</span><span>${credits(r[k])}</span></div>`).join("")}
      <div class="row"><span>Buys</span><span>${esc(BUY[r.buy] || "?")} vs ${esc(BUY[r.enemy_buy] || "?")}</span></div>
      <div class="row"><span>You</span><span>${esc(r.weapon || "no gun")}, ${credits(r.loadout)}</span></div>`, ev.clientX, ev.clientY);
    h.addEventListener("pointermove", tip);
    h.addEventListener("pointerdown", tip);
    h.addEventListener("pointerleave", hideTip);
  });
}

function scoreboardHtml(sb, rb, opts = {}) {
  const table = (rows, title) => `<div class="table-wrap"><h3>${title}</h3><table class="scoreboard"><thead><tr>
      <th>Player</th>${opts.cs2 ? "" : "<th>Rank</th>"}<th>K</th><th>D</th><th>A</th>${rb ? `${opts.cs2 ? "" : "<th>ACS</th>"}<th>ADR</th>` : ""}<th>HS%</th>${rb ? "<th>First kills</th>" : ""}${opts.cs2 ? "<th>MVPs</th>" : ""}</tr></thead>
    <tbody>${rows.map((p) => `<tr class="${p.me ? "me" : ""}">
      <td><span class="ic">${safeUrl(p.agent_icon) ? `<img src="${esc(p.agent_icon)}" alt="${esc(p.agent)}" title="${esc(p.agent)}">` : ""}${p.name && p.name !== "?#" ? esc(p.name) : `<span class="muted">Hidden name</span>`}${p.me ? ` <span class="badge">You</span>` : ""}${p.party ? ` <span class="badge">Party</span>` : ""}</span></td>
      ${opts.cs2 ? "" : `<td><span class="ic">${safeUrl(p.rank_icon) ? `<img src="${esc(p.rank_icon)}" alt="">` : ""}${esc(p.rank || "")}</span></td>`}
      <td>${p.kills}</td><td>${p.deaths}</td><td>${p.assists}</td>${rb ? `${opts.cs2 ? "" : `<td>${p.acs ?? ""}</td>`}<td>${p.adr ?? ""}</td>` : ""}
      <td>${p.hs_pct != null ? `${p.hs_pct}%` : "–"}</td>${rb ? `<td>${p.fk}</td>` : ""}${opts.cs2 ? `<td>${p.mvps ?? 0}</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
  if (!rb) return table(sb, "All players");
  return table(sb.filter((p) => p.team === "ally"), "Your team") + table(sb.filter((p) => p.team === "enemy"), "Enemy team");
}
