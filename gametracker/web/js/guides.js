"use strict";
// The guides knowledge base page.

// ---------------- Guides knowledge base ----------------

const guidesHref = (gid) => `#/guides/${encodeURIComponent(gid)}`;
const ytLink = (vid, t) => `https://youtu.be/${encodeURIComponent(vid)}${t ? `?t=${Math.floor(t)}` : ""}`;

function kbStatus(k) {
  if (k.running) return `<div class="sync-line"><span class="spinner" aria-hidden="true"></span> Finding and reading guides. This takes a minute or two.</div>`;
  const r = k.run;
  if (!r || !r.ts) return "";
  return `<div class="sync-line ${r.ok ? "" : "err"}">${r.ok ? `Updated ${ago(r.ts)}: ` : `Last update ${ago(r.ts)} failed: `}${esc(r.msg)}</div>`;
}

function kbSetupHint(k) {
  if (!k.ready) return `Add your Claude API key in <a href="#/settings">Settings</a> to build guide notes.`;
  if (!k.search) return `Add a YouTube API key in <a href="#/settings">Settings</a> and the tracker will find guides for this game every week. You can also paste a video link on the knowledge base page.`;
  return "";
}

function guidesPanelHtml(gid, k) {
  if (!k) return "";
  const hint = kbSetupHint(k);
  return `<div class="panel">
    <div class="section-head"><h2>Guides</h2><a class="linkish" style="margin:0" href="${guidesHref(gid)}">Open knowledge base</a></div>
    ${kbStatus(k)}
    ${k.notes ? `<p class="sub">${k.notes} notes on ${k.topics} topics from ${k.videos} guide${k.videos === 1 ? "" : "s"}. Latest:</p>
      <ul class="kb-recent">${k.recent.map((n) => `<li><a href="${guidesHref(gid)}"><span class="kb-topic-tag">${esc(n.topic)}</span>${esc(n.title)}</a></li>`).join("")}</ul>`
      : `<p class="sub">No guide notes yet.${hint ? "" : " Find some now, or they'll come with the weekly update."}</p>`}
    ${hint ? `<p class="note">${hint}</p>` : ""}
    ${k.ready && k.search ? `<button class="btn" type="button" data-kb-refresh ${k.running ? "disabled" : ""}>Find new guides</button>` : ""}
  </div>`;
}

async function startGuides(gid, urls) {
  await api(`/api/games/${encodeURIComponent(gid)}/kb/refresh`, { method: "POST", body: urls ? { urls } : {} });
}

async function waitForGuides(gid, onUpdate) {  // poll until the run finishes, then hand back the fresh data
  for (let i = 0; i < 150; i++) {
    await new Promise((r) => setTimeout(r, 4000));
    const k = await api(`/api/games/${encodeURIComponent(gid)}/kb`).catch(() => null);
    if (!k) continue;
    if (!k.summary.running) { onUpdate(k); return k; }
  }
  return null;
}

function wireGuidesPanel(gid) {
  const box = document.getElementById("guides-panel");
  const btn = box?.querySelector("[data-kb-refresh]");
  const follow = () => waitForGuides(gid, (k) => {
    if (state.view === "game" && document.getElementById("guides-panel") === box) { box.innerHTML = guidesPanelHtml(gid, k.summary); wireGuidesPanel(gid); }
  });
  if (btn?.disabled) follow();
  btn?.addEventListener("click", async () => {
    btn.disabled = true;
    try { await startGuides(gid); } catch (e) { toast(e.message); btn.disabled = false; return; }
    const k = await api(`/api/games/${encodeURIComponent(gid)}/kb`);
    box.innerHTML = guidesPanelHtml(gid, k.summary);
    wireGuidesPanel(gid);
  });
}

const kbState = { q: "", topic: "" };

