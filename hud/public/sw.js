// Tactwell's service worker: makes the HUD installable as a phone app and shows a friendly
// screen when Tactwell's PC can't be reached. It keeps the app's own code on the phone, so it opens at once and also
// with the PC off. It never caches API data or camera frames.
const SHELL = "basil-shell-v6";
// The offline page: says which side is down (this phone, or the PC running
// Tactwell), and shows nothing from the day, so nothing on it can be mistaken for live data.
const OFFLINE = `<!doctype html><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Tactwell</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#101d1b;color:#eef1f2;font-family:system-ui;text-align:center;padding:24px;box-sizing:border-box">
<main role="status" style="max-width:30ch"><h1 id=h style="font-size:22px;font-weight:600;margin:0 0 10px">Tactwell is out of reach</h1>
<p id=w style="color:#a8b2b8;margin:0 0 10px">The PC running Tactwell is off, asleep or not on this network.</p>
<p style="color:#a8b2b8;margin:0 0 14px">This phone has no copy of the app yet, so nothing from your day is shown here and nothing here can be out of date. Messages you typed before losing the connection stay queued and go once it's back.</p>
<p id=s style="color:#8e989f;font-size:13px">Checking again in a few seconds…</p>
<button onclick="location.reload()" style="margin-top:4px;padding:12px 20px;border-radius:12px;border:0;background:#7e9fd9;color:#0b1220;font-weight:600;font-size:15px">Try again now</button>
</main>
<script>
const where = () => {
  const off = navigator.onLine === false;
  document.getElementById("h").textContent = off ? "This phone is offline" : "Tactwell is out of reach";
  document.getElementById("w").textContent = off ? "Wi-Fi and mobile data look off. Tactwell opens again once this phone is back online."
    : "The PC running Tactwell is off, asleep or not on this network. If it is on, turn on Tailscale in this phone.";
};
where();
addEventListener("online", () => { where(); location.reload(); });
addEventListener("offline", where);
// restarts for updates take a few seconds; come back by ourselves as soon as it answers.
let n = 0;
setInterval(async () => {
  n++;
  try { const r = await fetch("/api/ping", { cache: "no-store" }); if (r.ok) location.reload(); } catch (e) {}
  document.getElementById("s").textContent = n < 20 ? "Checking again in a few seconds…" : "Still trying. If this lasts, the PC may be off or asleep.";
}, 3000);
</script></body>`;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/icon-192.png", "/favicon.svg"])).then(() => freshShell().catch(() => {})).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== SHARE_CACHE && k !== PHOTOS).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
// Phone notifications from Tactwell (alerts, reminders). The message arrives encrypted end to end.
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = { body: event.data ? event.data.text() : "" }; }
  // The morning briefing carries a Play button: it opens Tactwell and starts the episode in his own voice,
  // streamed from the PC (over Tailscale when away).
  const actions = Array.isArray(data.actions) ? data.actions.slice(0, 2) : [];
  const tag = data.tag || "basil";
  // `silent` (a landing brief after midnight): it waits in the shade without a sound or buzz
  const shown = self.registration.showNotification(data.title || "Tactwell", {
    body: data.body || "", tag, renotify: !data.silent, silent: Boolean(data.silent), actions,
    requireInteraction: Boolean(data.expires_in),
    icon: "/icon-192.png", badge: "/icon-192.png",
    data: { url: data.url || "/", play_url: data.play_url || "", acts: data.acts || {}, opens: data.opens || {} },
  });
  // The app icon's number (what needs the user) rides along with every push, so it's right with the app closed.
  if (typeof data.badge === "number" && self.navigator && "setAppBadge" in self.navigator) {
    (data.badge > 0 ? self.navigator.setAppBadge(data.badge) : self.navigator.clearAppBadge()).catch(() => {});
  }
  // A confirm request lasts only as long as its window (2 minutes): close it when that runs out, so a stale
  // "Confirm?" never sits in the shade.
  const ttl = Math.min(Number(data.expires_in) || 0, 240);
  event.waitUntil(!ttl ? shown : shown.then(() => new Promise((done) => setTimeout(done, ttl * 1000)))
    .then(() => self.registration.getNotifications({ tag })).then((list) => list.forEach((n) => n.close())));
});
// "Done" / "Snooze" buttons run right from the notification: each carries its own one-time URL on
// /api/push/act/, so nothing opens and no API token is needed. A quiet notice confirms what happened.
async function runAct(path, tag, url) {
  let text = "Couldn't reach Tactwell. Open the app to finish it.";
  try {
    const r = await fetch(path, { method: "POST", cache: "no-store" });
    const j = await r.json().catch(() => ({}));
    text = r.ok ? (j.text || "Done.") : (j.error || "That button has expired.");
  } catch (e) {}
  return self.registration.showNotification("Tactwell", {
    body: text, tag, silent: true, renotify: false, icon: "/icon-192.png", badge: "/icon-192.png", data: { url },
  });
}
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  if (event.action === "later") return; // "Not now": it is off the screen, and nothing else happens
  const d = event.notification.data || {};
  const act = event.action && d.acts && d.acts[event.action];
  if (act && String(act).startsWith("/api/push/act/")) {
    event.waitUntil(runAct(act, event.notification.tag || "basil", d.url || "/"));
    return;
  }
  // "Confirm…" only ever opens Tactwell on the confirm sheet: the yes (and the PIN) happen there, never here
  const opened = event.action && d.opens && d.opens[event.action];
  const url = (opened && /^\/\?confirm=[0-9a-f]{1,16}$/.test(opened) && opened)
    || (event.action === "play" && d.play_url) || d.url || "/";
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
    for (const w of wins) {
      // already open: bring it forward and switch it to the screen the notification is about
      if ("focus" in w) { w.postMessage({ type: "basil:open", url }); return w.focus(); }
    }
    return self.clients.openWindow(url);
  }));
});

