"use strict";
// Widgets a plugin's panel can ask for: bars, timelines, achievements, the death / kill map.

// Overwatch roles keep the same colour everywhere; other groups take the next slot in order.
const ROLE_COLORS = { tank: SERIES[0], damage: SERIES[1], support: SERIES[2] };
function groupColor(group, groups) {
  if (!group) return "#ffffff";
  return ROLE_COLORS[group] || SERIES[groups.indexOf(group) % SERIES.length];
}

function orderGroups(list) {  // roles always in the same order: tank, damage, support, then anything else
  const uniq = [...new Set(list.filter(Boolean))];
  const known = Object.keys(ROLE_COLORS);
  return [...known.filter((k) => uniq.includes(k)), ...uniq.filter((g) => !known.includes(g))];
}

function barsHtml(b) {
  const max = Math.max(1, ...b.items.map((i) => i.value || 0));
  const groups = orderGroups(b.items.map((i) => i.group));
  const legend = groups.length > 1 ? `<div class="legend">${groups.map((g) => `<span><i style="background:${groupColor(g, groups)}"></i>${esc(g[0].toUpperCase() + g.slice(1))}</span>`).join("")}</div>` : "";
  return `<div class="hbars"><h3>${esc(b.title)}</h3>${legend}${b.items.map((i) => `<div class="hbar">
      <span class="hb-label">${safeUrl(i.icon) ? `<img src="${esc(i.icon)}" alt="" loading="lazy">` : ""}${/^#\/[\w%/:-]+$/.test(i.href || "") ? `<a href="${esc(i.href)}">${esc(i.label)}</a>` : esc(i.label)}</span>
      <span class="hb-track"><i style="width:${Math.max(1.5, (100 * (i.value || 0)) / max)}%;background:${groupColor(i.group, groups)}"></i></span>
      <span class="hb-val">${esc(i.display ?? i.value)}</span>
      ${i.sub ? `<span class="hb-sub">${esc(i.sub)}</span>` : ""}</div>`).join("")}</div>`;
}

function drawTimelines() {
  $app.querySelectorAll(".timeline[data-timeline]").forEach((el) => {
    const t = JSON.parse(el.dataset.timeline);
    const pts = t.series.flatMap((s) => s.points);
    const groups = orderGroups(t.series.map((s) => s.group));
    t.series.sort((a, b) => groups.indexOf(a.group) - groups.indexOf(b.group));
    const W = Math.max(300, el.clientWidth), H = 220, L = 74, R = 12, T = 10, B = 26;
    const t0 = Math.min(...pts.map((p) => p.ts)), t1 = Math.max(t.line ? 0 : Date.now() / 1000, ...pts.map((p) => p.ts));
    const vals = [...pts.map((p) => p.v), ...(t.target != null ? [t.target] : [])];
    const lo = Math.max(0, Math.min(...vals) - 3), hi = Math.max(...vals) + 3;
    const x = (ts) => L + (W - L - R) * ((ts - t0) / Math.max(1, t1 - t0));
    const y = (v) => T + (H - T - B) * (1 - (v - lo) / Math.max(1, hi - lo));
    let svg = `<g class="grid">`;
    t.ticks.filter((k) => k.v >= lo && k.v <= hi).forEach((k) => { svg += `<line x1="${L}" x2="${W - R}" y1="${y(k.v)}" y2="${y(k.v)}"/>`; });
    svg += `</g><g class="axis">`;
    t.ticks.filter((k) => k.v >= lo && k.v <= hi).forEach((k) => { svg += `<text x="${L - 8}" y="${y(k.v) + 4}" text-anchor="end">${esc(k.label)}</text>`; });
    const dateFmt = t1 - t0 > 300 * 86400 ? { month: "short", year: "numeric" } : { month: "short", day: "numeric" };  // years apart: show the year
    [t0, (t0 + t1) / 2, t1].forEach((ts, i) => {
      svg += `<text x="${x(ts)}" y="${H - 6}" text-anchor="${["start", "middle", "end"][i]}">${new Date(ts * 1000).toLocaleDateString(undefined, dateFmt)}</text>`;
    });
    svg += `</g>`;
    if (t.target != null) svg += `<line x1="${L}" x2="${W - R}" y1="${y(t.target)}" y2="${y(t.target)}" class="tl-target"/><text x="${W - R}" y="${y(t.target) - 6}" text-anchor="end" class="tl-target-label">target</text>`;
    t.series.forEach((s) => {
      const c = groupColor(s.group, groups);
      let d = "";
      s.points.forEach((p, i) => { d += i ? (t.line ? ` L${x(p.ts)},${y(p.v)}` : ` H${x(p.ts)} V${y(p.v)}`) : `M${x(p.ts)},${y(p.v)}`; });
      if (!t.line) d += ` H${x(t1)}`;
      svg += `<path d="${d}" fill="none" stroke="${c}" stroke-width="2"/>`;
      s.points.forEach((p) => { svg += `<circle cx="${x(p.ts)}" cy="${y(p.v)}" r="5" fill="${c}" stroke="var(--panel)" stroke-width="2" class="tl-pt" data-tip="${esc(`${s.name}: ${p.label}, ${new Date(p.ts * 1000).toLocaleDateString()}`)}"/>`; });
    });
    el.innerHTML = `<h3>${esc(t.title)}</h3><div class="legend">${t.series.map((s) => `<span><i style="background:${groupColor(s.group, groups)}"></i>${esc(s.name)}</span>`).join("")}</div>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(t.title)}">${svg}</svg>`;
    el.querySelectorAll(".tl-pt").forEach((c) => {
      const tip = (ev) => showTip(`<b>${esc(c.dataset.tip)}</b>`, ev.clientX, ev.clientY);
      c.addEventListener("pointermove", tip);
      c.addEventListener("pointerdown", tip);
      c.addEventListener("pointerleave", hideTip);
    });
  });
}

function wireAchievements() {
  $app.querySelectorAll("[data-more]").forEach((b) => b.addEventListener("click", () => {
    const rest = $app.querySelector(`[data-rest="${b.dataset.more}"]`);
    rest.hidden = !rest.hidden;
    b.textContent = rest.hidden ? b.textContent.replace("Hide", "Show all") : "Hide the rest";
  }));
  $app.querySelectorAll(".ach .secret").forEach((li) => li.addEventListener("click", () => li.classList.remove("secret")));
  wireDeathMaps();
  drawTimelines();
}

// ---------------- death / kill map (any game whose matches have positions) ----------------

const DMAPS = {};
let dmapSeq = 0;

function deathMapHtml(dm) {
  const id = `dmap-${++dmapSeq}`;
  DMAPS[id] = { maps: dm.maps, map: 0, kind: "death", side: "all", mode: "dots" };
  const hasUtil = dm.maps.some((m) => m.points.some((p) => p.kind === "utility"));
  const sides = dm.sides || [["attack", "Attack"], ["defense", "Defense"]];
  const chips = (role, opts, cur) => `<div class="chips" role="group" data-role="${role}">${opts.map(([v, l]) =>
    `<button class="chip" data-v="${v}" aria-pressed="${v === cur}">${l}</button>`).join("")}</div>`;
  return `<div class="dmap" id="${id}"><h3>Where it happens</h3>
    <div class="dmap-controls">
      ${chips("map", dm.maps.map((m, i) => [String(i), `${esc(m.name)} <span class="muted">${m.points.length}</span>`]), "0")}
      ${chips("kind", [["death", "Deaths"], ["kill", "Kills"], ["both", "Both"], ...(hasUtil ? [["utility", "Utility"]] : [])], "death")}
      ${chips("side", [["all", "Both sides"], ...sides], "all")}
      ${dm.heat ? chips("mode", [["dots", "Dots"], ["heat", "Heat"]], "dots") : ""}
    </div><div class="dmap-stage"></div></div>`;
}

function drawDeathMap(id) {
  const st = DMAPS[id], el = document.getElementById(id);
  if (!st || !el) return;
  const m = st.maps[st.map];
  const pts = m.points.filter((p) => (st.kind === "both" ? p.kind !== "utility" : p.kind === st.kind) && (st.side === "all" || p.side === st.side));
  const color = (p) => (p.kind === "death" ? SERIES[1] : p.kind === "utility" ? SERIES[2] : SERIES[0]);
  const heat = st.mode === "heat";
  const marks = pts.map((p, i) => {
    const x = p.x * 1000, y = p.y * 1000;
    if (heat) return `<circle class="heat" cx="${x}" cy="${y}" r="46" fill="url(#heat-${p.kind})"/>`;
    const lower = p.lower ? ' stroke-dasharray="4 3"' : "";
    return p.kind === "death" && p.first
      ? `<rect class="pt" data-i="${i}" x="${x - 10}" y="${y - 10}" width="20" height="20" transform="rotate(45 ${x} ${y})" fill="${color(p)}"/>`
      : `<circle class="pt${p.lower ? " lower" : ""}" data-i="${i}" cx="${x}" cy="${y}" r="11" fill="${color(p)}"${lower}/>`;
  }).join("");
  const grads = heat ? `<defs>${["death", "kill", "utility"].map((k) => `<radialGradient id="heat-${k}"><stop offset="0" stop-color="${color({ kind: k })}" stop-opacity=".7"/><stop offset=".45" stop-color="${color({ kind: k })}" stop-opacity=".35"/><stop offset="1" stop-color="${color({ kind: k })}" stop-opacity="0"/></radialGradient>`).join("")}</defs>` : "";
  const legend = [
    ["death", "both"].includes(st.kind) ? `<span><i style="background:${SERIES[1]}"></i>Death</span>${heat || !pts.some((p) => p.first) ? "" : `<span><i class="diamond" style="background:${SERIES[1]}"></i>First death of the round</span>`}` : "",
    ["kill", "both"].includes(st.kind) ? `<span><i style="background:${SERIES[0]}"></i>Kill (where you stood)</span>` : "",
    st.kind === "utility" ? `<span><i style="background:${SERIES[2]}"></i>Where your grenade landed</span>` : "",
    heat ? `<span class="muted">Brighter = more often</span>` : "",
    !heat && pts.some((p) => p.lower) ? `<span class="muted">Dashed outline = lower level</span>` : "",
  ].join("");
  el.querySelector(".dmap-stage").innerHTML = `<svg viewBox="0 0 1000 1000" role="img" aria-label="${esc(m.name)} minimap with ${pts.length} marks">
      ${grads}<image href="${esc(safeUrl(m.icon))}" x="0" y="0" width="1000" height="1000"/>${marks}</svg>
    <div class="legend">${legend}<span class="muted">${pts.length} shown</span></div>`;
  el.querySelectorAll(".pt").forEach((c) => {
    const p = pts[Number(c.dataset.i)];
    const tip = (ev) => showTip(`<b>${{ death: "Death", kill: "Kill", utility: "Utility" }[p.kind]}, ${ago(p.ts)}</b>${esc(p.label)}${p.lower ? " (lower level)" : ""}`, ev.clientX, ev.clientY);
    c.addEventListener("pointermove", tip);
    c.addEventListener("pointerdown", tip);
    c.addEventListener("pointerleave", hideTip);
  });
}

function wireDeathMaps() {
  for (const id of Object.keys(DMAPS)) {
    const el = document.getElementById(id);
    if (!el) { delete DMAPS[id]; continue; }
    if (el.dataset.wired) continue;
    el.dataset.wired = "1";
    el.querySelectorAll(".dmap-controls .chips").forEach((g) => g.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => {
      const st = DMAPS[id], role = g.dataset.role;
      st[role] = role === "map" ? Number(b.dataset.v) : b.dataset.v;
      g.querySelectorAll(".chip").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      drawDeathMap(id);
    })));
    drawDeathMap(id);
  }
}
