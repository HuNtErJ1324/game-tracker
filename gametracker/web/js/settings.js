"use strict";
// The Settings page.

// ---------------- settings ----------------

async function viewSettings() {
  state.view = "settings";
  const s = await api("/api/settings");
  state.settings = s;
  const field = (key, label, help, type = "text", extra = "") => `<div class="field"><label for="f-${key}">${label}</label>
    <input id="f-${key}" name="${key}" type="${type}" value="${esc(Array.isArray(s[key]) ? s[key].join(", ") : s[key])}" ${extra}>
    ${help ? `<span class="help">${help}</span>` : ""}</div>`;
  $app.innerHTML = `<div class="settings">
    <h2 style="margin-top:4px">Settings</h2>
    <form id="settings-form" class="stack">
      <div class="panel">
        <h3>Coach</h3>
        ${field("anthropic_api_key", "Claude API key", "Create one at console.anthropic.com. Stored on this server only; leave blank to use the ANTHROPIC_API_KEY environment variable.", "password", 'autocomplete="off" placeholder="sk-ant-…"')}
        <div class="field"><label for="f-coach_model">Model</label>
          <select id="f-coach_model" name="coach_model">${modelOptions([{ id: s.coach_model, label: s.coach_model, group: "Claude" }], s.coach_model)}</select>
          <span class="help">Used everywhere the coach answers; the chat page also has a picker of its own. Claude models use the key above; ChatGPT models use your ChatGPT plan through prime-agent, once it's signed in below.</span></div>
        <div class="field"><span class="label">ChatGPT plan</span><div id="chatgpt"><span class="help">Checking…</span></div></div>
        <div class="field"><label for="f-coach_backend">Harness</label>
          <select id="f-coach_backend" name="coach_backend"><option value="auto">Auto: prime-agent when it's installed, otherwise none</option><option value="prime-agent">prime-agent: memory, your full data, tools</option><option value="anthropic">None: the Claude API directly (Claude models only)</option></select>
          <span class="help">What runs the coach's model. prime-agent runs every model, Claude and ChatGPT. Without a harness, Claude models answer from the data sent with each question and have no memory, but can use Claude's own web search; ChatGPT models still run through prime-agent. ${harnessNow(s.harness)}</span></div>
        <div class="field"><label for="f-spoiler_level">Default spoiler level</label>
          <select id="f-spoiler_level" name="spoiler_level"><option value="none">No spoilers</option><option value="light">Light spoilers</option><option value="full">Spoilers OK</option></select></div>
        <label class="check"><input type="checkbox" name="coach_web_search" ${s.coach_web_search ? "checked" : ""}> Let the coach search the web for guides and patch notes</label>
      </div>
      <div class="panel">
        <h3>Stat sources</h3>
        ${field("overwatch_battletag", "Overwatch BattleTag", "Like Name#1234, case-sensitive. Your career profile must be public: Options, Social, Career Profile Visibility.", "text", 'placeholder="Name#1234"')}
        ${field("steam_api_key", "Steam Web API key (optional)", "Only needed for games whose achievements aren't cached locally. Get one at steamcommunity.com/dev/apikey.", "password", 'autocomplete="off"')}
        <p class="help muted" style="margin:14px 0 0">VALORANT and League stats come from the Riot client on your PC: open it while playing and they sync on their own.</p>
      </div>
      <div class="panel">
        <h3>Improvement tips</h3>
        <p class="sub" style="margin-top:0">Each game's page has a tips section that Claude rewrites from your data after every match, play session or stats change, keeping the tips that still matter and dropping the ones you've fixed.</p>
        <label class="check"><input type="checkbox" name="tips_enabled" ${s.tips_enabled ? "checked" : ""}> Keep each game's tips up to date automatically</label>
        ${field("tips_model", "Model for tips", "Anthropic model ID. With claude-opus-5-5 an update costs about 3 cents for a story game and 10 to 15 cents for a game with full match data; claude-sonnet-5-5 costs about half.")}
      </div>
      <div class="panel">
        <h3>Improvement reviews</h3>
        <p class="sub" style="margin-top:0">For VALORANT and CS2: Claude reviews each death from the match data, and the tracker builds habit stats to work on one or two at a time.</p>
        <label class="check"><input type="checkbox" name="input_reading" ${s.input_reading ? "checked" : ""}> Read my movement and shooting while VALORANT or CS2 is in front (game keys and the mouse only, so nothing you type can be read back; stays on the PC)</label>
        <label class="check"><input type="checkbox" name="death_reviews" ${s.death_reviews ? "checked" : ""}> Have Claude review my deaths after each match</label>
        <label class="check"><input type="checkbox" name="video_evidence" ${s.video_evidence ? "checked" : ""}> Add video evidence: the NVIDIA App records each VALORANT match and saves a CS2 Instant Replay when you die. Your PC keeps six small frames per death (crosshair area, minimap, kill feed) for the review and deletes the video</label>
        <div id="cap-status"></div>
        ${field("review_model", "Model for death reviews", "Anthropic model ID. claude-haiku-5-5 costs a fraction of a cent per match, with or without video frames.")}
      </div>
      <div class="panel">
        <h3>Guides knowledge base</h3>
        <p class="sub" style="margin-top:0">Every week, for each game you've been playing, the tracker finds YouTube guides that fit you, reads their captions, and keeps short notes with links to the exact moment. The coach uses them.</p>
        ${field("youtube_api_key", "YouTube API key", "From console.cloud.google.com: enable the YouTube Data API v3, then create an API key under Credentials and restrict it to that API. Free; no billing needed.", "password", 'autocomplete="off"')}
        <label class="check"><input type="checkbox" name="kb_enabled" ${s.kb_enabled ? "checked" : ""}> Find new guides automatically</label>
        ${field("kb_interval_days", "Look for new guides every (days)", "", "number", 'min="1" max="60"')}
        ${field("kb_videos_per_run", "Guides to read per game each time", "Each guide costs a fraction of a cent with Claude Haiku.", "number", 'min="1" max="10"')}
        ${field("kb_active_days", "Only for games played in the last (days)", "", "number", 'min="1" max="365"')}
        ${field("kb_model", "Model for reading guides", "Anthropic model ID. claude-haiku-5-5 is fast and cheap.")}
      </div>
      <div class="panel">
        <h3>Tracking</h3>
        ${field("poll_interval_sec", "Check for running games every (seconds)", "", "number", 'min="2" max="60"')}
        ${field("min_session_sec", "Ignore sessions shorter than (seconds)", "Filters out launcher blips and quick crashes.", "number", 'min="0"')}
        ${field("auto_sync_minutes", "While playing, sync stats every (minutes)", "", "number", 'min="2"')}
      </div>
      <div><button class="btn primary" type="submit">Save settings</button></div>
    </form>
    <div class="panel">
      <h3>Library</h3>
      <p class="sub">The library rescans every time the tracker starts. Rescan now if you just installed something.</p>
      <button class="btn" id="rescan">Rescan library</button>
      <form id="add-game" style="margin-top:18px">
        <h3>Add a game the scan missed</h3>
        <div class="field"><label for="ag-name">Name</label><input id="ag-name" required></div>
        <div class="field"><label for="ag-path">Game folder or .exe on your gaming PC</label><input id="ag-path" required placeholder="D:\\Games\\Elden Ring\\Game\\eldenring.exe"></div>
        <button class="btn" type="submit" style="margin-top:12px">Add game</button>
      </form>
    </div>
    <div class="panel">
      <h3>Run the server elsewhere</h3>
      <p class="sub">To keep the dashboard on a home server (reachable over Tailscale), run the server there, then point your gaming PC's tracker at it with this server's agent token. Run the command on the PC (it needs <a href="https://docs.astral.sh/uv/" target="_blank" rel="noopener">uv</a>), with this server's address as the PC reaches it; from a copy of the repository, <code>start.bat agent</code> takes the same options.</p>
      <button class="btn" id="show-token">Show agent command</button>
      <pre class="cmd" id="token-cmd" hidden></pre>
      ${field("allowed_hosts", "Extra hostnames", "Comma-separated. localhost, IP addresses, Tailscale *.ts.net names and bare machine names already work.")}
    </div>
  </div>`;
  document.getElementById("f-spoiler_level").value = s.spoiler_level;
  document.getElementById("f-coach_backend").value = s.coach_backend || "auto";
  const form = document.getElementById("settings-form");
  const allowed = document.getElementById("f-allowed_hosts");
  const collect = () => {
    const out = {};
    for (const el of [...form.elements, allowed]) {
      if (!el.name) continue;
      const v = el.type === "checkbox" ? el.checked : el.value;
      const orig = Array.isArray(s[el.name]) ? s[el.name].join(", ") : s[el.name];
      if (String(v) !== String(orig)) out[el.name] = v;
    }
    return out;
  };
  const save = async (e) => {
    e?.preventDefault();
    const changes = collect();
    if (!Object.keys(changes).length) { toast("Nothing changed"); return; }
    try {
      state.settings = await api("/api/settings", { method: "POST", body: changes });
      if (changes.coach_model) { chat.model = null; state.coachModels = null; }  // the chat page picks up the new default
      toast("Settings saved");
      viewSettings();
    } catch (err) { toast(err.message); }
  };
  form.addEventListener("submit", save);
  allowed.addEventListener("change", save);
  document.getElementById("rescan").addEventListener("click", async () => {
    const r = await api("/api/scan", { method: "POST" });
    toast(r.agent_online ? "Rescanning. New games show up in a few seconds." : "Your gaming PC is offline. It rescans when it reconnects.");
  });
  document.getElementById("add-game").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/games", { method: "POST", body: { name: document.getElementById("ag-name").value, path: document.getElementById("ag-path").value } });
      toast("Game added");
      location.hash = gameHref(r.id);
    } catch (err) { toast(err.message); }
  });
  document.getElementById("show-token").addEventListener("click", async () => {
    const { token } = await api("/api/settings/agent-token");
    const pre = document.getElementById("token-cmd");
    pre.textContent = `${state.overview?.run || "gametracker"} agent --server ${location.origin} --token ${token}`;
    pre.hidden = false;
  });
  if (s.video_evidence) captureStatus(0, (state.capRun = (state.capRun || 0) + 1));
  chatgptPanel(s);
}

