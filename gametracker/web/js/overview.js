"use strict";
// The Overview page: now playing, recent sessions, playtime charts.

// ---------------- overview ----------------

async function viewOverview() {
  state.view = "overview";
  if (!state.overview) await refreshStatus();
  if (state.overview) renderOverview();
  else $app.innerHTML = `<p class="empty error">Can't reach the Game Tracker server. Check it's running, then reload.</p>`;
}

function renderOverview() {
  const d = state.overview;
  if (!d) return;
  const lib = Object.fromEntries(d.library.map((g) => [g.id, g]));
  const np = d.now_playing || [];
  let hero;
  if (np.length) {
    const p = np[0], live = p.live;
    hero = `<section class="hero" id="hero" aria-live="polite">
      <div class="state"><span class="rec" aria-hidden="true"></span>Playing now${np.length > 1 ? `, plus ${np.slice(1).map((x) => esc(x.name)).join(", ")}` : ""}</div>
      <div class="hero-row">
        <h1><a href="${gameHref(p.game_id)}">${esc(p.name)}</a></h1>
        <div class="timer" data-start="${p.start_ts}" aria-label="Session length">${clock(Date.now() / 1000 - p.start_ts)}</div>
      </div>
      ${live ? `<div class="live"><strong>${esc(live.headline)}</strong>${(live.details || []).filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</div>` : `<div class="sub">Session started at ${timeOfDay(p.start_ts)}</div>`}
    </section>`;
  } else {
    const last = d.library.find((g) => !g.hidden && g.last_played);
    hero = `<section class="hero idle" id="hero">
      <div class="state">${d.agent.online ? "Nothing running right now" : "Your gaming PC isn't reporting in"}</div>
      ${last ? `<h1><a href="${gameHref(last.id)}">${esc(last.name)}</a></h1>
        <div class="sub">Last played ${ago(last.last_played)}, ${hours(last.total_sec)} total. <a href="${gameHref(last.id)}">Ask the coach where you left off</a></div>`
        : `<h1>Start a game and it shows up here</h1>`}
    </section>`;
  }
  const heroGame = np.length ? np[0].game_id : (d.library.find((g) => !g.hidden && g.last_played) || {}).id;

  const weekAgo = Date.now() / 1000 - 7 * 86400;
  const week = {};
  for (const s of d.sessions) if (s.start_ts >= weekAgo) week[s.game_id] = (week[s.game_id] || 0) + (s.end_ts - s.start_ts);
  const weekRows = Object.entries(week).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const weekMax = weekRows.length ? weekRows[0][1] : 1;
  const weekTotal = Object.values(week).reduce((a, b) => a + b, 0);

  const recent = d.sessions.slice(0, 10);
  const sessRows = recent.map((s) => `<tr class="rowlink" data-href="${gameHref(s.game_id)}" tabindex="0">
      <td>${dayLabel(dayKey(s.start_ts))}</td><td><span class="ic">${esc(s.name || s.game_id)}</span></td>
      <td>${timeOfDay(s.start_ts)} to ${timeOfDay(s.end_ts)}</td><td>${dur(s.end_ts - s.start_ts)}</td></tr>`).join("");

  const jump = d.library.filter((g) => !g.hidden && g.last_played).slice(0, 8);

  $app.innerHTML = `${hero}
    ${jump.length ? `<section class="panel">
      <div class="section-head"><h2>Jump back in</h2><a class="linkish" href="#/library" style="margin:0">Library</a></div>
      <div class="shelf-row">${jump.map(coverHtml).join("")}</div>
    </section>` : ""}
    <section class="grid-2">
      <div class="panel chart" id="chart">
        <div class="section-head"><h2>Last 14 days</h2><span class="sub">${hours(chartTotal(d.sessions))} played</span></div>
        <div id="chart-body"></div>
      </div>
      <div class="panel">
        <div class="section-head"><h2>This week</h2><span class="sub">${hours(weekTotal)}</span></div>
        ${weekRows.length ? `<ol class="ranked">${weekRows.map(([gid, sec]) => `<li><a href="${gameHref(gid)}">
          <span class="top"><span class="name">${esc((lib[gid] || {}).name || gid)}</span><span class="sub">${dur(sec)}</span></span>
          <span class="bar"><i style="width:${Math.max(2, (100 * sec) / weekMax)}%"></i></span></a></li>`).join("")}</ol>`
          : `<p class="muted">No tracked play in the last 7 days.</p>`}
      </div>
    </section>
    <section class="panel">
      <div class="section-head"><h2>Recent sessions</h2><span>${d.sessions.length ? `last ${recent.length}` : ""}</span></div>
      ${recent.length ? `<div class="table-wrap" style="margin-top:0"><table><thead><tr><th>Day</th><th>Game</th><th>Time</th><th>Length</th></tr></thead><tbody>${sessRows}</tbody></table></div>`
        : `<p class="muted" style="margin:0">Sessions appear here once the tracker sees you play something.</p>`}
    </section>`;
  setBg(document.getElementById("hero"), art(lib[heroGame] || { id: heroGame }).hero);
  drawChart(document.getElementById("chart-body"), d.sessions, lib);
}

function chartTotal(sessions) {
  const since = Date.now() / 1000 - 14 * 86400;
  return sessions.filter((s) => s.start_ts >= since).reduce((a, s) => a + s.end_ts - s.start_ts, 0);
}

function drawChart(el, sessions, lib) {
  const days = [];
  for (let i = 13; i >= 0; i--) days.push(dayKey(Date.now() / 1000 - i * 86400));
  const byDay = Object.fromEntries(days.map((k) => [k, {}]));
  const totals = {};
  for (const s of sessions) {
    const k = dayKey(s.start_ts);
    if (!byDay[k]) continue;
    const sec = s.end_ts - s.start_ts;
    byDay[k][s.game_id] = (byDay[k][s.game_id] || 0) + sec;
    totals[s.game_id] = (totals[s.game_id] || 0) + sec;
  }
  const ranked = Object.keys(totals).sort((a, b) => totals[b] - totals[a]);
  const top = ranked.slice(0, 5);
  const series = [...top, ...(ranked.length > 5 ? ["__other"] : [])];
  const color = (g) => (g === "__other" ? OTHER : SERIES[top.indexOf(g)]);
  const nameOf = (g) => (g === "__other" ? "Other games" : (lib[g] || {}).name || g);
  const rows = days.map((k) => {
    const r = {};
    for (const [g, sec] of Object.entries(byDay[k])) { const key = top.includes(g) ? g : "__other"; r[key] = (r[key] || 0) + sec; }
    return r;
  });
  if (!ranked.length) { el.innerHTML = `<p class="muted">No play tracked in the last two weeks yet.</p>`; return; }

  const W = Math.max(280, el.clientWidth), H = 220, L = 34, B = 24, T = 8;
  const maxH = Math.max(...rows.map((r) => Object.values(r).reduce((a, b) => a + b, 0))) / 3600;
  const step = maxH <= 2 ? 0.5 : maxH <= 4 ? 1 : maxH <= 8 ? 2 : maxH <= 16 ? 4 : 6;
  const top_ = Math.max(step, Math.ceil(maxH / step) * step);
  const y = (h) => T + (H - T - B) * (1 - h / top_);
  const colW = (W - L) / days.length, barW = Math.min(36, colW * 0.62);
  let svg = `<g class="grid">`;
  for (let v = 0; v <= top_ + 1e-9; v += step) svg += `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/>`;
  svg += `</g><g class="axis">`;
  for (let v = 0; v <= top_ + 1e-9; v += step) svg += `<text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}h</text>`;
  days.forEach((k, i) => {
    if (colW < 30 && i % 2 !== (days.length - 1) % 2) return;
    const [yy, mm, dd] = k.split("-").map(Number);
    const dt = new Date(yy, mm - 1, dd);
    const lbl = colW >= 44 ? `${dt.toLocaleDateString(undefined, { weekday: "short" })} ${dd}` : String(dd);
    svg += `<text x="${L + colW * i + colW / 2}" y="${H - 6}" text-anchor="middle">${esc(lbl)}</text>`;
  });
  svg += `</g><g>`;
  rows.forEach((r, i) => {
    const x = L + colW * i + (colW - barW) / 2;
    let acc = 0;
    const segs = series.filter((g) => r[g]);
    segs.forEach((g, j) => {
      const h0 = acc / 3600, h1 = (acc + r[g]) / 3600;
      acc += r[g];
      const yTop = y(h1), yBot = y(h0) - (j > 0 ? 2 : 0); // 2px surface gap between stacked segments
      const hgt = Math.max(1, yBot - yTop);
      if (j === segs.length - 1) {
        const rad = Math.min(4, hgt, barW / 2);
        svg += `<path fill="${color(g)}" d="M${x},${yBot} V${yTop + rad} Q${x},${yTop} ${x + rad},${yTop} H${x + barW - rad} Q${x + barW},${yTop} ${x + barW},${yTop + rad} V${yBot} Z"/>`;
      } else svg += `<rect fill="${color(g)}" x="${x}" y="${yTop}" width="${barW}" height="${hgt}"/>`;
    });
  });
  svg += `</g><g>`;
  days.forEach((k, i) => { svg += `<rect class="hit" data-i="${i}" x="${L + colW * i}" y="${T}" width="${colW}" height="${H - T - B}"/>`; });
  svg += `</g>`;

  el.innerHTML = `<div class="legend">${series.map((g) => `<span><i style="background:${color(g)}"></i>${esc(nameOf(g))}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Hours played per day over the last 14 days">${svg}</svg>
    <details><summary>Show as table</summary><div class="table-wrap"><table><thead><tr><th>Day</th><th>Total</th>${series.map((g) => `<th>${esc(nameOf(g))}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r, i) => `<tr><td>${dayLabel(days[i])}</td><td>${dur(Object.values(r).reduce((a, b) => a + b, 0))}</td>${series.map((g) => `<td>${r[g] ? dur(r[g]) : ""}</td>`).join("")}</tr>`).reverse().join("")}</tbody></table></div></details>`;

  const tip = (i, ev) => {
    const r = rows[i], total = Object.values(r).reduce((a, b) => a + b, 0);
    const lines = series.filter((g) => r[g]).map((g) => `<div class="row"><span><i style="background:${color(g)}"></i>${esc(nameOf(g))}</span><span>${dur(r[g])}</span></div>`).join("");
    showTip(`<b>${dayLabel(days[i])}</b>${lines || '<div class="muted">No play</div>'}${lines ? `<div class="row" style="margin-top:4px"><span>Total</span><span>${dur(total)}</span></div>` : ""}`, ev.clientX, ev.clientY);
  };
  el.querySelectorAll(".hit").forEach((h) => {
    h.addEventListener("pointermove", (ev) => tip(Number(h.dataset.i), ev));
    h.addEventListener("pointerdown", (ev) => tip(Number(h.dataset.i), ev));
    h.addEventListener("pointerleave", hideTip);
  });
}

function coverHtml(g) {
  const a = art(g);
  const playing = (state.overview?.now_playing || []).some((p) => p.game_id === g.id);
  return `<a class="cover${g.hidden ? " hidden-game" : ""}" href="${gameHref(g.id)}">
    <div class="art">${a.cover ? `<img src="${a.cover}" alt="" loading="lazy" data-fallback="${esc(g.name)}">` : `<div class="text-art">${esc(g.name)}</div>`}
      ${playing ? `<span class="playing">Playing</span>` : ""}</div>
    <span class="title">${esc(g.name)}</span>
    <span class="meta">${g.total_sec ? hours(g.total_sec) : "Not played yet"}${g.last_played ? `, ${ago(g.last_played)}` : ""}</span></a>`;
}
