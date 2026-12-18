"use strict";
// The Coach chat page.

// ---------------- Coach chat ----------------

const chat = { list: [], games: [], pending: {}, drafts: {}, spoiler: null, model: null, viewKey: null, timer: null };
const chatKey = (gid, gen) => `${gid}#${gen}`;
const chatHref = (gid, gen) => `#/chat/${encodeURIComponent(gid)}/${gen}`;
const CHAT_STARTERS = {
  all: [["next", "What should I play next?"], ["week", "Recap my week in games"]],
  competitive: [["improve", "How can I improve?"], ["session", "Recap my recent sessions"]],
  story: [["story", "Where am I, and what's next?"], ["session", "Recap where I left off"]],
};

// A match's conversation is named after the match until you rename it.
function matchTitle(m) {
  const day = m.start ? new Date(m.start * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "";
  return [[m.map, m.score, m.result].filter(Boolean).join(" "), day].filter(Boolean).join(", ");
}
const titled = (c) => (c.match && !c.renamed ? { ...c, title: matchTitle(c.match) } : c);

function chatGroup(ts) {
  const now = new Date(), day = 86400;
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
  if (ts >= today) return "Today";
  if (ts >= today - day) return "Yesterday";
  if (ts >= today - 7 * day) return "Previous 7 days";
  if (ts >= today - 30 * day) return "Previous 30 days";
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

const chatThumb = (c) => (safeUrl(c.cover) ? `<img src="${esc(c.cover)}" alt="" loading="lazy">`
  : `<span class="ph">${c.game_id === "*" ? "All" : esc((c.game_name || "?").slice(0, 1))}</span>`);

function fitChat() {  // the chat fills the window below the top bar; the top bar wraps on phones
  const bar = document.querySelector(".topbar");
  if (bar) document.documentElement.style.setProperty("--topbar-h", `${bar.offsetHeight}px`);
}

function chatTick() {  // elapsed time on "thinking" lines
  clearInterval(chat.timer);
  chat.timer = setInterval(() => {
    const els = document.querySelectorAll("[data-since]");
    if (!els.length && !Object.values(chat.pending).some((p) => !p.error)) { clearInterval(chat.timer); return; }
    els.forEach((el) => { el.textContent = mmss((Date.now() - Number(el.dataset.since)) / 1000); });
  }, 1000);
}

async function viewChat(arg) {
  state.view = "chat";
  const nav = state.nav = (state.nav || 0) + 1;
  const parts = arg.split("/").filter(Boolean);
  const isNew = !parts.length || parts[0] === "new";
  let scope = isNew ? (parts[1] ? decodeURIComponent(parts[1]) : "*") : decodeURIComponent(parts[0]);
  const gen = isNew ? null : Number(parts[1]);
  const keyNow = () => (isNew ? `new:${scope}` : chatKey(scope, gen));
  chat.viewKey = keyNow();
  if (!chat.spoiler || !chat.model) {
    if (!state.settings) state.settings = await api("/api/settings").catch(() => ({}));
    chat.spoiler ||= state.settings.spoiler_level || "light";
    chat.model ||= state.settings.coach_model || "claude-opus-5-5";
  }
  const [lst, thread] = await Promise.all([
    api("/api/coach/conversations"),
    isNew ? Promise.resolve({ turns: [] }) : api(`/api/coach/conversations/${encodeURIComponent(scope)}/${gen}`),
  ]);
  if (state.view !== "chat" || chat.viewKey !== keyNow() || state.nav !== nav) return;  // navigated away while loading
  chat.list = lst.conversations.map(titled);
  chat.games = lst.games;
  const conv = isNew ? null : chat.list.find((c) => c.game_id === scope && c.gen === gen);
  if (!isNew && !conv && !chat.pending[keyNow()]) { location.replace("#/chat"); return; }
  const gameOf = (id) => chat.games.find((g) => g.id === id);
  const nameOf = (id) => (id === "*" ? "All games" : gameOf(id)?.name || conv?.game_name || id);
  const turns = thread.turns;
  const spoilers = [["none", "None"], ["light", "Light"], ["full", "OK"]];

  $app.innerHTML = `<div class="chat" id="chat">
    <aside class="chat-side" aria-label="Chats">
      <div class="chat-side-top">
        <a class="btn primary chat-new" href="#/chat/new">New chat</a>
        <input type="search" id="chat-q" placeholder="Search chats" aria-label="Search chats">
      </div>
      <nav class="chat-list" id="chat-list"></nav>
    </aside>
    <section class="chat-main" id="chat-main">
      <header class="chat-head">
        <button class="btn chat-toggle" id="chat-toggle" type="button" aria-expanded="false" aria-controls="chat-list">Chats</button>
        <div class="chat-title">
          <h2 id="chat-title">${esc(conv ? conv.title : "New chat")}</h2>
          <span class="sub">${scope === "*" || isNew ? `<span id="chat-scope-name">${esc(nameOf(scope))}</span>` : `<a href="${gameHref(scope)}">${esc(nameOf(scope))}</a>`}${conv && conv.turns ? `, ${conv.turns} ${conv.turns === 1 ? "question" : "questions"}` : ""}</span>
        </div>
        ${conv ? `<div class="chat-actions">${conv.match ? `<a class="linkish" href="#/match/${encodeURIComponent(conv.match.id)}">Open match</a>` : ""}<button class="linkish" id="chat-rename" type="button">Rename</button><button class="linkish" id="chat-delete" type="button">Delete</button></div>` : ""}
      </header>
      <div class="chat-scroll" id="chat-scroll"><div class="chat-thread" id="chat-thread"></div></div>
      <form class="chat-compose" id="chat-form">
        <div class="chat-scope">
          ${isNew ? `<label>About<select id="chat-game">${[{ id: "*", name: "All games" }, ...chat.games].map((g) => `<option value="${esc(g.id)}"${g.id === scope ? " selected" : ""}>${esc(g.name)}</option>`).join("")}</select></label>`
            : `<span>About <b>${esc(nameOf(scope))}</b></span>`}
          <label>Spoilers<select id="chat-spoiler">${spoilers.map(([v, l]) => `<option value="${v}"${v === chat.spoiler ? " selected" : ""}>${l}</option>`).join("")}</select></label>
          <label>Model<select id="chat-model">${modelOptions([{ id: chat.model, label: chat.model, group: "Claude" }], chat.model)}</select></label>
        </div>
        <div class="chat-input">
          <textarea id="chat-text" rows="1" placeholder="Message the coach" aria-label="Message the coach"></textarea>
          <button class="btn primary" id="chat-send" type="submit">Send</button>
        </div>
        <p class="chat-hint">Enter to send, Shift+Enter for a new line. Answers take a minute or two while the coach reads your data.</p>
      </form>
    </section>
  </div>`;
  fitChat();

  const $ = (id) => document.getElementById(id);
  const text = $("chat-text"), scroller = $("chat-scroll");
  const grow = () => { text.style.height = "auto"; text.style.height = `${Math.min(220, text.scrollHeight + 2)}px`; };
  // an answer this page asked for (chat.pending), or one asked elsewhere, like a match page, that's still being written
  const remote = () => {
    const c = !isNew && !chat.pending[keyNow()] && chat.list.find((x) => x.game_id === scope && x.gen === gen);
    return c && c.writing ? { q: c.writing.question, t0: c.writing.since * 1000 } : null;
  };
  const busy = () => (chat.pending[keyNow()] && !chat.pending[keyNow()].error) || remote();
  const syncSend = () => { $("chat-send").disabled = !!busy() || !text.value.trim(); };
  text.value = chat.drafts[keyNow()] || "";
  grow();

  const renderList = () => {
    const q = ($("chat-q").value || "").trim().toLowerCase();
    const items = chat.list.filter((c) => !q || c.title.toLowerCase().includes(q) || c.game_name.toLowerCase().includes(q));
    const fresh = Object.entries(chat.pending).filter(([k, p]) => k.startsWith("new:") && !p.error);
    let html = q ? "" : fresh.map(([k, p]) => `<a class="chat-item${isNew && k === keyNow() ? " active" : ""}" href="#/chat/new/${encodeURIComponent(k.slice(4))}">
        ${chatThumb({ game_id: k.slice(4), game_name: nameOf(k.slice(4)), cover: gameOf(k.slice(4))?.cover })}
        <span class="txt"><span class="t">${esc(p.q)}</span><span class="g">${esc(nameOf(k.slice(4)))}, thinking…</span></span></a>`).join("");
    let last = null;
    for (const c of items) {
      const g = chatGroup(c.last_ts);
      if (g !== last) { html += `<h4>${esc(g)}</h4>`; last = g; }
      const active = !isNew && c.game_id === scope && c.gen === gen;
      const p = chat.pending[chatKey(c.game_id, c.gen)];
      html += `<a class="chat-item${active ? " active" : ""}" href="${chatHref(c.game_id, c.gen)}"${active ? ' aria-current="page"' : ""}>
        ${chatThumb(c)}<span class="txt"><span class="t">${esc(c.title)}</span><span class="g">${esc(c.game_name)}${(p && !p.error) || c.writing ? ", thinking…" : ""}</span></span></a>`;
    }
    $("chat-list").innerHTML = html || `<p class="muted chat-none">${q ? "No chats match that." : "No chats yet. Ask the coach something to start one."}</p>`;
  };

  const msgHtml = (t, i) => `<div class="msg user"><div class="bubble">${esc(t.question)}</div></div>
    <div class="msg bot"><div class="answer">${md(t.content)}</div>
      <div class="via"><span title="${esc(new Date(t.ts * 1000).toLocaleString())}">${ago(t.ts)}</span>${t.model ? `<span>${esc(t.model)}</span>` : ""}<button class="linkish" type="button" data-copy="${i}">Copy</button></div></div>`;
  const renderThread = () => {
    const p = chat.pending[keyNow()] || remote();
    if (!turns.length && !p) {
      const kind = scope === "*" ? "all" : gameOf(scope)?.competitive ? "competitive" : "story";
      $("chat-thread").innerHTML = `<div class="chat-empty">
        <h3>${scope === "*" ? "Ask about any of your games" : `Ask about ${esc(nameOf(scope))}`}</h3>
        <p>The coach reads everything the tracker knows${scope === "*" ? " across your library" : " about this game"}, and remembers what it learns about you between chats.</p>
        <div class="chat-starters">${CHAT_STARTERS[kind].map(([k, l]) => `<button class="btn" type="button" data-starter="${k}">${esc(l)}</button>`).join("")}</div></div>`;
      $("chat-thread").querySelectorAll("[data-starter]").forEach((b) => b.addEventListener("click", () => send("", b.dataset.starter, b.textContent)));
      return;
    }
    $("chat-thread").innerHTML = turns.map(msgHtml).join("") + (p ? `<div class="msg user"><div class="bubble">${esc(p.q)}</div></div>
      <div class="msg bot">${p.error ? `<p class="error">${esc(p.error)}${/key|set up|Settings/i.test(p.error) ? ` <a href="#/settings">Open Settings</a>` : ""}</p>`
        : `<div class="thinking"><span class="spinner" aria-hidden="true"></span>Reading your data and thinking <span data-since="${p.t0}">${mmss((Date.now() - p.t0) / 1000)}</span></div>`}</div>` : "");
    $("chat-thread").querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => {
      navigator.clipboard.writeText(turns[Number(b.dataset.copy)].content).then(() => toast("Copied"), () => toast("Couldn't copy"));
    }));
  };
  const toBottom = () => { scroller.scrollTop = scroller.scrollHeight; };

  async function send(question, preset = "", label = "") {
    const q = question.trim();
    if (busy() || (!q && !preset)) return;
    const key = keyNow(), target = scope;
    const body = { game_id: target, question: q, preset: preset || "auto", spoiler: $("chat-spoiler").value, model: $("chat-model").value };
    if (isNew) body.new = true; else body.gen = gen;
    chat.pending[key] = { q: q || label, t0: Date.now() };
    chat.drafts[key] = "";
    text.value = "";
    grow(); syncSend(); renderThread(); renderList(); toBottom(); chatTick();
    try {
      const r = await api("/api/coach/ask", { method: "POST", body });
      delete chat.pending[key];
      if (state.view !== "chat") return;
      if (chat.viewKey === key) {
        if (isNew) location.hash = chatHref(target, r.gen);
        else route();
      } else if (location.hash.startsWith("#/chat")) {
        route();  // refresh the sidebar wherever they are in the chat page
      }
    } catch (e) {
      chat.pending[key] = { ...chat.pending[key], error: e.message };
      if (!chat.drafts[key]) chat.drafts[key] = q;
      if (state.view === "chat" && chat.viewKey === key) { renderThread(); renderList(); text.value = chat.drafts[key]; grow(); syncSend(); }
    }
  }

  renderList();
  renderThread();
  toBottom();
  syncSend();
  if (busy()) chatTick();
  // answers being written by another page: check back until they're saved
  const elsewhere = () => chat.list.some((c) => c.writing && !chat.pending[chatKey(c.game_id, c.gen)]);
  (async () => {
    while (elsewhere() && state.nav === nav) {
      await new Promise((res) => setTimeout(res, 4000));
      if (state.nav !== nav) return;
      let fresh;
      try { fresh = await api("/api/coach/conversations"); } catch { continue; }
      if (state.nav !== nav) return;
      const waiting = !!remote();
      chat.list = fresh.conversations.map(titled);
      if (waiting && !remote()) { route(); return; }  // the one on screen is done
      renderList();
    }
  })();

  $("chat-q").addEventListener("input", renderList);
  text.addEventListener("input", () => { chat.drafts[keyNow()] = text.value; grow(); syncSend(); });
  text.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(text.value); }
  });
  $("chat-form").addEventListener("submit", (e) => { e.preventDefault(); send(text.value); });
  $("chat-spoiler").addEventListener("change", (e) => { chat.spoiler = e.target.value; });
  $("chat-model").addEventListener("change", (e) => { chat.model = e.target.value; });
  coachModels().then((m) => {  // the full list (GPT models too, once the coach is signed in to ChatGPT)
    const pick = $("chat-model");
    if (!pick || state.nav !== nav) return;
    if (!m.models.some((x) => x.id === chat.model)) chat.model = m.current;
    pick.innerHTML = modelOptions(m.models, chat.model);
  }).catch(() => {});
  $("chat-game")?.addEventListener("change", (e) => {  // switch the new chat's game without losing the draft
    const draft = text.value;
    scope = e.target.value;
    chat.viewKey = keyNow();
    chat.drafts[keyNow()] = draft;
    history.replaceState(null, "", scope === "*" ? "#/chat/new" : `#/chat/new/${encodeURIComponent(scope)}`);
    $("chat-scope-name").textContent = nameOf(scope);
    renderThread(); renderList(); syncSend();
  });
  const side = $("chat");
  const setSide = (open) => { side.classList.toggle("side-open", open); $("chat-toggle").setAttribute("aria-expanded", String(open)); };
  $("chat-toggle").addEventListener("click", () => setSide(!side.classList.contains("side-open")));
  $("chat-main").addEventListener("click", (e) => { if (side.classList.contains("side-open") && !e.target.closest("#chat-toggle")) setSide(false); });
  side.addEventListener("keydown", (e) => { if (e.key === "Escape") setSide(false); });

  $("chat-rename")?.addEventListener("click", () => {
    const h = $("chat-title"), input = document.createElement("input");
    input.type = "text"; input.className = "chat-rename"; input.value = conv.title; input.maxLength = 120;
    input.setAttribute("aria-label", "Chat name");
    h.replaceWith(input); input.focus(); input.select();
    let done = false;
    const finish = async (save) => {
      if (done) return;
      done = true;
      const title = input.value.trim();
      if (save && title !== conv.title) {
        try { await api(`/api/coach/conversations/${encodeURIComponent(scope)}/${gen}`, { method: "POST", body: { title } }); }
        catch (err) { toast(err.message); }
      }
      route();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
    input.addEventListener("blur", () => finish(true));
  });
  $("chat-delete")?.addEventListener("click", async () => {
    if (!confirm(`Delete "${conv.title}"? This can't be undone. What the coach learned about you is kept.`)) return;
    try { await api(`/api/coach/conversations/${encodeURIComponent(scope)}/${gen}`, { method: "DELETE" }); }
    catch (err) { toast(err.message); return; }
    location.hash = "#/chat";
  });
  if (!isNew || !turns.length) text.focus({ preventScroll: true });
}
