"use strict";
// A game's page: its plugins' panels, modes, sessions, notes and the coach box.

// ---------------- game page ----------------

function cell(c) {
  if (c && typeof c === "object") {
    if ("strip" in c) {  // a match's rounds: filled = won, outlined = lost, gap at the side switch
      return `<span class="strip">${c.strip.map((r, i, a) => `${i && a[i - 1].s !== r.s ? '<i class="half"></i>' : ""}<b class="${r.w ? "w" : "l"}" title="${esc(r.t)}"></b>`).join("")}</span>`;
    }
    if ("ts" in c) return `<span title="${esc(new Date(c.ts * 1000).toLocaleString())}">${ago(c.ts)}</span>`;
    const icon = safeUrl(c.icon) ? `<img src="${esc(c.icon)}" alt="" loading="lazy">` : "";
    const cls = c.tone === "good" ? "good" : c.tone === "bad" ? "bad" : "";
    return `<span class="ic ${cls}">${icon}${esc(c.text)}</span>`;
  }
  return esc(c ?? "");
}

function achList(items, kind) {
  const li = (a) => {
    const secret = kind === "locked" && a.hidden;
    const meta = kind === "unlocked" ? (a.unlock_ts ? `Unlocked ${ago(a.unlock_ts)}` : "Unlocked") : "";
    const pct = a.pct != null ? `${a.pct}% of players` : "";
    return `<li class="${secret ? "secret" : ""}" ${secret ? 'title="Secret achievement. Click to reveal."' : ""}>
      ${safeUrl(a.icon_url) ? `<img src="${esc(a.icon_url)}" alt="" loading="lazy">` : `<span class="ph"></span>`}
      <div><div class="n">${esc(a.name)}</div><div class="d">${esc(a.desc || (a.hidden ? "Secret achievement" : ""))}</div>
      <div class="m">${[meta, pct].filter(Boolean).join(", ")}</div></div></li>`;
  };
  return `<ul class="ach" data-kind="${kind}">${items.slice(0, 6).map(li).join("")}</ul>
    ${items.length > 6 ? `<button class="linkish" data-more="${kind}">Show all ${items.length}</button><ul class="ach" hidden data-rest="${kind}">${items.slice(6).map(li).join("")}</ul>` : ""}`;
}

