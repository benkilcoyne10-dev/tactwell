import { NAME } from "./brand.ts";
import { isLocalHost, needsToken } from "./tokengate.ts";

let memToken = "";
let trial = ""; // a link's token that would replace a saved one: used, but not saved until Basil takes it
let unproven = false; // straight from a link: one request tries it before the rest go, since ten refusals lock the phone out
let proof: Promise<unknown> | null = null;

/** The link that connects the Basil phone app (Android) to this Basil: his address and this screen's sign-in,
 *  handed over by a tap so nothing is typed. Empty where there's no token (on the PC itself). */
export function phoneAppPairLink(): string {
  const t = token();
  if (!t) return "";
  const q = `url=${encodeURIComponent(location.origin)}&token=${encodeURIComponent(t)}`;
  // not installed yet: come back here with the install steps, not to a Play Store page that says "Item not found"
  const back = encodeURIComponent(`${location.origin}/?basil_app=missing`);
  return `intent://pair?${q}#Intent;scheme=tactwell;package=app.tactwell;S.browser_fallback_url=${back};end`;
}

/** This device's own sign-in link, to carry it into the iPhone's Home Screen app; "" on the PC itself. */
export const signInLink = (): string => (token() ? `${location.origin}/?token=${encodeURIComponent(token())}` : "");

function token(): string {
  const fromUrl = new URLSearchParams(location.search).get("token");
  if (fromUrl) {
    memToken = fromUrl;
    unproven = true;
    // keep it (a bad link never overwrites a saved one), then take it out of the address bar so it never sits in
    // history or a screenshot
    try {
      const saved = localStorage.getItem("basil.token");
      if (saved && saved !== fromUrl) trial = fromUrl;
      else localStorage.setItem("basil.token", fromUrl);
    } catch { /* private mode: memory only */ }
    try {
      const url = new URL(location.href);
      url.searchParams.delete("token");
      history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    } catch { /* not a browser */ }
    return fromUrl;
  }
  if (trial) return trial;
  try {
    return localStorage.getItem("basil.token") ?? memToken;
  } catch {
    return memToken;
  }
}

// URLs that can't carry a header (WebSocket, <img>, <audio>, links) use a short-lived read-only ticket from
// POST /api/ws-ticket instead of the long-lived token (basil/tickets.py). Tickets last 10 minutes; a fresh one
// is fetched every 4, so a link built a moment ago keeps working.
const TICKET_USE_MS = 6 * 60_000;
let ticket = "";
let ticketAt = 0;
let pending: Promise<string> | null = null;

export function refreshTicket(): Promise<string> {
  if (!token()) return Promise.resolve("");
  if (ticket && Date.now() - ticketAt < 4 * 60_000) return Promise.resolve(ticket);
  pending ??= api<{ ticket: string }>("/api/ws-ticket", { method: "POST" })
    .then((r) => { ticket = r.ticket; ticketAt = Date.now(); return ticket; })
    .catch(() => "")
    .finally(() => { pending = null; });
  return pending;
}

/** Swap this device's sign-in: its own key (basil/devicekeys.py) replaces the master token from the next request on. */
export function setToken(t: string): void {
  trial = "";
  memToken = t;
  try { localStorage.setItem("basil.token", t); } catch { /* private mode: memory only */ }
  ticket = "";
  ticketAt = 0; // the next link gets a ticket minted with the new key
}

export function withToken(path: string): string {
  if (!token()) return path; // on the PC itself (no token set) nothing is needed
  const sep = path.includes("?") ? "&" : "?";
  if (ticket && Date.now() - ticketAt < TICKET_USE_MS) {
    void refreshTicket(); // keeps the next link fresh
    return `${path}${sep}ticket=${encodeURIComponent(ticket)}`;
  }
  void refreshTicket();
  return `${path}${sep}token=${encodeURIComponent(token())}`; // only until the first ticket arrives
}

/** A request Basil didn't take. `write`: it was a tap's own action, not a plain read. */
export class ApiError extends Error { write = false; status = 0; }   // status 0: no answer at all
const failed = (message: string, method?: string, status = 0) =>
  Object.assign(new ApiError(message), { write: Boolean(method) && method !== "GET", status });
/** What to tell the user about a failure nothing else handled: only a tap's own request, "" for anything else. */
export const failedTap = (reason: unknown): string => (reason instanceof ApiError && reason.write ? reason.message : "");

