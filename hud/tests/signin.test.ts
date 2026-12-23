import assert from "node:assert/strict";
import test from "node:test";

/** A phone at the PC's private address, with the server's answers scripted. */
function phone(search: string, answer: (key: string | null) => number) {
  const kept = new Map<string, string>();
  const calls: string[] = [];
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) };
  const loc = { search, href: `https://pc.example.ts.net/${search}`, hostname: "pc.example.ts.net", origin: "https://pc.example.ts.net", protocol: "https:", host: "pc.example.ts.net" };
  Object.assign(globalThis, { localStorage: store, sessionStorage: store, location: loc,
    history: { state: null, replaceState: () => { loc.search = ""; loc.href = loc.origin + "/"; } },
    fetch: async (path: string, init: RequestInit = {}) => {
      calls.push(path);
      const status = answer(new Headers(init.headers).get("X-Basil-Token"));
      return new Response(status === 200 ? '{"ticket":"t"}' : '{"error":"no"}', { status });
    } });
  return { calls, kept };
}

test("a wrong link is tried once, not ten times at once (ten refusals lock the phone out)", async () => {
  const { calls, kept } = phone("?token=wrong-key-1", () => 401);
  const { api, signInNeeded } = await import("../src/api.ts?wrong" as string);
  const all = await Promise.allSettled(["/api/state", "/api/today", "/api/inbox", "/api/plan"].map((p) => api(p)));
  assert.deepEqual(calls, ["/api/ws-ticket"]);
  assert.ok(all.every((r) => r.status === "rejected"));
  assert.equal(signInNeeded(), true);
  assert.equal(kept.has("basil.token"), false);
});

test("a link opened while the PC is ignoring this phone says to wait, not that the PC is off", async () => {
  const { calls, kept } = phone("?token=wrong-key-2", () => 429);
  const { api, REFUSED } = await import("../src/api.ts?wait" as string);
  await assert.rejects(api("/api/state"));
  assert.deepEqual(calls, ["/api/ws-ticket"]);
  assert.equal(kept.get(REFUSED), "wait");
});

test("a good link signs in and everything asked meanwhile still goes", async () => {
  const { calls, kept } = phone("?token=good-key-1", (k) => (k === "good-key-1" ? 200 : 401));
  const { api } = await import("../src/api.ts?good" as string);
  await Promise.all([api("/api/state"), api("/api/today")]);
  assert.deepEqual(calls, ["/api/ws-ticket", "/api/state", "/api/today"]);
  assert.equal(kept.get("basil.token"), "good-key-1");
});

test("a pasted key says in plain words what is wrong with it", async () => {
  let status = 401;
  phone("", () => status);
  const { tryKey } = await import("../src/api.ts?paste" as string);
  assert.match(await tryKey("x"), /doesn't accept that key/);
  status = 429;
  assert.match(await tryKey("x"), /15 minutes/);
  status = 200;
  assert.equal(await tryKey("x"), "");
  globalThis.fetch = () => Promise.reject(new TypeError("no network"));
  assert.match(await tryKey("x"), /can't reach your PC/);
});