function panelHtml(p) {
  const s = p.sync;
  const syncLine = s ? `<div class="sync-line ${s.ok ? "" : "err"}">${s.ok ? `Synced ${ago(s.ts)}: ${esc(s.msg)}` : `Last sync ${ago(s.ts)} failed: ${esc(s.msg)}`}</div>` : "";
  const tiles = (p.tiles || []).map((t) => `<div class="tile"><span class="label">${esc(t.label)}</span>
      <span class="value">${safeUrl(t.icon) ? `<img src="${esc(t.icon)}" alt="">` : ""}${esc(t.value)}</span>
      ${t.sub ? `<span class="s">${typeof t.sub === "object" ? cell(t.sub) : esc(t.sub)}</span>` : ""}
      ${t.progress != null ? `<div class="progress" role="progressbar" aria-valuenow="${Math.round(t.progress * 100)}" aria-valuemin="0" aria-valuemax="100"><i style="width:${t.progress * 100}%"></i></div>` : ""}</div>`).join("");
  const tables = (p.tables || []).filter((t) => t.rows.length).map((t) => `<div class="table-wrap"><h3>${esc(t.title)}</h3>
      <table><thead><tr>${t.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${t.rows.map((r, i) => `<tr${t.links ? ` class="rowlink" data-href="${esc(t.links[i])}" tabindex="0" title="${esc(t.link_title || "Open match")}"` : ""}>${r.map((c) => `<td>${cell(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`).join("");
  const ach = p.achievements ? `<div class="ach-cols">
      <div><h3>Recently unlocked</h3>${p.achievements.unlocked.length ? achList(p.achievements.unlocked, "unlocked") : '<p class="muted">None yet.</p>'}</div>
      <div><h3>Most players get next</h3>${p.achievements.locked.length ? achList(p.achievements.locked, "locked") : '<p class="muted">All unlocked. Nice.</p>'}</div></div>` : "";
  const dmap = p.death_map && p.death_map.maps.length ? deathMapHtml(p.death_map) : "";
  const bars = (p.bars || []).filter((b) => b.items.length).map(barsHtml).join("");
  const timeline = p.timeline ? `<div class="timeline" data-timeline='${esc(JSON.stringify(p.timeline))}'></div>` : "";
  const link = p.link && safeUrl(p.link.url)  // an outside page the panel comes from (League: OP.GG)
    ? `<a class="linkish" style="margin:0" href="${esc(p.link.url)}" target="_blank" rel="noopener noreferrer">${esc(p.link.text || "Open")}</a>` : "";
  return `<div class="panel"><div class="section-head"><h2>${esc(p.title)}</h2>${link}</div>${syncLine}
    ${tiles ? `<div class="tiles">${tiles}</div>` : ""}${(p.notes || []).map((n) => `<p class="note">${esc(n)}</p>`).join("")}${bars}${timeline}${ach}${dmap}${tables}</div>`;
}

const modeKey = (gid) => `gt.mode.${gid}`;
function savedMode(gid) { try { return localStorage.getItem(modeKey(gid)); } catch { return null; } }
function saveMode(gid, mode) { try { localStorage.setItem(modeKey(gid), mode); } catch { /* private window */ } }
const gameUrl = (gid, mode) => `/api/games/${encodeURIComponent(gid)}${mode ? `?mode=${encodeURIComponent(mode)}` : ""}`;

function modeBarHtml(d) {
  if ((d.modes || []).length < 2) return "";
  return `<div class="mode-bar" role="group" aria-label="Game mode"><span class="label">Mode</span>
    <div class="chips">${d.modes.map((m) => `<button class="chip" type="button" data-mode="${esc(m.key)}" aria-pressed="${m.key === d.mode}">${esc(m.label)}<span class="muted">${m.count}</span></button>`).join("")}</div></div>`;
}

async function viewGame(gid) {
  state.view = "game";
  const nav = state.nav = (state.nav || 0) + 1;
  $app.innerHTML = `<p class="empty">Loading…</p>`;
  let d;
  try { d = await api(gameUrl(gid, savedMode(gid))); }
  catch (e) { $app.innerHTML = `<p class="empty">${esc(e.message)}. <a href="#/library">Back to the library</a></p>`; return; }
  if (!state.settings) state.settings = await api("/api/settings").catch(() => ({}));
  const g = d.game;
  const competitive = d.competitive;  // from the game's plugins
  const presets = competitive
    ? [["improve", "How can I improve?"], ["session", "Recap my recent sessions"], ["story", "What should I work towards?"]]
    : [["story", "Where am I, and what's next?"], ["session", "Recap where I left off"]];
  const spoiler = state.settings.spoiler_level || "light";
  const current = d.coach.filter((c) => (c.gen || 0) === (d.coach_gen || 0)).reverse();  // oldest first
  const earlier = d.coach.filter((c) => (c.gen || 0) !== (d.coach_gen || 0));

  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub">${esc(SOURCES[g.source] || g.source)}${g.installed ? "" : ", not installed"}${d.playing ? ", playing now" : ""}</div>
      <h1>${esc(g.name)}</h1>
      <div class="facts">
        <div><b>${hours(g.total_sec)}</b><span>Total played</span></div>
        <div><b>${hours(g.tracked_sec)}</b><span>Tracked here</span></div>
        <div><b>${g.session_count}</b><span>Sessions</span></div>
        <div><b>${g.last_played ? ago(g.last_played) : "Never"}</b><span>Last played</span></div>
      </div>
      <div class="actions">
        ${d.panels.length ? `<button class="btn primary" id="sync">Sync stats now</button>` : ""}
        <button class="btn" id="hide">${g.hidden ? "Show in library" : "Hide from library"}</button>
        <button class="btn" id="track">${g.tracked ? "Stop tracking" : "Track this game"}</button>
        <button class="btn" id="set-cover">Set cover image</button>
        ${g.custom ? `<button class="btn" id="remove">Remove game</button>` : ""}
      </div>
    </section>
    <div class="game-grid">
      <div class="stack">
        ${d.tips ? `<div id="tips-panel">${tipsPanelHtml(gid, d.tips)}</div>` : ""}
        ${modeBarHtml(d)}
        <div class="stack" id="panels">${d.panels.length ? d.panels.map(panelHtml).join("") : `<div class="panel"><p class="muted" style="margin:0">No stat source for this game yet: playtime and sessions are still tracked, and the coach can work from your notes.</p></div>`}</div>
        <div id="improve-panel">${improvePanelHtml(gid, d.improve)}</div>
        <div id="guides-panel">${guidesPanelHtml(gid, d.kb)}</div>
        <div class="panel">
          <div class="section-head"><h2>Sessions</h2><span>${d.sessions.length ? `${d.sessions.length} tracked` : ""}</span></div>
          ${d.sessions.length ? `<div class="table-wrap" style="margin-top:0"><table><thead><tr><th>Day</th><th>Time</th><th>Length</th></tr></thead><tbody>
            ${d.sessions.slice(0, 25).map((s) => `<tr><td>${dayLabel(dayKey(s.start_ts))}</td><td>${timeOfDay(s.start_ts)} to ${timeOfDay(s.end_ts)}</td><td>${dur(s.end_ts - s.start_ts)}</td></tr>`).join("")}
            </tbody></table></div>` : `<p class="muted" style="margin:0">Play it once and sessions start showing up here.</p>`}
        </div>
      </div>
      <aside class="coach-dock">
        <div class="panel coach">
          <div class="coach-head">
            <div class="section-head" style="margin:0"><h2>Coach</h2><span class="coach-links">
              <a class="linkish" style="margin:0" href="${current.length ? chatHref(gid, d.coach_gen || 0) : `#/chat/new/${encodeURIComponent(gid)}`}">Open in chat</a>
              ${current.length ? `<button class="linkish" id="new-convo" style="margin:0">New conversation</button>` : ""}</span></div>
            <p class="sub">An agent that reads all your data for this game and remembers what it learns about you.</p>
          </div>
          <div class="coach-scroll" id="coach-scroll">
            ${earlier.length ? `<details class="history"><summary>Earlier conversations (${earlier.length} answers)</summary>${earlier.map(turnHtml).join("")}</details>` : ""}
            <div class="thread" id="thread">${current.map(turnHtml).join("")}</div>
            ${current.length ? "" : `<p class="muted coach-empty">Pick a starter below or ask your own question.</p>`}
            <div id="answer"></div>
          </div>
          <div class="coach-compose">
            <div class="presets">${presets.map(([k, l]) => `<button class="btn" data-preset="${k}">${esc(l)}</button>`).join("")}</div>
            <form id="ask">
              <div class="row"><input type="text" id="question" placeholder="${current.length ? "Ask a follow-up" : `Ask anything about ${esc(g.name)}`}" aria-label="Question for the coach">
                <select id="spoiler" aria-label="Spoilers">
                  <option value="none">No spoilers</option><option value="light">Light spoilers</option><option value="full">Spoilers OK</option>
                </select>
                <button class="btn primary" type="submit">Ask</button></div>
            </form>
            <details class="notes"><summary>Your notes${g.notes ? "" : ": tell the coach where you are"}</summary>
              <textarea id="notes" placeholder="e.g. Just finished the heist, siding with Panam, level 22 netrunner build">${esc(g.notes)}</textarea>
              <button class="btn" id="save-notes" style="margin-top:8px">Save notes</button>
            </details>
          </div>
        </div>
      </aside>
    </div>`;
  setBg(document.getElementById("banner"), art(g).hero);
  document.getElementById("spoiler").value = spoiler;
  const coachScroll = document.getElementById("coach-scroll");
  const showTurn = (el) => { if (el) coachScroll.scrollTop = el.offsetTop - 8; };
  showTurn(document.getElementById("thread").lastElementChild);
  wireAchievements();
  wireGuidesPanel(gid);
  wireTipsPanel(gid, nav, d.tips);
  let mode = d.mode;
  $app.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.mode === mode) return;
    mode = b.dataset.mode;
    saveMode(gid, mode);
    $app.querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    const box = document.getElementById("panels");
    box.classList.add("loading");
    try {
      const fresh = await api(gameUrl(gid, mode));
      if (state.view !== "game" || mode !== fresh.mode) return;
      d.panels = fresh.panels;
      box.innerHTML = fresh.panels.map(panelHtml).join("");
      wireAchievements();
    } catch (e) { toast(e.message); }
    finally { box.classList.remove("loading"); }
  }));

  const ask = async (preset) => {
    const input = document.getElementById("question");
    const q = input.value.trim();
    const out = document.getElementById("answer");
    const buttons = $app.querySelectorAll(".coach .btn");
    buttons.forEach((b) => (b.disabled = true));
    input.value = "";  // the question moves into the thread while the coach works
    out.innerHTML = coachThinkingHtml(q || (presets.find(([k]) => k === preset) || [])[1], "The coach is going through your data. This can take a minute or two.");
    document.querySelector(".coach-empty")?.remove();
    coachScroll.scrollTop = coachScroll.scrollHeight;
    try {
      const r = await api(`/api/games/${encodeURIComponent(gid)}/coach`, {
        method: "POST", body: { preset: preset || (q ? "custom" : "auto"), question: q, spoiler: document.getElementById("spoiler").value } });
      if (state.nav !== nav) return;  // left the page: the answer is saved and shows when you come back
      const watching = onScreen(out);
      out.innerHTML = "";
      document.getElementById("thread").insertAdjacentHTML("beforeend", turnHtml({ question: r.question, content: r.content, ts: Date.now() / 1000, model: r.model }));
      input.placeholder = "Ask a follow-up";
      showTurn(document.getElementById("thread").lastElementChild);
      // On narrow screens the box isn't pinned, so its top (where the answer starts) can be above the screen.
      if (watching && coachScroll.getBoundingClientRect().top < (document.querySelector(".topbar")?.offsetHeight || 0)) {
        coachScroll.scrollIntoView({ block: "start", behavior: scrollMotion() });
      }
    } catch (e) {
      if (state.nav !== nav) return;
      out.innerHTML = errorHtml(e.message);
      if (q && !input.value) input.value = q;  // give the question back to retry
    } finally {
      if (state.nav === nav) buttons.forEach((b) => (b.disabled = false));
    }
  };
  if (d.coach_status && d.coach_status.error) document.getElementById("answer").innerHTML = errorHtml(d.coach_status.error);
  else if (d.coach_status) {  // asked on an earlier visit and still being written
    const buttons = $app.querySelectorAll(".coach .btn");
    buttons.forEach((b) => (b.disabled = true));
    document.getElementById("answer").innerHTML = coachThinkingHtml(d.coach_status.question, "The coach is going through your data. This can take a minute or two.");
    coachScroll.scrollTop = coachScroll.scrollHeight;
    waitForCoach(gid, d.coach_gen || 0, nav, (t) => {
      document.getElementById("thread").innerHTML = t.turns.map(turnHtml).join("");
      document.getElementById("answer").innerHTML = t.status && t.status.error ? errorHtml(t.status.error) : "";
      document.querySelector(".coach-empty")?.remove();
      buttons.forEach((b) => (b.disabled = false));
      showTurn(document.getElementById("thread").lastElementChild);
    });
  }
  $app.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => { document.getElementById("question").value = ""; ask(b.dataset.preset); }));
  document.getElementById("ask").addEventListener("submit", (e) => { e.preventDefault(); ask(); });
  document.getElementById("new-convo")?.addEventListener("click", async () => {
    await api(`/api/games/${encodeURIComponent(gid)}/coach/new`, { method: "POST" });
    toast("New conversation started. The coach keeps what it learned about you.");
    viewGame(gid);
  });

  document.getElementById("save-notes").addEventListener("click", async () => {
    await api(`/api/games/${encodeURIComponent(gid)}`, { method: "POST", body: { notes: document.getElementById("notes").value } });
    toast("Notes saved");
  });
  document.getElementById("hide").addEventListener("click", async () => {
    await api(`/api/games/${encodeURIComponent(gid)}`, { method: "POST", body: { hidden: g.hidden ? 0 : 1 } });
    toast(g.hidden ? "Back in your library" : "Hidden from your library");
    viewGame(gid);
  });
  document.getElementById("track").addEventListener("click", async () => {
    await api(`/api/games/${encodeURIComponent(gid)}`, { method: "POST", body: { tracked: g.tracked ? 0 : 1 } });
    toast(g.tracked ? "Tracking stopped for this game" : "Tracking this game");
    viewGame(gid);
  });
  document.getElementById("set-cover").addEventListener("click", async () => {
    const cur = (g.art_override || {}).cover || "";
    const url = prompt("Paste a link to a cover image (portrait works best). Leave it empty to go back to the automatic art.", cur);
    if (url === null) return;
    try {
      await api(`/api/games/${encodeURIComponent(gid)}`, { method: "POST", body: { cover_url: url.trim() } });
      toast(url.trim() ? "Cover updated" : "Back to automatic art");
      viewGame(gid);
    } catch (e) { toast(e.message); }
  });
  document.getElementById("remove")?.addEventListener("click", async () => {
    if (!confirm(`Remove ${g.name}? Its play history stays in the database.`)) return;
    await api(`/api/games/${encodeURIComponent(gid)}`, { method: "DELETE" });
    location.hash = "#/library";
  });
  document.getElementById("sync")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "Syncing…";
    const before = JSON.stringify(d.panels.map((p) => p.sync));
    const r = await api(`/api/games/${encodeURIComponent(gid)}/sync`, { method: "POST" });
    if (!r.agent_online) { toast("Your gaming PC is offline. Sync runs when it reconnects."); btn.disabled = false; btn.textContent = "Sync stats now"; return; }
    for (let i = 0; i < 20; i++) {
      await new Promise((res) => setTimeout(res, 3000));
      if (state.view !== "game") return;
      const fresh = await api(gameUrl(gid, mode));
      if (JSON.stringify(fresh.panels.map((p) => p.sync)) !== before) {
        document.getElementById("panels").innerHTML = fresh.panels.map(panelHtml).join("");
        wireAchievements();
        break;
      }
    }
    btn.disabled = false;
    btn.textContent = "Sync stats now";
  });
}

function turnHtml(c) {
  return `<div class="turn"><div class="q"><span>${esc(c.question)}</span><time>${ago(c.ts)}</time></div>
    <div class="answer">${md(c.content)}</div>${c.model ? `<div class="via">${esc(c.model)}</div>` : ""}</div>`;
}
