// Tactwell browser demo: stands in for the Tactwell server inside this page, so the real screen runs with a
// sample house. Everything a click changes lives in this tab's memory only; nothing is sent anywhere.
(() => {
  const DATA_URL = "/demo/demo-data.json";
  const xhr = new XMLHttpRequest();
  xhr.open("GET", DATA_URL, false); // the screen asks for data as soon as it starts, so load it first
  xhr.send();
  const D = JSON.parse(xhr.responseText);

  // Move the recorded dates to today, in whole days, so "today" and "tomorrow" stay true.
  const day = 86400;
  const startOf = (s) => { const d = new Date(s * 1000); d.setHours(0, 0, 0, 0); return d.getTime() / 1000; };
  const shift = Math.round((startOf(Date.now() / 1000) - startOf(D.recorded_at)) / day) * day;
  const lo = D.recorded_at - 400 * day, hi = D.recorded_at + 400 * day;
  const iso = /^(\d{4}-\d{2}-\d{2})(.*)$/;
  const move = (v) => {
    if (typeof v === "number") {
      if (v > lo && v < hi) return v + shift;
      if (v > lo * 1000 && v < hi * 1000) return v + shift * 1000;
      return v;
    }
    if (typeof v === "string") {
      const m = iso.exec(v);
      if (!m) return v;
      const d = new Date(m[1] + "T12:00:00Z");
      if (isNaN(d)) return v;
      d.setUTCDate(d.getUTCDate() + shift / day);
      return d.toISOString().slice(0, 10) + m[2];
    }
    if (Array.isArray(v)) return v.map(move);
    if (v && typeof v === "object") { const o = {}; for (const k in v) o[k] = move(v[k]); return o; }
    return v;
  };
  const S = move(D.state);
  const GET = move(D.get);
  const copy = (x) => JSON.parse(JSON.stringify(x));
  S.brain_available = true; // chat: sample replies, or an open model in this browser if the visitor picks it (below)
  S.model = "Sample replies"; // header chip shows this instead of a model name
  if (GET["/api/health/summary"]) GET["/api/health/summary"].garmin = null; // recording had no Garmin login
  // The app hides "fixture" (sample) events from the week strip; here everything is sample, so show them.
  for (const k in GET) if (k.startsWith("/api/today") && GET[k] && GET[k].calendar) GET[k].calendar.provider = "demo";
  S.pending = [];
  // ?avatar=owl shows the demo with that look (the avatar gallery links here); kept for this browser only.
  const LOOKS = (GET["/api/assistant"] || {}).avatars || [];
  const look = new URLSearchParams(location.search).get("avatar");
  if (LOOKS.includes(look)) try { localStorage.setItem("basil.assistant", JSON.stringify({ name: "Tactwell", avatar: look })); } catch { /* no storage */ }
  const myLook = () => { try { return JSON.parse(localStorage.getItem("basil.assistant") || "{}").avatar; } catch { return ""; } };
  S.tasks = copy((GET["/api/tasks?include_done=1"] || {}).tasks || S.tasks || []);

  // ---- live updates to the screen, like the server's socket ----
  const sockets = new Set();
  let evId = 1000;
  const emit = (topic, data) => {
    const msg = JSON.stringify({ type: "event", id: ++evId, topic, ts: Date.now() / 1000, data });
    for (const s of sockets) s._recv(msg);
  };
  const house = () => S.house;
  const changed = (kind, id, state) => emit("device.changed", { kind, id, state, source: "hud" });
  const merge = (to, from) => { for (const k in from) { if (from[k] && typeof from[k] === "object" && to[k]) merge(to[k], from[k]); else to[k] = from[k]; } };

  // ---- the house ----
  let confirmSeq = 1;
  const ask = (kind, description, params) => {
    const id = "demo" + confirmSeq++;
    S.pending.push({ id, kind, description, params, created: Date.now() / 1000 });
    emit("confirmation.pending", { id, kind, description });
    return { status: "pending_confirmation", confirmation_id: id,
      message: `Ready to ${description.toLowerCase()}, waiting for your confirmation. Nothing has changed yet.` };
  };
  function device(b) {
    const h = house();
    if (b.kind === "light") {
      const l = h.rooms[b.room].light;
      if (b.on !== undefined && b.on !== null) l.on = b.on !== false;
      if (b.brightness != null) { l.brightness = b.brightness; l.on = b.brightness > 0; }
      if (b.color) l.color = b.color;
      changed("light", b.room, l);
      return { room: b.room, ...l };
    }
    if (b.kind === "lock") {
      if (b.locked === false) return ask("unlock", `Unlock the ${h.locks[b.door].name.toLowerCase()}`, { door: b.door });
      h.locks[b.door].locked = true; changed("lock", b.door, h.locks[b.door]);
      return { door: b.door, locked: true };
    }
    if (b.kind === "garage") {
      if (b.open === true) return ask("garage_open", "Open the garage door", {});
      h.garage.open = false; changed("garage", "garage", h.garage);
      return h.garage;
    }
    if (b.kind === "thermostat") {
      if (b.target_f != null) h.thermostat.target_f = Number(b.target_f);
      if (b.mode) h.thermostat.mode = b.mode;
      changed("thermostat", "thermostat", h.thermostat);
      return h.thermostat;
    }
    if (b.kind === "mode") { h.mode = b.mode; changed("mode", "house", { mode: b.mode }); return { mode: b.mode }; }
    if (b.kind === "motion") { const r = h.rooms[b.room]; r.motion = b.active !== false; changed("motion", b.room, r); return r; }
    throw new Error("unknown device");
  }
  function confirm(id, yes) {
    const i = S.pending.findIndex((p) => p.id === id);
    if (i < 0) return { error: "already handled" };
    const [p] = S.pending.splice(i, 1);
    const h = house();
    if (yes && p.kind === "unlock") { h.locks[p.params.door].locked = false; changed("lock", p.params.door, h.locks[p.params.door]); }
    if (yes && p.kind === "garage_open") { h.garage.open = true; changed("garage", "garage", h.garage); }
    emit("confirmation.resolved", { id, confirmed: yes });
    return { ok: true, confirmed: yes, description: p.description };
  }
  function protocol(key) {
    const e = D.effects[key];
    if (!e) return { error: "unknown protocol" };
    merge(house(), copy(e.change));
    for (const [room, r] of Object.entries(e.change.rooms || {})) changed("light", room, house().rooms[room].light);
    if (e.change.mode) changed("mode", "house", { mode: house().mode });
    emit("protocol.ran", e.response);
    return e.response;
  }

  // ---- tasks ----
  let taskSeq = 100;
  const tasks = () => (S.tasks ||= []);
  function taskAdd(b) {
    const now = Date.now() / 1000;
    const t = { id: ++taskSeq, title: String(b.title || ""), state: b.state || "working", note: b.note || "", question: "",
      default_answer: "", blocked_reason: "", next_action: b.next_action || "", due: b.due || "", created_at: now, updated_at: now, done_at: null };
    tasks().unshift(t); emit("task.changed", { id: t.id }); return t;
  }
  function taskEdit(id, b) {
    const t = tasks().find((x) => x.id === id); if (!t) return { error: "no such task" };
    Object.assign(t, b, { updated_at: Date.now() / 1000 });
    if (b.state === "done") t.done_at = Date.now() / 1000;
    emit("task.changed", { id }); return t;
  }

  // ---- chat: sample replies, or an open model in this browser if the visitor chooses it ----
  let saidSample = false;
  const REPLIES = [
    [/unlock|open/i, "Unlocking a door or opening the garage always waits for a person to press Confirm. Try it on the Home page."],
    [/today|schedule|calendar|agenda/i, "Today your PT session overlaps the online class, so one of them needs to move. Five tasks are open, and the Q4 invoice is due first."],
    [/lock|night|bed|goodnight/i, "Goodnight protocol: doors locked, garage closed, lights off except the bedroom at 12%, night mode. Check the Home page to see the house change.", "goodnight"],
    [/sleep|health|hrv|recovery|wellness/i, "In the app, sleep and recovery come from your own Garmin, Apple Health or WHOOP data, imported on your PC. The Wellness page shows what that looks like with sample numbers."],
    [/week|plan/i, "This week: the invoice in two days, the furnace filter in three, car registration in five, and a long run to plan. The Plan page lays it out by day."],
    [/light|lamp/i, "You can switch any room's light on the Home page. In the app this works through Home Assistant, Hue or supported Kasa devices."],
  ];
  const session = "console";
  const LLM_KEY = "tactwell.demo.llm"; // "yes": model chosen (and cached), "no": sample chat chosen
  const pref = () => { try { return localStorage.getItem(LLM_KEY); } catch { return null; } };
  const setPref = (v) => { try { localStorage.setItem(LLM_KEY, v); } catch { /* this tab only */ } };
  let mode = null, llm = null, why = "";
  const history = [];
  let turn = Promise.resolve();
  const guide = (detail) => dispatchEvent(new CustomEvent("tactwell:guide", { detail })); // the guide reacts; answers stay in the chat box
  const done = (text) => { emit("brain.done", { session, text, usage: {} }); guide("done"); };
  const strip = (t) => t.replace(/<think>[\s\S]*?(<\/think>|$)/g, "").replace(/^\s+/, "");

  // Same check as llm.js pick(), without loading the library: WebGPU, an adapter, room for the model's buffers.
  async function gpuOK() {
    try { const a = await navigator.gpu?.requestAdapter(); return !!a && a.limits.maxStorageBufferBindingSize >= 128 * 1024 * 1024; } catch { return false; }
  }

  // One small card above the chat box: the choice, then the download progress.
  function card() {
    const el = document.createElement("div");
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-label", "In-browser AI model");
    el.style.cssText = "position:fixed;left:50%;bottom:136px;transform:translateX(-50%);z-index:2147483646;width:min(420px,calc(100vw - 24px));" +
      "background:#13201f;color:#e7efe9;border:1px solid #2c4a44;border-radius:14px;padding:14px 16px;font:14px/1.45 system-ui,sans-serif;box-shadow:0 10px 30px #0008";
    document.body.appendChild(el);
    return el;
  }
  const btn = (label, primary) => `<button type="button" style="display:block;width:100%;margin-top:8px;padding:9px 12px;border-radius:10px;cursor:pointer;font:inherit;text-align:left;` +
    (primary ? "background:#86d6b0;color:#0c1615;border:0;font-weight:600" : "background:transparent;color:#e7efe9;border:1px solid #2c4a44") + `">${label}</button>`;

  function offer() {
    return new Promise((resolve) => {
      const el = card();
      const wifi = matchMedia("(pointer: coarse)").matches ? "; Wi-Fi recommended" : ""; // phones and tablets
      el.innerHTML = "<div>This demo can answer with a small open AI model that runs on your own device. Your messages stay in this tab.</div>" +
        btn(`Chat with a real AI model running in your browser (about 290 MB download, once${wifi})`, true) + btn("Keep the sample chat", false);
      const [yes, no] = el.querySelectorAll("button");
      const end = (v) => { removeEventListener("keydown", esc, true); if (!v) el.remove(); resolve(v ? el : null); };
      const esc = (e) => { if (e.key === "Escape") { e.stopPropagation(); end(false); } };
      addEventListener("keydown", esc, true);
      yes.onclick = () => end(true); no.onclick = () => end(false);
      yes.focus();
    });
  }

  async function start(el) {
    el ??= card();
    el.innerHTML = '<div id="tw-llm-t">Getting the model ready...</div><progress id="tw-llm-p" max="1" value="0" style="width:100%;margin-top:8px;accent-color:#86d6b0"></progress>' +
      btn("Use the sample chat instead", false);
    const t = el.querySelector("#tw-llm-t"), bar = el.querySelector("#tw-llm-p");
    let quit;
    const stop = new Promise((r) => { quit = r; el.querySelector("button").onclick = () => r("quit"); });
    try {
      llm = await import("/demo/llm.js?v=635b4d33");
      const r = await Promise.race([stop, llm.load((f, text) => {
        bar.value = f;
        t.textContent = /^Loading model from cache/i.test(text) ? "Loading the model from this browser's cache..." : `Downloading the model, once: ${Math.round(f * 100)}%`;
      })]);
      if (r === "quit") { setPref("no"); return "canned"; }
      setPref("yes"); S.model = "Open model in your browser";
      return "llm";
    } catch (e) {
      console.warn("demo model", e);
      why = "This browser couldn't start the AI model, so my replies are pre-written. ";
      return "canned";
    } finally { quit(); el.remove(); }
  }

  async function decide() {
    if (pref() === "no") return "canned";
    if (!(await gpuOK())) { why = "This browser can't run the AI model, so my replies are pre-written. "; return "canned"; }
    if (pref() === "yes") return start();
    const el = await offer();
    if (!el) { setPref("no"); return "canned"; }
    return start(el);
  }

  function canned(text) {
    const hit = REPLIES.find(([re]) => re.test(text));
    let out = hit ? hit[1] : "This demo can only give a few sample replies. In the app you chat with Claude (your own API key) or a free local model through Ollama.";
    if (!saidSample) { out = "This is a demo with sample data. " + (why || "My replies are pre-written. ") + out; saidSample = true; }
    if (hit && hit[2]) protocol(hit[2]);
    return new Promise((resolve) => {
      let i = 0;
      const words = out.split(/(?<= )/);
      const tick = () => {
        if (i < words.length) { emit("brain.text", { session, delta: words.slice(i, i + 3).join("") }); i += 3; setTimeout(tick, 40); }
        else { done(out); resolve(); }
      };
      tick();
    });
  }

  async function live(text) {
    let raw = "", shown = "";
    const lead = saidSample ? "" : "This is a demo with sample data. ";
    for await (const d of llm.ask(history, text, { house: S.house, today: GET["/api/today"] })) {
      raw += d;
      const out = strip(raw);
      if (out.length > shown.length) {
        if (!shown && lead) emit("brain.text", { session, delta: lead });
        emit("brain.text", { session, delta: out.slice(shown.length) }); shown = out;
      }
    }
    shown = shown.trim();
    if (!shown) throw new Error("empty answer");
    saidSample = true;
    history.push({ role: "user", content: text }, { role: "assistant", content: shown });
    done(lead + shown);
  }

  function reply(text) {
    text = text.slice(0, 400);
    turn = turn.then(async () => {
      await new Promise((r) => setTimeout(r, 300));
      emit("brain.turn_start", { session, source: "demo" });
      guide("think");
      mode ??= await decide();
      if (mode === "llm") {
        try { return await live(text); } catch (e) {
          console.warn("demo model", e); mode = "canned"; why = "The AI model stopped, so my replies are pre-written. ";
        }
      }
      return canned(text);
    }).catch((e) => console.warn("demo chat", e));
  }

  // ---- routes ----
  const ok = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
  function route(method, url, body) {
    const p = url.pathname, q = url.search;
    let m;
    if (p === "/api/ws-ticket") return { ticket: "demo" };
    if (p === "/api/state") return S;
    if (p === "/api/assistant" && method === "GET") {
      const a = GET["/api/assistant"] || {};
      return { ...a, avatar: (a.avatars || []).includes(myLook()) ? myLook() : a.avatar };
    }
    if (p === "/api/tasks" && method === "GET")
      return { ...GET["/api/tasks"], tasks: tasks().filter((t) => q.includes("include_done") || t.state !== "done") };
    if (p === "/api/tasks" && method === "POST") return taskAdd(body);
    if ((m = /^\/api\/tasks\/(\d+)$/.exec(p))) {
      if (method === "DELETE") { const i = tasks().findIndex((t) => t.id === +m[1]); if (i >= 0) tasks().splice(i, 1); return { deleted: i >= 0 }; }
      return taskEdit(+m[1], body);
    }
    if (p === "/api/device") return device(body);
    if (p === "/api/confirmations") return { pin_required: false, pending: S.pending };
    if ((m = /^\/api\/confirmations\/([^/]+)\/(confirm|cancel)$/.exec(p))) return confirm(m[1], m[2] === "confirm");
    if ((m = /^\/api\/protocols\/([^/]+)$/.exec(p)) && method === "POST") return protocol(m[1]);
    if (p === "/api/chat" && method === "POST") { reply(String(body.text || "")); return { ok: true }; }
    if (method === "GET") return GET[p + q] ?? GET[p] ?? null;
    return D.post[p] ?? { ok: true, demo: true };
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return realFetch(input, init);
    const method = (init.method || "GET").toUpperCase();
    let body = {};
    try { body = init.body ? JSON.parse(init.body) : {}; } catch { body = {}; }
    await new Promise((r) => setTimeout(r, 60));
    try {
      const data = route(method, url, body);
      return data === null ? ok({ error: "not in the demo" }, 404) : ok(copy(data));
    } catch (e) {
      return ok({ error: "not in the demo" }, 400);
    }
  };

  // ---- the socket ----
  class DemoSocket extends EventTarget {
    constructor(url) {
      super();
      this.url = url; this.readyState = 0;
      sockets.add(this);
      setTimeout(() => { this.readyState = 1; this.onopen?.({}); this._recv(JSON.stringify({ type: "hello", state: copy(S) })); }, 50);
    }
    _recv(data) { if (this.readyState === 1) setTimeout(() => this.onmessage?.({ data }), 0); }
    send(raw) {
      const m = JSON.parse(raw);
      if (m.type === "ping") this._recv(JSON.stringify({ type: "pong" }));
      else if (m.type === "chat") reply(String(m.text || ""));
    }
    close() { this.readyState = 3; sockets.delete(this); this.onclose?.({}); }
  }
  DemoSocket.CONNECTING = 0; DemoSocket.OPEN = 1; DemoSocket.CLOSING = 2; DemoSocket.CLOSED = 3;
  const RealWS = window.WebSocket;
  window.WebSocket = function (url, p) { return /\/ws(\?|$)/.test(String(url)) ? new DemoSocket(url) : new RealWS(url, p); };
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });

  // No background worker, push or microphone in the demo.
  if (navigator.serviceWorker) navigator.serviceWorker.register = () => Promise.reject(new Error("not in the demo"));
  try { localStorage.setItem("basil.token", "demo"); } catch { /* private mode */ }
  // The guided tour runs once per browser, the way it does after first-run setup.
  try { if (!localStorage.getItem("tactwell.demo.toured")) { localStorage.setItem("tactwell.demo.toured", "1"); localStorage.setItem("tactwell.tour", "go"); } } catch { /* private mode */ }

  // ---- the demo bar ----
  addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("div");
    bar.setAttribute("role", "region");
    bar.setAttribute("aria-label", "Demo");
    bar.innerHTML = '<span>Demo with sample data. Clicks change only this tab, and nothing is saved. Preview of the next version; the download is 0.1.5.</span>' +
      '<a class="dl" href="/download/">Download for Windows</a><a href="/">Back to the site</a>';
    bar.style.cssText = "position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:2147483647;display:flex;gap:14px;align-items:center;" +
      "padding:8px 10px 8px 16px;border-radius:999px;background:rgba(14,18,20,.92);border:1px solid rgba(255,255,255,.14);" +
      "font:13px system-ui,sans-serif;color:#cfd8d6;box-shadow:0 8px 30px rgba(0,0,0,.45);max-width:calc(100vw - 20px);flex-wrap:wrap;justify-content:center";
    for (const a of bar.querySelectorAll("a")) a.style.cssText = "color:#e8efe9;text-decoration:none;white-space:nowrap";
    bar.querySelector(".dl").style.cssText += ";background:#d9f2a5;color:#10150f;padding:6px 12px;border-radius:999px;font-weight:600";
    // Phones: sit under the top bar, clear of the tab bar, the chat box and the tour.
    if (matchMedia("(max-width: 767px)").matches) {
      bar.querySelector("span").textContent = "Demo with sample data; nothing is saved. Preview of the next version; the download is 0.1.5.";
      Object.assign(bar.style, { bottom: "auto", top: "56px", fontSize: "11.5px", gap: "6px 12px", padding: "6px 12px", borderRadius: "16px", width: "calc(100vw - 20px)" });
    }
    document.body.appendChild(bar);
  });
})();
