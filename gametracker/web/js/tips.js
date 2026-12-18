"use strict";
// The tips section on a game's page: what to work on right now, rewritten after each match, session or stats change.
// While the page is open it checks back every so often, so a match you just played shows up without a reload.

const tipsBusy = (t) => !!(t && (t.running || t.queued));

function tipLinkText(url) {
  let host = "";
  try { host = new URL(url).hostname.replace(/^www\./, ""); } catch { /* not a full link */ }
  if (/(^|\.)(youtube\.com|youtu\.be)$/.test(host)) return "Watch the guide";
  if (/(^|\.)op\.gg$/.test(host)) return "See it on OP.GG";
  return "Open the guide";
}

function tipsStatusHtml(t) {
  let line;
  if (t.running) line = `<span class="spinner" aria-hidden="true"></span> ${t.ts ? "Updating with your latest data…" : "Writing your first tips from your data. This takes a minute."}`;
  else if (t.queued) line = `<span class="spinner" aria-hidden="true"></span> New data came in. Updating shortly…`;
  else {
    const bits = [];
    if (t.ts) bits.push(`Updated ${ago(t.ts)}${t.why ? `, ${esc(t.why)}` : ""}`);
    if (t.waiting === "playing") bits.push("next update when this session ends");
    line = bits.join(". ");
  }
  const err = t.error && !tipsBusy(t) ? `<div class="sync-line err">${t.ts ? "The last update failed" : "Couldn't write tips"}: ${esc(t.error)}</div>` : "";
  return `<div class="tips-status">${line ? `<div class="sync-line" role="status">${line}</div>` : ""}${err}</div>`;
}

function tipsPanelHtml(gid, t) {
  if (!t) return "";
  const next = t.competitive ? "Next game" : "Next time";
  let body = "";
  if (t.tips.length) {
    body = `${t.headline ? `<p class="tips-headline">${esc(t.headline)}</p>` : ""}
      <ol class="tip-list">${t.tips.map((x, i) => `<li class="tip">
        <span class="tip-n" aria-hidden="true">${String(i + 1).padStart(2, "0")}</span>
        <div class="tip-body">
          <div class="tip-meta">${x.area ? `<span>${esc(x.area)}</span>` : ""}${x.status === "new" ? `<span class="tip-status new">New</span>` : x.status === "improving" ? `<span class="tip-status improving">Improving</span>` : ""}</div>
          <h3>${esc(x.title)}</h3>
          <p class="tip-why">${esc(x.why)}</p>
          <p class="tip-how"><b>${next}:</b> ${esc(x.how)}</p>
          <div class="tip-foot">${safeUrl(x.link) ? `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${tipLinkText(x.link)}</a>` : ""}
            <button class="linkish" type="button" data-tip-dismiss="${esc(x.title)}">Not useful</button></div>
        </div></li>`).join("")}</ol>
      ${t.strengths.length ? `<div class="tips-extra"><h3>Keep doing</h3><ul>${t.strengths.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></div>` : ""}
      ${t.cleared.length ? `<details class="tips-cleared"><summary>Dropped in this update (${t.cleared.length})</summary>
        <ul>${t.cleared.map((c) => `<li><b>${esc(c.title)}</b>: ${esc(c.why)}</li>`).join("")}</ul></details>` : ""}`;
  } else if (!t.ready) {
    body = `<p class="note">Add your Claude API key in <a href="#/settings">Settings</a> and tips for this game show up here, rewritten after every match or session.</p>`;
  } else if (!tipsBusy(t)) {
    body = !t.has_data ? `<p class="sub">Play it with the tracker running, or tell the coach where you are in your notes, and tips show up here.</p>`
      : !t.auto ? `<p class="sub">Automatic tips are off in <a href="#/settings">Settings</a>. Refresh to get a set now.</p>`
        : `<p class="sub">No tips yet. Refresh to write some now.</p>`;
  }
  return `<div class="panel tips"><div class="section-head"><h2>${t.competitive ? "Improvement tips" : "Tips"}</h2>
      ${t.ready ? `<button class="linkish" style="margin:0" type="button" data-tips-refresh ${tipsBusy(t) ? "disabled" : ""}>Refresh</button>` : ""}</div>
    ${tipsStatusHtml(t)}${body}</div>`;
}

function wireTipsPanel(gid, nav, initial) {
  const box = document.getElementById("tips-panel");
  if (!box || !initial) return;
  let t = initial;
  const url = `/api/games/${encodeURIComponent(gid)}/tips`;
  const shape = (x) => JSON.stringify([x.ts, x.running, x.queued, x.error, x.tips.map((y) => y.title)]);
  const render = (fresh) => {
    if (shape(fresh) === shape(t) && box.firstElementChild) {  // only the "updated ... ago" line moved: keep the rest as it is
      box.querySelector(".tips-status").outerHTML = tipsStatusHtml(fresh);
    } else box.innerHTML = tipsPanelHtml(gid, fresh);
    t = fresh;
  };
  const alive = () => state.view === "game" && state.nav === nav && box.isConnected;

  box.addEventListener("click", async (e) => {
    const refresh = e.target.closest("[data-tips-refresh]");
    const drop = e.target.closest("[data-tip-dismiss]");
    if (refresh) {
      refresh.disabled = true;
      try { render(await api(`${url}/refresh`, { method: "POST" })); }
      catch (err) { toast(err.message); refresh.disabled = false; }
    } else if (drop) {
      drop.disabled = true;
      try {
        render(await api(`${url}/dismiss`, { method: "POST", body: { title: drop.dataset.tipDismiss } }));
        toast("Dismissed. It won't be suggested again.");
      } catch (err) { toast(err.message); drop.disabled = false; }
    }
  });

  // Every 4 s while an update is being written, every minute or so otherwise (new matches start one on the server).
  (async () => {
    for (let tick = 1; ; tick++) {
      await new Promise((r) => setTimeout(r, 4000));
      if (!alive()) return;
      if (document.hidden || (!tipsBusy(t) && tick % 15)) continue;
      const fresh = await api(url).catch(() => null);
      if (fresh && alive()) render(fresh);
    }
  })();
}
