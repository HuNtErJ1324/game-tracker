"use strict";
// The improvement loop: habits, focus, death reviews and their video frames.

// ---------------- Improvement loop ----------------

const improveHref = (gid) => `#/improve/${encodeURIComponent(gid)}`;
const pct = (v) => (v == null ? "–" : `${Math.round(v)}%`);

// Video frames from the seconds before a death: a strip of thumbnails that opens a larger view.
function framesHtml(fr, label) {
  if (!fr || !(fr.urls || []).length) return "";
  // the frames before the death, then the combat report from the next round's buy phase
  const items = fr.urls.map((u, i) => ({ u, tag: fr.before[i] != null ? `-${fr.before[i]}s` : "", cap: fr.before[i] != null ? `${fr.before[i]} s before the death` : "" }));
  if (fr.report) items.push({ u: fr.report, tag: "report", cap: "combat report, next round's buy phase", report: true });
  const data = { urls: items.map((x) => x.u), caps: items.map((x) => x.cap) };
  return `<div class="frames" data-frames="${esc(JSON.stringify(data))}" data-label="${esc(label)}" role="group" aria-label="${esc(label)}: video frames before the death">
    ${items.map((x, i) => `<button type="button" data-i="${i}"${x.report ? ' class="report"' : ""} aria-label="Open ${x.report ? "the combat report" : `frame ${i + 1}`}, ${esc(x.cap)}"><img src="${esc(x.u)}" alt="" loading="lazy">${x.tag ? `<span>${esc(x.tag)}</span>` : ""}</button>`).join("")}</div>`;
}

const frameBox = { fr: null, i: 0, label: "" };
function showFrame(i) {
  const box = document.getElementById("frame-box"), fr = frameBox.fr;
  frameBox.i = Math.max(0, Math.min(fr.urls.length - 1, i));
  box.querySelector("img").src = fr.urls[frameBox.i];
  box.querySelector("img").alt = `${frameBox.label}, frame ${frameBox.i + 1}`;
  box.querySelector(".fbx-cap").textContent = `${frameBox.label} · ${fr.caps[frameBox.i] || ""} · ${frameBox.i + 1}/${fr.urls.length}`;
  box.querySelector("[data-step='-1']").disabled = frameBox.i === 0;
  box.querySelector("[data-step='1']").disabled = frameBox.i === fr.urls.length - 1;
}
function openFrames(fr, i, label) {
  let box = document.getElementById("frame-box");
  if (!box) {
    box = document.createElement("dialog");
    box.id = "frame-box";
    box.className = "frame-box";
    box.innerHTML = `<img alt=""><div class="fbx-bar"><span class="fbx-cap"></span><div>
      <button class="btn" type="button" data-step="-1">Earlier</button><button class="btn" type="button" data-step="1">Later</button>
      <button class="btn" type="button" data-close>Close</button></div></div>`;
    document.body.appendChild(box);
    box.addEventListener("click", (e) => {
      if (e.target === box || e.target.closest("[data-close]")) return box.close();
      const step = e.target.closest("[data-step]");
      if (step) showFrame(frameBox.i + Number(step.dataset.step));
    });
    box.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") { e.preventDefault(); showFrame(frameBox.i - 1); }
      if (e.key === "ArrowRight") { e.preventDefault(); showFrame(frameBox.i + 1); }
    });
  }
  Object.assign(frameBox, { fr, label });
  showFrame(i);
  if (!box.open) box.showModal();
}
// Capture phase, so a frame inside a clickable round opens the frame instead of selecting the round.
document.addEventListener("click", (e) => {
  const b = e.target.closest(".frames button");
  if (!b) return;
  e.stopPropagation();
  const strip = b.closest(".frames");
  openFrames(JSON.parse(strip.dataset.frames), Number(b.dataset.i), strip.dataset.label);
}, true);
document.addEventListener("keydown", (e) => {
  if ((e.key === "Enter" || e.key === " ") && e.target.closest?.(".frames button")) e.stopPropagation();
}, true);

function factChips(f) {
  const out = [];
  if (f.facing != null) out.push([f.facing > 60 ? "bad" : "", `facing ${f.facing}° off your killer`]);
  if (f.ally_m != null) out.push([f.ally_m > 15 ? "bad" : "", `nearest teammate ${f.ally_m} m`]);
  if (f.allies_alive != null) out.push(["", `${f.allies_alive + 1}v${f.enemies_alive ?? "?"}`]);
  if (f.killer_m != null) out.push(["", `killer ${f.killer_m} m away`]);
  if (f.shot_2s === false) out.push(["bad", "didn't fire"]);
  if (f.moving_last_shot === true) out.push(["bad", "last shot moving"]);
  if (f.moving_last_shot === false) out.push(["", "last shot stopped"]);
  if (f.after_kill_s != null && f.after_kill_s <= 5) out.push(["bad", `${f.after_kill_s}s after your kill`]);
  if (f.util_before === 0) out.push(["bad", "no ability used yet"]);
  else if (f.util_before != null) out.push(["", `${f.util_before} ${f.util_before === 1 ? "ability" : "abilities"} used${f.last_util_s != null ? `, last ${f.last_util_s}s before` : ""}`]);
  return out.map(([c, t]) => `<span class="fchip ${c}">${esc(t)}</span>`).join("");
}