async function viewGuides(gid) {
  state.view = "guides";
  $app.innerHTML = `<p class="empty">Loading…</p>`;
  let k;
  try { k = await api(`/api/games/${encodeURIComponent(gid)}/kb`); }
  catch (e) { $app.innerHTML = `<p class="empty">${esc(e.message)}. <a href="#/library">Back to the library</a></p>`; return; }
  if (state.view !== "guides") return;
  const s = k.summary, vids = Object.fromEntries(k.videos.map((v) => [v.video_id, v]));
  const topics = Object.entries(k.notes.reduce((a, n) => ({ ...a, [n.topic]: (a[n.topic] || 0) + 1 }), {})).sort((a, b) => b[1] - a[1]);
  if (kbState.gid !== gid) Object.assign(kbState, { gid, q: "", topic: "" });
  const hint = kbSetupHint(s);
  const used = k.videos.filter((v) => v.status === "used").length;

  $app.innerHTML = `<section class="banner" id="banner">
      <div class="sub"><a href="${gameHref(gid)}">${esc(k.game.name)}</a>, guides knowledge base</div>
      <h1>Guides</h1>
      <div class="facts">
        <div><b>${k.notes.length}</b><span>Notes</span></div>
        <div><b>${topics.length}</b><span>Topics</span></div>
        <div><b>${used}</b><span>Guides read</span></div>
        <div><b>${k.videos.length - used}</b><span>Skipped</span></div>
      </div>
      <div class="actions">
        ${s.ready && s.search ? `<button class="btn primary" id="kb-refresh" ${s.running ? "disabled" : ""}>Find new guides</button>` : ""}
        <form id="kb-add" class="kb-add"><input type="text" id="kb-url" placeholder="Paste a YouTube guide link" aria-label="YouTube link to add">
          <button class="btn" type="submit" ${s.ready ? "" : "disabled"}>Add guide</button></form>
      </div>
    </section>
    <div id="kb-status">${kbStatus(s)}${hint ? `<p class="note">${hint}</p>` : ""}</div>
    ${k.notes.length ? `<div class="kb-controls">
      <input type="search" id="kb-q" placeholder="Search notes" aria-label="Search notes" value="${esc(kbState.q)}">
      <div class="chips" role="group" aria-label="Topic">${[["", `All <span class="muted">${k.notes.length}</span>`], ...topics.map(([t, n]) => [t, `${esc(t)} <span class="muted">${n}</span>`])]
        .map(([t, l]) => `<button class="chip" type="button" data-topic="${esc(t)}" aria-pressed="${t === kbState.topic}">${l}</button>`).join("")}</div>
    </div>` : ""}
    <div id="kb-notes" class="stack"></div>
    ${k.videos.length ? `<section class="panel"><div class="section-head"><h2>Guides looked at</h2></div>
      <div class="table-wrap" style="margin-top:0"><table><thead><tr><th>When</th><th>Video</th><th>Channel</th><th>Length</th><th>Result</th></tr></thead><tbody>
      ${k.videos.map((v) => {
        const n = k.notes.filter((x) => x.video_id === v.video_id).length;
        return `<tr><td>${ago(v.ts)}</td><td class="kb-vid"><a href="${ytLink(v.video_id)}" target="_blank" rel="noopener noreferrer">${esc(v.title || v.video_id)}</a></td>
          <td>${esc(v.channel || "")}</td><td>${v.duration ? mmss(v.duration) : "–"}</td>
          <td class="kb-why"><span class="${v.status === "used" ? "good" : "muted"}">${v.status === "used" ? `${n} note${n === 1 ? "" : "s"}` : "Skipped"}</span>${v.reason ? `: ${esc(v.reason)}` : ""}</td></tr>`;
      }).join("")}</tbody></table></div></section>` : ""}`;
  setBg(document.getElementById("banner"), safeUrl(k.game.hero));

  const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };
  const noteHtml = (n) => {
    const v = vids[n.video_id] || {};
    const src = n.video_id
      ? `<a href="${ytLink(n.video_id, n.t)}" target="_blank" rel="noopener noreferrer">Watch at ${mmss(n.t)}</a>
        <span title="${esc(v.title || "")}">${esc(v.channel || "")}${v.title ? `, ${esc(v.title)}` : ""}</span>`
      : `<span>Saved by your coach${safeUrl(n.source) ? `, from <a href="${esc(n.source)}" target="_blank" rel="noopener noreferrer">${esc(hostOf(n.source))}</a>` : ""}</span>`;
    return `<article class="kb-note"><h3>${esc(n.title)}</h3>
      <div class="answer">${md(n.points.map((p) => `- ${p}`).join("\n"))}</div>
      <div class="kb-src">${src}
        <button class="linkish" type="button" data-del="${n.id}">Remove</button></div></article>`;
  };
  const renderNotes = () => {
    const q = kbState.q.trim().toLowerCase();
    const shown = k.notes.filter((n) => (!kbState.topic || n.topic === kbState.topic)
      && (!q || `${n.topic} ${n.title} ${n.points.join(" ")}`.toLowerCase().includes(q)));
    const groups = {};
    shown.forEach((n) => (groups[n.topic] = groups[n.topic] || []).push(n));
    document.getElementById("kb-notes").innerHTML = shown.length
      ? Object.entries(groups).sort((a, b) => b[1].length - a[1].length).map(([t, ns]) => `<section class="panel kb-group">
          <div class="section-head"><h2>${esc(t)}</h2><span>${ns.length} note${ns.length === 1 ? "" : "s"}</span></div>
          <div class="kb-grid">${ns.map(noteHtml).join("")}</div></section>`).join("")
      : `<div class="panel"><p class="muted" style="margin:0">${k.notes.length ? "No notes match." : "No notes yet. Find guides above, or paste a link to a guide you like."}</p></div>`;
    document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      try { await api(`/api/games/${encodeURIComponent(gid)}/kb/notes/${b.dataset.del}`, { method: "DELETE" }); }
      catch (e) { toast(e.message); return; }
      k.notes = k.notes.filter((n) => String(n.id) !== b.dataset.del);
      renderNotes();
    }));
  };
  renderNotes();

  document.getElementById("kb-q")?.addEventListener("input", (e) => { kbState.q = e.target.value; renderNotes(); });
  document.querySelectorAll("[data-topic]").forEach((c) => c.addEventListener("click", () => {
    kbState.topic = c.dataset.topic;
    document.querySelectorAll("[data-topic]").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
    renderNotes();
  }));
  const follow = () => {
    document.getElementById("kb-status").innerHTML = kbStatus({ ...s, running: true });
    waitForGuides(gid, () => { if (state.view === "guides" && location.hash === guidesHref(gid)) viewGuides(gid); });
  };
  if (s.running) follow();
  document.getElementById("kb-refresh")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    try { await startGuides(gid); follow(); } catch (err) { toast(err.message); e.target.disabled = false; }
  });
  document.getElementById("kb-add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = document.getElementById("kb-url").value.trim();
    if (!url) return;
    try { await startGuides(gid, [url]); document.getElementById("kb-url").value = ""; follow(); }
    catch (err) { toast(err.message); }
  });
}
