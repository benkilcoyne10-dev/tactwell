import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

const code = readFileSync(new URL("../public/sw.js", import.meta.url), "utf8");
const html = (n: number) => `<!doctype html><script type="module" src="/assets/index-${n}.js"></script><link href="/assets/index-${n}.css">`;
type Net = (path: string) => Response | Promise<Response>;

/** The worker with a pretend phone around it: a cache, a PC to ask, and the events the browser would send. */
function phone(host = "home.tail1234.ts.net") {
  const origin = `https://${host}`, stores = new Map<string, Map<string, Response>>(), on: Record<string, (e: unknown) => void> = {};
  const key = (k: string | Request) => new URL(typeof k === "string" ? k : k.url, origin).href;
  const w = { net: (() => { throw new TypeError("no network"); }) as Net, asked: [] as string[] };
  const get = async (r: string | Request) => { const u = new URL(key(r)); w.asked.push(u.pathname); return w.net(u.pathname); };
  const open = async (name: string) => {
    const m = stores.get(name) ?? new Map<string, Response>();
    stores.set(name, m);
    const c = { match: async (k: string | Request) => m.get(key(k))?.clone(), put: async (k: string | Request, r: Response) => void m.set(key(k), r),
      delete: async (k: string | Request) => m.delete(key(k)), keys: async () => [...m.keys()].map((url) => ({ url })),
      addAll: async (l: string[]) => { for (const p of l) { const r = await get(p); if (!r.ok) throw new TypeError("bad"); m.set(key(p), r); } } };
    return c;
  };
  const self = { location: { origin, hostname: host }, addEventListener: (n: string, f: (e: unknown) => void) => { on[n] = f; }, skipWaiting() {}, clients: { claim() {} }, registration: {} };
  runInNewContext(code, { self, caches: { open, keys: async () => [...stores.keys()], delete: async (k: string) => stores.delete(k), match: async (k: string) => (await open("basil-shell-v6")).match(k) },
    fetch: get, Response, Headers, URL, URLSearchParams, setTimeout, clearTimeout, console, navigator: { onLine: true }, location: self.location,
    Request: class { url: string; constructor(u: string) { this.url = new URL(u, origin).href; } } });
  const fire = async (name: string, e: object) => { const waits: Promise<unknown>[] = []; on[name]({ waitUntil: (p: Promise<unknown>) => waits.push(p), ...e }); await Promise.all(waits); };
  const ask = async (path: string, req: object = {}) => {
    let out: Promise<Response> | undefined; const waits: Promise<unknown>[] = [];
    on.fetch({ request: { url: origin + path, method: "GET", mode: "cors", cache: "default", ...req }, respondWith: (p: Promise<Response>) => { out = p; }, waitUntil: (p: Promise<unknown>) => waits.push(p) });
    const res = await out; await Promise.all(waits);
    return res;
  };
  return { w, fire, ask, go: (o = {}) => ask("/", { mode: "navigate", ...o }), kept: () => [...(stores.get("basil-shell-v6")?.keys() ?? [])].map((u) => new URL(u).pathname) , open, names: () => [...stores.keys()] };
}
const page = (n: number): Net => (p) => new Response(p === "/" ? html(n) : `file ${p}`, { headers: { "Content-Type": p === "/" ? "text/html" : "text/javascript" } });

test("with the PC off, the app opens from the phone's own copy", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  t.w.net = () => { throw new TypeError("no network"); };
  assert.equal(await (await t.go())!.text(), html(1));
  assert.equal(await (await t.ask("/assets/index-1.js"))!.text(), "file /assets/index-1.js");
  assert.equal(await (await t.go({ isReloadNavigation: true }))!.text(), html(1));
});

test("a new build is fetched behind the open page, shown on reload, and the old code goes", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  t.w.net = page(2);
  assert.equal(await (await t.go())!.text(), html(1));
  assert.equal(await (await t.go({ isReloadNavigation: true }))!.text(), html(2));
  assert.ok(t.kept().includes("/assets/index-2.js") && !t.kept().includes("/assets/index-1.js"));
});

test("a build that only half arrives never replaces the one that works", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  t.w.net = (p) => (p.endsWith(".css") ? new Response("", { status: 503 }) : page(2)(p) as Response);
  await t.go();
  t.w.net = () => { throw new TypeError("no network"); };
  assert.equal(await (await t.go())!.text(), html(1));
});

test("a reload waits for the PC, but not for long, and a stopped server's error page is never shown", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  t.w.net = () => new Response("bad gateway", { status: 502 });
  assert.equal(await (await t.go({ isReloadNavigation: true }))!.text(), html(1));
});

test("nothing from /api is ever kept, and the page's own files are only the ones it may keep", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  assert.equal(await t.ask("/api/state"), undefined);
  await t.fire("message", { data: { type: "keep", files: ["/assets/TalkSheet-a.js", "/api/state", "https://elsewhere.test/x.js", 7] } });
  assert.ok(t.kept().includes("/assets/TalkSheet-a.js"));
  assert.ok(t.kept().every((p) => !p.startsWith("/api")) && !t.w.asked.includes("/api/state"));
});

test("on the PC itself every page comes straight from the server", async () => {
  const t = phone("127.0.0.1");
  t.w.net = page(1);
  await t.fire("install", {});
  assert.deepEqual(t.kept().filter((p) => p === "/" || p.startsWith("/assets")), []);
  assert.equal(await t.ask("/assets/index-1.js"), undefined);
});

test("an app update keeps the photos and the share that wait on the phone, and drops only old caches", async () => {
  const t = phone();
  t.w.net = page(1);
  await t.fire("install", {});
  // every cache the app itself opens must outlive an update
  const src = ["../src/photoQueue.ts", "../src/components/Console.tsx", "../src/components/PhoneHome.tsx"].map((f) => readFileSync(new URL(f, import.meta.url), "utf8")).join("\n");
  const own = [...new Set([...src.matchAll(/caches\.open\((?:"([\w-]+)"|BOX)\)/g)].map((m) => m[1] ?? /const BOX = "([\w-]+)"/.exec(src)![1]))];
  assert.deepEqual(own.sort(), ["basil-share", "tactwell-photos"]);
  for (const name of [...own, "basil-shell-v5", "basil-offline-day"]) await (await t.open(name)).put("/x", new Response("x"));
  await t.fire("activate", {});
  assert.deepEqual(t.names().sort(), ["basil-share", "basil-shell-v6", "tactwell-photos"]);
  assert.equal(await (await (await t.open("tactwell-photos")).match("/x"))!.text(), "x");
});