function improvePanelHtml(gid, s) {
  if (!s) return "";
  const body = s.focus.length
    ? `<ul class="focus-mini">${s.focus.map((f) => `<li><span>${esc(f.label)}</span><b>${pct(f.recent)}</b><span class="muted">target ${pct(f.target)}</span></li>`).join("")}</ul>`
    : s.matches
      ? `<p class="sub">${s.matches} match${s.matches === 1 ? "" : "es"} analysed. Focus habits are picked once there's enough data, or choose one yourself.</p>`
      : `<p class="sub">Play a match with the tracker running. Once it syncs, each death gets reviewed and habit stats start building.</p>`;
  return `<div class="panel"><div class="section-head"><h2>Improve</h2><a class="linkish" style="margin:0" href="${improveHref(gid)}">Open</a></div>
    ${s.running ? `<div class="sync-line"><span class="spinner" aria-hidden="true"></span> Reviewing deaths…</div>` : ""}${body}</div>`;
}

async function viewImprove(gid) {
  state.view = "improve";
  $app.innerHTML = `<p class="empty">Loading…</p>`;
  let s, g;
  try { [s, g] = await Promise.all([api(`/api/games/${encodeURIComponent(gid)}/improve`), api(`/api/games/${encodeURIComponent(gid)}`)]); }
  catch (e) { $app.innerHTML = `<p class="empty">${esc(e.message)}. <a href="${gameHref(gid)}">Back to the game</a></p>`; return; }
  if (state.view !== "improve") return;
  const focusIds = new Set(s.focus.map((f) => f.habit));
  const tags = [...new Set(s.reviews.flatMap((r) => r.tags))];
  const label = Object.fromEntries(s.catalog.map((h) => [h.id, h.label]));
  const tagName = (t) => label[t] || t.replace(/_/g, " ");
  let filter = "";

  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(g.game.name)}</a>, improvement</div>
      <h1>Improve</h1>
      <div class="facts">
        <div><b>${s.matches}</b><span>Matches analysed</span></div>
        <div><b>${s.inputs}</b><span>With shooting data</span></div>
        <div><b>${s.reviews.length}</b><span>Deaths reviewed</span></div>
        ${s.video ? `<div><b>${s.video}</b><span>With video</span></div>` : ""}
        <div><b>${s.done.length}</b><span>Habits fixed</span></div>
      </div>
      <div class="actions"><button class="btn primary" id="imp-review" ${s.running || !s.ready ? "disabled" : ""}>Review new matches</button></div>
    </section>
    <div id="imp-status">${s.running ? `<div class="sync-line"><span class="spinner" aria-hidden="true"></span> Reviewing deaths…</div>` : ""}${s.ready ? "" : `<p class="note">Add your Claude API key in <a href="#/settings">Settings</a> for death reviews.</p>`}</div>
    <section class="panel"><div class="section-head"><h2>Focus</h2><span>${s.focus.length ? "Working on these now" : ""}</span></div>
      ${s.focus.length ? `<div class="focus-grid">${s.focus.map((f) => `<article class="focus-card">
          <h3>${esc(f.label)}</h3>
          <p class="muted">${esc(f.means)}</p>
          <div class="focus-nums"><div><b>${pct(f.recent)}</b><span>Last 5 matches</span></div><div><b>${pct(f.baseline)}</b><span>When you started</span></div><div><b>${pct(f.target)}</b><span>Target</span></div></div>
          ${f.trend.length >= 2 ? `<div class="timeline" data-timeline='${esc(JSON.stringify({ title: "Each match", line: true, target: f.target, series: [{ name: f.short, group: f.habit, points: f.trend }], ticks: [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100].map((v) => ({ v, label: `${v}%` })) }))}'></div>` : ""}
          <p class="focus-fix"><b>Next match:</b> ${esc(f.fix)}</p>
          <button class="linkish" data-drop="${esc(f.habit)}">Stop focusing on this</button>
        </article>`).join("")}</div>`
        : `<p class="sub">${s.matches ? "Nothing stands out yet, or there isn't enough data. Pick a habit below to work on." : "Focus habits appear once a few matches are analysed."}</p>`}
      ${s.done.length ? `<p class="sub">Fixed: ${s.done.map((d) => esc(d.label)).join(", ")}</p>` : ""}
    </section>
    ${s.habits.length ? `<section class="panel"><div class="section-head"><h2>All habits</h2><span>Share of deaths or fights</span></div>
      <div class="table-wrap" style="margin-top:0"><table><thead><tr><th>Habit</th><th>Last 5</th><th>Before</th><th>Target</th><th>Matches</th><th></th></tr></thead><tbody>
      ${s.habits.map((h) => `<tr><td class="hab"><b>${esc(h.label)}</b><span>${esc(h.means)}</span></td>
        <td><span class="${h.recent != null && h.recent > h.target ? "bad" : "good"}">${pct(h.recent)}</span></td><td>${pct(h.previous)}</td><td>${pct(h.target)}</td><td>${h.matches}</td>
        <td>${focusIds.has(h.id) ? `<span class="muted">Focus</span>` : `<button class="btn" data-focus="${esc(h.id)}">Focus</button>`}</td></tr>`).join("")}
      </tbody></table></div></section>` : ""}
    <section class="panel"><div class="section-head"><h2>Death reviews</h2><span>${s.reviews.length ? "Newest first" : ""}</span></div>
      ${tags.length ? `<div class="chips" role="group" aria-label="Filter by habit">${[["", "All"], ...tags.map((t) => [t, tagName(t)])].map(([t, l]) => `<button class="chip" type="button" data-tag="${esc(t)}" aria-pressed="${t === ""}">${esc(l)}</button>`).join("")}</div>` : ""}
      <div id="imp-reviews" class="review-list"></div>
    </section>`;
  setBg(document.getElementById("banner"), art(g.game).hero);
  drawTimelines();

  const renderReviews = () => {
    const list = s.reviews.filter((r) => !filter || r.tags.includes(filter));
    document.getElementById("imp-reviews").innerHTML = list.length ? list.map((r) => `<article class="review">
        <div class="review-head"><a href="#/match/${encodeURIComponent(r.match_id)}">${esc(r.map || "Match")}, round ${r.round + 1}</a>
          <span class="muted">${r.start ? ago(r.start) : ""}${r.side ? `, ${esc(["ct", "t"].includes(r.side) ? r.side.toUpperCase() : r.side)}` : ""}, ${r.won ? "round won" : "round lost"}</span></div>
        <p class="review-verdict">${esc(r.verdict)}</p>
        <p class="review-fix"><b>Instead:</b> ${esc(r.fix)}</p>
        ${r.video ? `<p class="review-video"><b>In the video:</b> ${esc(r.video)}</p>` : ""}
        ${framesHtml(r.frames, `${r.map || "Match"}, round ${r.round + 1}`)}
        <div class="review-facts"><span class="fchip">died ${mmss(r.death.t)} to ${esc(r.death.by)}, ${esc(r.death.weapon)}</span>${factChips(r.facts)}</div>
        <div class="review-foot"><span>${r.tags.map((t) => `<span class="rtag ${focusIds.has(t) ? "focus" : ""}">${esc(tagName(t))}</span>`).join("")}</span>
          <span class="fb" role="group" aria-label="Was this fair?"><button class="linkish" data-fb="1" data-m="${esc(r.match_id)}" data-r="${r.round}" aria-pressed="${r.feedback === 1}">Fair</button><button class="linkish" data-fb="-1" data-m="${esc(r.match_id)}" data-r="${r.round}" aria-pressed="${r.feedback === -1}">Not fair</button></span></div>
      </article>`).join("") : `<p class="muted" style="margin:0">${s.reviews.length ? "No deaths with that habit." : "No reviews yet. They appear after your next VALORANT or CS2 match syncs."}</p>`;
    document.querySelectorAll("[data-fb]").forEach((b) => b.addEventListener("click", async () => {
      const r = s.reviews.find((x) => x.match_id === b.dataset.m && String(x.round) === b.dataset.r);
      const value = r.feedback === Number(b.dataset.fb) ? 0 : Number(b.dataset.fb);
      try { await api(`/api/games/${encodeURIComponent(gid)}/improve/feedback`, { method: "POST", body: { match_id: r.match_id, round: r.round, value } }); }
      catch (e) { toast(e.message); return; }
      r.feedback = value || null;
      renderReviews();
    }));
  };
  renderReviews();

  document.querySelectorAll("[data-tag]").forEach((c) => c.addEventListener("click", () => {
    filter = c.dataset.tag;
    document.querySelectorAll("[data-tag]").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
    renderReviews();
  }));
  const setFocus = async (habit, drop) => {
    try { await api(`/api/games/${encodeURIComponent(gid)}/improve/focus`, { method: "POST", body: { habit, drop } }); viewImprove(gid); }
    catch (e) { toast(e.message); }
  };
  document.querySelectorAll("[data-focus]").forEach((b) => b.addEventListener("click", () => setFocus(b.dataset.focus, false)));
  document.querySelectorAll("[data-drop]").forEach((b) => b.addEventListener("click", () => setFocus(b.dataset.drop, true)));
  const follow = async () => {
    for (let i = 0; i < 90; i++) {
      await new Promise((r) => setTimeout(r, 4000));
      const fresh = await api(`/api/games/${encodeURIComponent(gid)}/improve`).catch(() => null);
      if (fresh && !fresh.running) { if (state.view === "improve" && location.hash === improveHref(gid)) viewImprove(gid); return; }
    }
  };
  if (s.running) follow();
  document.getElementById("imp-review").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try { await api(`/api/games/${encodeURIComponent(gid)}/improve/review`, { method: "POST" }); }
    catch (err) { toast(err.message); e.target.disabled = false; return; }
    document.getElementById("imp-status").innerHTML = `<div class="sync-line"><span class="spinner" aria-hidden="true"></span> Reviewing deaths…</div>`;
    follow();
  });
}