export const REFUSED = "tactwell.refused"; // this visit's sign-in was refused, so the sign-in screen says why
/** Forget a rejected sign-in on a page off the PC, and tell the sign-in screen to come back. */
export function dropRejectedToken(why = "1"): void {
  memToken = "";
  try {
    localStorage.removeItem("basil.token");
    // a removed phone keeps nothing it had read
    for (const k of Object.keys(localStorage)) if (k.startsWith("basil.swr")) localStorage.removeItem(k);
    sessionStorage.setItem(REFUSED, why);
  } catch { /* private mode */ }
  ticket = "";
  ticketAt = 0;
  try { dispatchEvent(new Event("basil:signin")); } catch { /* not a browser */ }
}
/** Try a typed or pasted key with one request, before the page uses it. "" when the PC takes it, else what is wrong. */
export async function tryKey(key: string): Promise<string> {
  const res = await fetch("/api/ws-ticket", { method: "POST", headers: { "X-Basil-Token": key } }).catch(() => null);
  if (!res) return "This phone can't reach your PC. Check that the PC is on, and that this phone has Tailscale on.";
  if (res.status === 429) return "Too many wrong keys, so your PC is ignoring this phone for 15 minutes. Then scan a new code.";
  if (res.status === 401) return "Your PC doesn't accept that key. Get a new one there with Connect a phone.";
  return res.ok ? "" : "Your PC had a problem signing this phone in. Try again in a minute.";
}
/** This page has no sign-in token and isn't on the PC: it shows the sign-in screen and sends nothing to Basil. */
export const signInNeeded = (): boolean => needsToken(location.hostname, token());

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  if (signInNeeded()) throw failed(`Sign in to ${NAME} first: open the full link once`, init.method);
  if (unproven && path !== "/api/ws-ticket") {
    await (proof ??= refreshTicket().finally(() => { unproven = false; proof = null; }));
    if (signInNeeded()) throw failed(`Sign in to ${NAME} first: open the full link once`, init.method);
  }
  const headers = new Headers(init.headers);
  const t = token();
  if (t) headers.set("X-Basil-Token", t);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const res = await fetch(path, { ...init, headers, body }).catch((e: Error) => {
    throw e.name === "TypeError" ? failed(`Can't reach ${NAME} right now`, init.method) : e; // an abort stays an abort
  });
  const tried = Boolean(trial) && t === trial;
  if (tried) {
    // only a ticket proves it: some routes answer anyone. Refused: this request fails and the saved one is back
    if (res.status === 401 || (unproven && res.status === 429)) { trial = ""; memToken = ""; }
    else if (res.ok && path === "/api/ws-ticket") setToken(t);
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { if (res.ok) throw e; } // a proxy's error page isn't JSON
  // a wrong stored token must not stick; a refused link's token was never stored, so the saved one stays
  if (res.status === 401 && t && !tried && !isLocalHost(location.hostname)) dropRejectedToken();
  // locked out before the link was ever taken: say so, not "the PC is off"
  if (res.status === 429 && unproven && t && !tried && !isLocalHost(location.hostname)) dropRejectedToken("wait");
  if (path === "/api/ws-ticket") unproven = false; // the link has had its one try
  if (!res.ok) throw failed((data && data.error) || `${res.status} ${res.statusText}`, init.method, res.status);
  return data as T;
}

export const post = <T = unknown>(path: string, json: unknown = {}) => api<T>(path, { method: "POST", json });
export const patch = <T = unknown>(path: string, json: unknown) => api<T>(path, { method: "PATCH", json });
export const del = <T = unknown>(path: string) => api<T>(path, { method: "DELETE" });

/** The WebSocket URL with its own one-time ticket (fetched first, so the token never goes in the URL). Only a socket
 * opened this way works; a link's ticket opens pictures and sound only. */
export async function wsUrl(): Promise<string> {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${location.host}/ws`;
  if (!token()) return url;
  try {
    const { ticket: once } = await api<{ ticket: string }>("/api/ws-ticket", { method: "POST", json: { socket: true } });
    return `${url}?ticket=${encodeURIComponent(once)}`;
  } catch {
    return withToken(url); // Basil can't be reached: the connect fails and is tried again
  }
}
