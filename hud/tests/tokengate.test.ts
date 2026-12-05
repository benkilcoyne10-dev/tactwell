import assert from "node:assert/strict";
import { test } from "node:test";
import { isLocalHost, needsToken, tokenFrom } from "../src/tokengate.ts";

test("only a page off the PC with no token must sign in first", () => {
  assert.equal(needsToken("deskpc.tail1234.ts.net", ""), true);
  assert.equal(needsToken("203.0.113.10", ""), true);
  assert.equal(needsToken("deskpc.tail1234.ts.net", "abc12345"), false);
  for (const h of ["localhost", "127.0.0.1", "[::1]", "::1", "basil.localhost"]) assert.equal(isLocalHost(h), true, h);
  assert.equal(needsToken("localhost", ""), false);
});

test("the token comes out of a pasted link or a bare token, and junk gives nothing", () => {
  assert.equal(tokenFrom("https://deskpc.tail1234.ts.net:8443/?token=Abc_123-xyz"), "Abc_123-xyz");
  assert.equal(tokenFrom("  https://x.ts.net/?a=1&token=Abc123456&b=2  "), "Abc123456");
  assert.equal(tokenFrom("Abc_123-xyz456"), "Abc_123-xyz456");
  assert.equal(tokenFrom("https://x.ts.net/"), "");
  assert.equal(tokenFrom("   "), "");
  assert.equal(tokenFrom("two words"), "");
});

test("a 401 on a page off the PC drops the stored token so the sign-in box returns; a 429 or a local 401 keeps it", async () => {
  const { api, signInNeeded } = await import("../src/api.ts");
  const store = new Map<string, string>([["basil.token", "stale-token-1234"]]);
  Object.assign(globalThis, {
    localStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) },
  });
  const real = globalThis.fetch;
  const reply = (status: number) => { globalThis.fetch = (async () => new Response('{"error":"no"}', { status })) as typeof fetch; };
  const tryApi = () => api("/api/today").catch(() => "failed");
  try {
    Object.assign(globalThis, { location: { search: "", hostname: "deskpc.tail1234.ts.net" } });
    reply(429); await tryApi();
    assert.equal(store.get("basil.token"), "stale-token-1234"); assert.equal(signInNeeded(), false);
    reply(401); await tryApi();
    assert.equal(store.has("basil.token"), false); assert.equal(signInNeeded(), true);
    // and it sends nothing more until a token is pasted
    let calls = 0; globalThis.fetch = (async () => { calls++; return new Response("{}"); }) as typeof fetch;
    await tryApi(); assert.equal(calls, 0);
    // on the PC itself a 401 changes nothing
    store.set("basil.token", "local-token-1234");
    Object.assign(globalThis, { location: { search: "", hostname: "localhost" } });
    reply(401); await tryApi();
    assert.equal(store.get("basil.token"), "local-token-1234");
  } finally { globalThis.fetch = real; }
});
