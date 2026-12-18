"use strict";
// The router, and what starts the app.

// ---------------- router ----------------

async function route() {
  const nav = state.nav = (state.nav || 0) + 1;
  hideTip();
  fitChat();  // keeps --topbar-h current for sticky bars
  const h = location.hash || "#/";
  const name = h.startsWith("#/library") || h.startsWith("#/game/") || h.startsWith("#/match/") || h.startsWith("#/hero/") || h.startsWith("#/guides/") || h.startsWith("#/improve/") ? "library"
    : h.startsWith("#/chat") ? "chat" : h.startsWith("#/settings") ? "settings" : "overview";
  document.body.classList.toggle("chat-mode", name === "chat");
  document.querySelectorAll("[data-nav]").forEach((a) => (a.dataset.nav === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  try {
    if (h.startsWith("#/game/")) await viewGame(decodeURIComponent(h.slice(7)));
    else if (h.startsWith("#/match/")) await viewMatch(decodeURIComponent(h.slice(8)));
    else if (h === "#/chat" || h.startsWith("#/chat/")) await viewChat(h.slice(7));
    else if (h.startsWith("#/guides/")) await viewGuides(decodeURIComponent(h.slice(9)));
    else if (h.startsWith("#/improve/")) await viewImprove(decodeURIComponent(h.slice(10)));
    else if (h.startsWith("#/hero/")) {
      const [g, k] = h.slice(7).split("/");
      await viewDetail(decodeURIComponent(g), decodeURIComponent(k || ""));
    }
    else if (h === "#/library") await viewLibrary();
    else if (h === "#/settings") await viewSettings();
    else await viewOverview();
  } catch (e) {
    if (state.nav === nav) $app.innerHTML = `<p class="empty error">Couldn't load this page: ${esc(e.message)}</p>`;
  }
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", route);
// Table rows that link somewhere (e.g. a match): click or Enter opens them.
document.addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-href]");
  if (tr && !e.target.closest("a, button")) location.hash = tr.dataset.href;
});
document.addEventListener("keydown", (e) => {
  const tr = e.target.closest && e.target.closest("tr[data-href]");
  if (tr && e.key === "Enter") location.hash = tr.dataset.href;
});
let resizeT;
window.addEventListener("resize", () => {
  clearTimeout(resizeT);
  resizeT = setTimeout(() => { if (state.view === "overview") renderOverview(); }, 200);
  if (state.view === "chat") fitChat();
});
refreshStatus().then(route);
setInterval(refreshStatus, 10000);
