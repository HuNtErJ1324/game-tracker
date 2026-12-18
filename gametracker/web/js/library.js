"use strict";
// The Library page.

// ---------------- library ----------------

async function viewLibrary() {
  state.view = "library";
  $app.innerHTML = `<p class="empty">Loading your library…</p>`;
  const { games } = await api("/api/games");
  const f = state.lib;
  const sources = [...new Set(games.map((g) => g.source))];
  const draw = () => {
    let list = games.filter((g) => (f.hidden || !g.hidden) && (f.source === "all" || g.source === f.source)
      && (!f.q || g.name.toLowerCase().includes(f.q.toLowerCase())));
    if (f.sort === "playtime") list.sort((a, b) => b.total_sec - a.total_sec);
    else if (f.sort === "name") list.sort((a, b) => a.name.localeCompare(b.name));
    else list.sort((a, b) => (b.last_played || 0) - (a.last_played || 0));
    document.getElementById("shelf").innerHTML = list.length ? list.map(coverHtml).join("")
      : `<p class="empty" style="grid-column:1/-1">No games match. Clear the search or pick another launcher.</p>`;
  };
  const hiddenCount = games.filter((g) => g.hidden).length;
  $app.innerHTML = `<div class="toolbar">
      <h2>Library <span class="muted" style="font-size:1rem">${games.filter((g) => !g.hidden).length} games</span></h2>
      <input type="search" id="q" placeholder="Search games" aria-label="Search games" value="${esc(f.q)}">
      <select id="sort" aria-label="Sort by">
        <option value="recent">Recently played</option><option value="playtime">Most played</option><option value="name">Name</option>
      </select>
    </div>
    <div class="toolbar" style="margin-top:-6px">
      <div class="chips" role="group" aria-label="Launcher">
        ${["all", ...sources].map((s) => `<button class="chip" data-src="${s}" aria-pressed="${f.source === s}">${s === "all" ? "All" : esc(SOURCES[s] || s)}</button>`).join("")}
      </div>
      ${hiddenCount ? `<label class="check" style="margin:0 0 0 auto"><input type="checkbox" id="showhidden" ${f.hidden ? "checked" : ""}> Show ${hiddenCount} hidden</label>` : ""}
    </div>
    <div class="shelf" id="shelf"></div>`;
  document.getElementById("sort").value = f.sort;
  document.getElementById("q").addEventListener("input", (e) => { f.q = e.target.value; draw(); });
  document.getElementById("sort").addEventListener("change", (e) => { f.sort = e.target.value; draw(); });
  document.getElementById("showhidden")?.addEventListener("change", (e) => { f.hidden = e.target.checked; draw(); });
  $app.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
    f.source = c.dataset.src;
    $app.querySelectorAll(".chip").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
    draw();
  }));
  draw();
}
