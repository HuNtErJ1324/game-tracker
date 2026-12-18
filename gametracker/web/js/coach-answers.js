"use strict";
// Coach answers outlive the page that asked; also the coach box on a match page.

// ---------------- coach answers that outlive the page that asked ----------------
// An answer takes a minute or two and is saved by the server even if you leave. A page that finds one still being
// written shows "thinking" and checks back until it's saved. `nav` is the page visit (state.nav) that is waiting.

const errorHtml = (msg) => `<p class="error">${esc(msg)}${/key|set up/i.test(msg) ? ` <a href="#/settings">Open Settings</a>` : ""}</p>`;
const coachThinkingHtml = (q, text) => `${q ? `<div class="turn pending"><div class="q"><span>${esc(q)}</span></div></div>` : ""}
  <div class="thinking"><span class="spinner" aria-hidden="true"></span>${esc(text)}</div>`;
const scrollMotion = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");
const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < innerHeight; };

async function waitForCoach(gid, gen, nav, done) {
  while (state.nav === nav) {
    await new Promise((res) => setTimeout(res, 4000));
    if (state.nav !== nav) return;
    let t;
    try { t = await api(`/api/coach/conversations/${encodeURIComponent(gid)}/${gen}`); } catch { continue; }
    if (state.nav !== nav) return;
    if (!t.status || t.status.error) { done(t); return; }
  }
}

function matchCoachHtml(sub, placeholder = "Or ask about this match") {
  return `<section class="panel coach" id="match-coach" data-placeholder="${esc(placeholder)}">
      <div class="section-head" style="margin:0"><h2>Coach</h2><span class="coach-links" id="mc-links"></span></div>
      <p class="sub" style="margin:6px 0 0">${esc(sub)} Each match gets its own conversation, which you can also continue in Chat.</p>
      <div class="thread" id="mc-thread"></div>
      <div id="m-answer"></div>
      <div class="presets" id="mc-start"><button class="btn primary" data-q="">Break down this match</button></div>
      <form id="ask-match"><div class="row"><input type="text" id="mq" placeholder="${esc(placeholder)}" aria-label="Question about this match">
        <button class="btn" type="submit">Ask</button></div></form>
    </section>`;
}

function wireMatchCoach(gid, mid, mc, thinking) {
  const nav = state.nav;
  const $ = (id) => document.getElementById(id);
  let gen = mc ? mc.gen : null, turns = mc ? mc.turns : [];
  const render = () => {
    $("mc-thread").innerHTML = turns.map(turnHtml).join("");
    $("mc-start").hidden = turns.length > 0;
    $("mq").placeholder = turns.length ? "Ask a follow-up about this match" : $("match-coach").dataset.placeholder;
    $("mc-links").innerHTML = gen != null && turns.length ? `<a class="linkish" style="margin:0" href="${chatHref(gid, gen)}">Open in chat</a>` : "";
  };
  const setBusy = (on) => $("match-coach").querySelectorAll(".btn").forEach((b) => (b.disabled = on));
  // The box is at the bottom of a long page, so a new answer would land below the screen: if you're still watching
  // the "thinking" line when it arrives, scroll to the answer's start; if you scrolled away, leave the page alone.
  const showAnswer = (update) => {
    const watching = onScreen($("m-answer")), before = turns.length;
    update();
    const last = $("mc-thread").lastElementChild;
    if (watching && last && turns.length > before) last.scrollIntoView({ block: "start", behavior: scrollMotion() });
  };
  const wait = (q) => {  // asked on an earlier visit and still being written
    $("m-answer").innerHTML = coachThinkingHtml(q, thinking);
    setBusy(true);
    waitForCoach(gid, gen, nav, (t) => showAnswer(() => {
      turns = t.turns;
      render();
      setBusy(false);
      $("m-answer").innerHTML = t.status && t.status.error ? errorHtml(t.status.error) : "";
    }));
  };
  const ask = async (q) => {
    $("mq").value = "";  // the question moves into the thread while the coach works
    $("m-answer").innerHTML = coachThinkingHtml(q || "Break down this match", thinking);
    setBusy(true);
    $("ask-match").scrollIntoView({ block: "nearest", behavior: scrollMotion() });  // keep the question and "thinking" in view
    try {
      const r = await api(`/api/games/${encodeURIComponent(gid)}/coach`, { method: "POST", body: { preset: "match", question: q, match_id: mid } });
      if (state.nav !== nav) return;  // left the page: the answer is saved and shows when you come back
      showAnswer(() => {
        gen = r.gen;
        turns = [...turns, { question: r.question, content: r.content, ts: r.ts, model: r.model }];
        $("m-answer").innerHTML = "";
        render();
      });
    } catch (e) {
      if (state.nav !== nav) return;
      $("m-answer").innerHTML = errorHtml(e.message);
      if (q && !$("mq").value) $("mq").value = q;  // give the question back to retry
    } finally {
      if (state.nav === nav) setBusy(false);
    }
  };
  render();
  if (mc && mc.status) {
    if (mc.status.error) $("m-answer").innerHTML = errorHtml(mc.status.error);
    else wait(mc.status.question);
  }
  $("match-coach").querySelector("[data-q]").addEventListener("click", () => ask(""));
  $("ask-match").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("mq").value.trim();
    if (q || !turns.length) ask(q);
  });
}