// Share sheet → Tactwell. Screenshots stay on the phone in a small cache until the chat sends them with the user's
// message (the HUD holds the API token, this worker never does). Text, links and titles ride the URL.
const SHARE_CACHE = "basil-share";
// photos taken with the PC off wait here (src/photoQueue.ts); an app update must never drop them
const PHOTOS = "tactwell-photos";
async function takeShare(req) {
  const params = new URLSearchParams({ chat: "1" });
  try {
    const form = await req.formData();
    for (const k of ["title", "text", "url"]) {
      const v = form.get(k);
      if (typeof v === "string" && v) params.set(`share_${k}`, v.slice(0, 2000));
    }
    const files = form.getAll("image").filter((f) => f && typeof f !== "string" && String(f.type).startsWith("image/")).slice(0, 3);
    if (files.length) {
      const cache = await caches.open(SHARE_CACHE);
      for (const k of await cache.keys()) await cache.delete(k); // only the latest share is kept
      const ids = [];
      for (const f of files) {
        const id = `/shared/${Date.now().toString(36)}-${ids.length}`;
        await cache.put(id, new Response(f, { headers: { "Content-Type": f.type } }));
        ids.push(id);
      }
      params.set("share_images", ids.join(","));
    }
  } catch (e) {
    params.set("share_note", "image");
  }
  return Response.redirect(`/?${params}`, 303);
}

// The app's own files (the start page and its hashed code, never /api) stay on the phone. The PC's own browser doesn't
// need them: there the page always comes straight from the PC.
const HERE = /^(localhost|127\.0\.0\.1|\[::1\])$|\.localhost$/.test(self.location.hostname);
const OWN = /^\/(assets|fonts)\//;

/** Fetch the start page; when it changed, keep its code first and the page last, so a kept page never points at code
 *  that isn't here. Returns the server's answer. */
async function freshShell() {
  const res = await fetch("/", { cache: "no-cache" });
  if (HERE || res.status !== 200 || !(res.headers.get("Content-Type") || "").includes("text/html")) return res;
  const cache = await caches.open(SHELL), kept = await cache.match("/");
  const html = await res.clone().text();
  if (kept && await kept.text() === html) return res;
  const code = [...new Set(html.match(/\/assets\/[\w.-]+/g) || [])];
  await cache.addAll(code);
  await cache.put("/", res.clone());
  if (kept) for (const k of await cache.keys()) { // the last build's code; the open page still finds it on the PC
    const path = new URL(k.url).pathname;
    if (path.startsWith("/assets/") && !code.includes(path)) await cache.delete(k);
  }
  return res;
}
const late = (ms) => new Promise((_, no) => setTimeout(() => no(new Error("slow")), ms));

/** The kept page at once, brought up to date behind it. A reload asks the PC first (that is how a new build is taken),
 *  but waits three seconds at most. */
async function openShell(event) {
  const kept = await (await caches.open(SHELL)).match("/");
  if (!kept) return null;
  const fresh = freshShell();
  event.waitUntil(fresh.catch(() => {}));
  if (!event.request.isReloadNavigation && event.request.cache === "default") return kept;
  return Promise.race([fresh, late(3000)]).then((r) => (r.status === 200 ? r : kept), () => kept);
}
async function ownFile(req) {
  const cache = await caches.open(SHELL), hit = await cache.match(req, { ignoreVary: true });
  if (hit) return hit;
  const res = await fetch(req);
  if (res.status === 200) await cache.put(req, res.clone()).catch(() => {});
  return res;
}
// the first visit loads before this worker runs: the page says which files it used, so the next open needs no PC
self.addEventListener("message", (event) => {
  const list = event.data && event.data.type === "keep" && Array.isArray(event.data.files) ? event.data.files : [];
  if (HERE) return;
  const files = list.filter((f) => typeof f === "string" && OWN.test(f)).slice(0, 80);
  event.waitUntil(Promise.all(files.map((f) => ownFile(new Request(f)).catch(() => {}))));
});

const outOfReach = () => new Response(OFFLINE, { headers: { "Content-Type": "text/html; charset=utf-8" } });

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method === "POST" && url.pathname === "/share-target") {
    event.respondWith(takeShare(req));
    return;
  }
  if (req.mode === "navigate") {
    // Tactwell restarting behind Tailscale answers 502-504: that is out of reach too, and the offline page retries
    const open = () => fetch(req).then((res) => (res.status >= 502 && res.status <= 504 ? outOfReach() : res), outOfReach);
    event.respondWith(HERE || url.pathname !== "/" ? open() : openShell(event).then((r) => r || open(), open));
    return;
  }
  if (!HERE && req.method === "GET" && url.origin === self.location.origin && OWN.test(url.pathname)) event.respondWith(ownFile(req));
});
