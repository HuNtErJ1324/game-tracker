"use strict";
// Shared by every page: DOM handles, state, the API helper, formatting, tooltips, the PC agent's status.

const $app = document.getElementById("app");
const $tip = document.getElementById("tooltip");
const SERIES = ["--series-1", "--series-2", "--series-3", "--series-4", "--series-5"].map(
  (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim());
const OTHER = getComputedStyle(document.documentElement).getPropertyValue("--series-other").trim();
const SOURCES = { steam: "Steam", riot: "Riot", epic: "Epic", battlenet: "Battle.net", ea: "EA", ubisoft: "Ubisoft", gog: "GOG", xbox: "Xbox", custom: "Added by you" };

const state = { overview: null, settings: null, view: null, lib: { source: "all", q: "", sort: "recent", hidden: false } };

// ---------------- helpers ----------------

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (init.method !== "GET") {
    init.headers["X-GameTracker"] = "1";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body || {});
  }
  const r = await fetch(path, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^(https?:\/\/|\/radar\/[a-z0-9_]+\.png$|\/valmap\/[0-9a-f-]{36}\.png$)/i.test(u || "") ? u : "");
const gameHref = (id) => `#/game/${encodeURIComponent(id)}`;

// The coach's model pickers (Settings and the chat page): Claude models on the API key, and GPT models on the
// ChatGPT plan once the coach's prime-agent is signed in to it. Fetched once per page load unless `fresh`.
function coachModels(fresh = false) {
  if (fresh || !state.coachModels) {
    const p = api("/api/coach/models");
    state.coachModels = p;
    p.catch(() => { if (state.coachModels === p) state.coachModels = null; });
  }
  return state.coachModels;
}
const MODEL_GROUPS = { Claude: "Claude, on your API key", ChatGPT: "ChatGPT, on your plan" };
function modelOptions(list, selected) {
  const groups = {};
  for (const m of list) (groups[m.group] ||= []).push(m);
  return Object.entries(groups).map(([g, ms]) => `<optgroup label="${esc(MODEL_GROUPS[g] || g)}">${ms.map((m) =>
    `<option value="${esc(m.id)}"${m.id === selected ? " selected" : ""}>${esc(m.label)}</option>`).join("")}</optgroup>`).join("");
}

function dur(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}
function hours(sec) {
  const h = (sec || 0) / 3600;
  if (h >= 100) return `${Math.round(h)} h`;
  if (h >= 1) return `${h.toFixed(1)} h`;
  return `${Math.round((sec || 0) / 60)} min`;
}
function clock(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 2 * 86400) return "yesterday";
  if (s < 30 * 86400) return `${Math.floor(s / 86400)} days ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function dayKey(ts) {
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function dayLabel(key) {
  const today = dayKey(Date.now() / 1000), yest = dayKey(Date.now() / 1000 - 86400);
  if (key === today) return "Today";
  if (key === yest) return "Yesterday";
  const [y, m, d] = key.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}
const timeOfDay = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

function art(game) {
  // Server-resolved official art (Steam / Epic / Microsoft Store) or your own override.
  if (game && game.art && (game.art.cover || game.art.hero)) {
    return { cover: safeUrl(game.art.cover), hero: safeUrl(game.art.hero || game.art.cover) };
  }
  if (!game || !String(game.id || game.game_id || "").startsWith("steam:")) return {};
  const appid = String(game.id || game.game_id).split(":")[1];
  const base = `https://cdn.akamai.steamstatic.com/steam/apps/${appid}`;
  return { cover: `${base}/library_600x900.jpg`, hero: `${base}/library_hero.jpg` };
}
function setBg(el, url) {
  if (!el || !url) return;
  const im = new Image();
  im.onload = () => { el.style.backgroundImage = `url("${url}")`; };
  im.src = url;
}
// Missing cover art falls back to the game's name set in type.
document.addEventListener("error", (e) => {
  const img = e.target;
  if (img.tagName === "IMG" && img.dataset.fallback) {
    const div = document.createElement("div");
    div.className = "text-art";
    div.textContent = img.dataset.fallback;
    img.replaceWith(div);
  }
}, true);

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast";
  t.setAttribute("role", "status");
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

// md() comes from markdown.js.

// live session timers
setInterval(() => {
  const now = Date.now() / 1000;
  document.querySelectorAll("[data-start]").forEach((el) => { el.textContent = clock(now - Number(el.dataset.start)); });
}, 1000);

function showTip(html, x, y) {
  $tip.innerHTML = html;
  $tip.hidden = false;
  const r = $tip.getBoundingClientRect();
  $tip.style.left = `${Math.min(window.innerWidth - r.width - 8, Math.max(8, x + 14))}px`;
  $tip.style.top = `${Math.min(window.innerHeight - r.height - 8, Math.max(8, y - r.height - 10))}px`;
}
const hideTip = () => { $tip.hidden = true; };

// ---------------- agent status (every page) ----------------

async function refreshStatus() {
  try {
    state.overview = await api("/api/overview");
  } catch {
    setAgent(null);
    return;
  }
  setAgent(state.overview.agent);
  demoNote(state.overview);
  // Re-render only when something visible changed, so open tooltips/tables aren't reset every poll.
  const o = state.overview, s0 = o.sessions[0];
  const sig = JSON.stringify([o.agent.online, o.now_playing.map((p) => [p.game_id, p.start_ts, p.live]),
    o.sessions.length, s0 && Math.floor(s0.end_ts / 60), o.library.length, o.setup]);
  if (state.view === "overview" && sig !== state.sig) renderOverview();
  state.sig = sig;
}
function setAgent(a) {
  const el = document.getElementById("agent");
  el.className = "agent " + (a ? (a.online ? "on" : "off") : "off");
  el.querySelector("span").textContent = !a ? "Server unreachable"
    : a.online ? `Tracking on ${a.host || "your PC"}` : (a.last_seen ? `PC offline, last seen ${ago(a.last_seen)}` : "Waiting for your PC");
}

// ---------------- the demo note (every page) ----------------

// A command with a copy button. The command is plain text: it's escaped here.
function cmdHtml(cmd) {
  return `<span class="cmdline"><code>${esc(cmd)}</code><button class="linkish" type="button" data-copy="${esc(cmd)}">Copy</button></span>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-copy]");
  if (!b) return;
  try { await navigator.clipboard.writeText(b.dataset.copy); toast("Copied"); } catch { toast("Couldn't copy: select the command instead"); }
});

function demoNote(o) {
  const el = document.getElementById("demo-note");
  const show = o.demo && sessionStorage.getItem("gt-demo-note") !== "closed";
  if (!show) { el.hidden = true; return; }
  if (!el.hidden) return;
  el.innerHTML = `<div class="demo-note-in"><b>Demo</b>
    <span>Everything here is made up. Track your own games on a Windows PC: ${cmdHtml(o.run)}</span>
    <button class="demo-note-x" type="button" aria-label="Hide this note">×</button></div>`;
  el.querySelector(".demo-note-x").addEventListener("click", () => {
    sessionStorage.setItem("gt-demo-note", "closed");
    el.hidden = true;
  });
  el.hidden = false;
}