// What the harness setting comes to right now (the server checks for prime-agent).
function harnessNow(h) {
  if (!h) return "";
  const pa = h.where === "container" ? "the coach container" : h.prime_agent ? "prime-agent, found on this machine" : "";
  if (h.backend === "prime-agent") return `Now: ${pa || "prime-agent, which isn't installed on this machine, so the coach can't answer until it is"}.`;
  return `Now: none, Claude models go straight to the Claude API${h.setting === "auto" ? " (prime-agent isn't installed here)" : ""}.`;
}

// The coach's ChatGPT sign-in, and the model list that comes with it. The coach's prime-agent signs in once for its
// own home on the server: the sign-in page ends on a localhost address that doesn't load, which gets pasted back here.
async function chatgptPanel(s, fresh = false, pending = null) {
  const el = document.getElementById("chatgpt"), pick = document.getElementById("f-coach_model");
  if (!el || state.view !== "settings") return;
  let m;
  try { m = await coachModels(fresh); } catch (err) { el.innerHTML = `<span class="help">${esc(err.message)}</span>`; return; }
  if (!document.body.contains(el)) return;
  const chosen = pick.value;
  pick.innerHTML = modelOptions(m.models, chosen);
  pick.value = chosen;
  const st = m.chatgpt || {};
  if (st.signed_in) {
    const who = [st.email, st.plan && `${st.plan[0].toUpperCase()}${st.plan.slice(1)} plan`].filter(Boolean).join(", ");
    const n = m.models.filter((x) => x.group === "ChatGPT").length;
    el.innerHTML = `<div class="note">Signed in${who ? ` as ${esc(who)}` : ""}. ${st.error ? `The GPT models couldn't be listed: ${esc(st.error)}` : `${n} GPT models are in the list above.`}
      <button class="btn" type="button" id="cg-out" style="margin-left:8px">Sign out</button></div>`;
    document.getElementById("cg-out").addEventListener("click", async (e) => {
      e.target.disabled = true;
      try { await api("/api/coach/chatgpt/signout", { method: "POST" }); toast("Signed out of ChatGPT"); } catch (err) { toast(err.message); }
      chatgptPanel(s, true);
    });
    return;
  }
  el.innerHTML = `${st.error ? `<span class="help">${esc(st.error)}</span>` : ""}
    <div class="note">Not signed in. Sign in to use GPT models on your ChatGPT plan instead of API credit. This is a sign-in of its own for the coach, so your Codex sign-ins aren't touched.
      ${pending ? `<ol class="cg-steps">
        <li>${pending.opened ? `Sign in to ChatGPT in the tab that just opened (or <a href="${esc(pending.url)}" target="_blank" rel="noopener noreferrer">open it again</a>).`
          : `<a href="${esc(pending.url)}" target="_blank" rel="noopener noreferrer">Open the ChatGPT sign-in page</a> and sign in.`}</li>
        <li>It ends on a page that won't load, at <code>localhost:1455</code>. That's expected: copy that page's whole address from the address bar.</li>
        <li>Paste it here: <input type="text" id="cg-url" autocomplete="off" spellcheck="false" placeholder="http://localhost:1455/auth/callback?code=…">
          <button class="btn primary" type="button" id="cg-finish">Finish sign-in</button></li></ol>`
        : `<div style="margin-top:8px"><button class="btn" type="button" id="cg-start">Sign in with ChatGPT</button></div>`}</div>`;
  document.getElementById("cg-start")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    const tab = window.open("about:blank", "_blank");  // opened now, while the click still counts, so it isn't blocked
    try {
      const { url } = await api("/api/coach/chatgpt/start", { method: "POST" });
      if (tab) { tab.opener = null; tab.location.href = url; }
      chatgptPanel(s, false, { url, opened: !!tab });
    } catch (err) { tab?.close(); toast(err.message); e.target.disabled = false; }
  });
  const input = document.getElementById("cg-url");
  const finish = async () => {
    const btn = document.getElementById("cg-finish");
    if (!input.value.trim()) { input.focus(); return; }
    btn.disabled = true;
    try {
      await api("/api/coach/chatgpt/finish", { method: "POST", body: { url: input.value.trim() } });
      toast("The coach is signed in to ChatGPT");
      chatgptPanel(s, true);
    } catch (err) { toast(err.message); btn.disabled = false; }
  };
  document.getElementById("cg-finish")?.addEventListener("click", finish);
  input?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); finish(); } });
  input?.focus();
}

// What the PC agent last saw of the NVIDIA App, refreshed while Settings is open.
async function captureStatus(round, run) {
  const el = document.getElementById("cap-status");
  if (!el || state.view !== "settings" || run !== state.capRun) return;
  let c;
  try { c = await api("/api/capture"); } catch { return; }
  const st = c.status, lines = [];
  const btn = (id, label) => `<button class="btn" type="button" id="${id}" style="margin-left:8px">${label}</button>`;
  if (!c.online) lines.push("Your gaming PC is offline, so the NVIDIA App can't be checked.");
  else if (!st || !st.enabled) lines.push("Waiting for the tracker on your PC to pick up the setting…");
  else {
    if (st.problem) lines.push(esc(st.problem));
    else {
      lines.push(`NVIDIA App connected${st.recording_match ? ", recording this VALORANT match" : ""}.`);
      if (st.instant_replay === false) lines.push(`Instant Replay is off. CS2 deaths need it; VALORANT doesn't.${btn("cap-ir", "Turn on Instant Replay")}`);
      if (st.replay_seconds > 60) lines.push(`Instant Replay keeps ${Math.round(st.replay_seconds / 60)} minutes, so each CS2 death writes a large file before the tracker trims and deletes it. 20 to 30 seconds is plenty: set it in the NVIDIA overlay (Alt+Z).`);
    }
    if (st.ffmpeg === false) lines.push("ffmpeg isn't installed on the PC yet. Restart the tracker to install it.");
  }
  const events = (st && st.events) || [];
  el.innerHTML = `<div class="note">${lines.map((l) => `<div>${l}</div>`).join("")}
    ${events.length ? `<ul class="cap-log">${events.slice(-4).reverse().map((e) => `<li><span class="muted">${esc(ago(e.ts))}</span> ${esc(e.text)}</li>`).join("")}</ul>` : ""}</div>`;
  document.getElementById("cap-ir")?.addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      const r = await api("/api/capture/instant-replay", { method: "POST" });
      toast(r.agent_online ? "Asking the NVIDIA App to turn on Instant Replay" : "Your gaming PC is offline");
    } catch (err) { toast(err.message); }
  });
  if (round < 40) setTimeout(() => captureStatus(round + 1, run), 6000);
}
