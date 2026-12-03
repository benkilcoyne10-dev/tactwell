import { test } from "node:test";
import assert from "node:assert/strict";
import { api, failedTap } from "../src/api.ts";

// Audit of Nov 30, R17: many buttons post and move on, so a failed tap said nothing.
test("a tap that fails says why; a failed background read stays quiet", async () => {
  Object.assign(globalThis, { location: { search: "", hostname: "localhost" } }); // the sign-in reads the address bar
  const real = globalThis.fetch;
  const why = async (init: RequestInit, reply: () => Promise<Response>) => {
    globalThis.fetch = reply as typeof fetch;
    try { await api("/api/device", init); return "ok"; } catch (e) { return failedTap(e); } finally { globalThis.fetch = real; }
  };
  const down = () => Promise.reject(new TypeError("Failed to fetch"));
  const refused = async () => new Response('{"error":"the house isn\'t connected"}', { status: 503 });
  const proxy = async () => new Response("<html>bad gateway</html>", { status: 502, statusText: "Bad Gateway" });
  assert.equal(await why({ method: "POST" }, down), "Can't reach Tactwell right now");
  assert.equal(await why({ method: "POST" }, refused), "the house isn't connected");
  assert.equal(await why({ method: "DELETE" }, proxy), "502 Bad Gateway");
  assert.equal(await why({}, down), "");
  assert.equal(failedTap(new Error("play() was not allowed")), "");
});
