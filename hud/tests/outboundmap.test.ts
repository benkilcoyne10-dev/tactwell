import { test } from "node:test";
import assert from "node:assert/strict";
import { ago, callers, hostRows, type Host } from "../src/outbound.ts";

const NOW = 1_800_000_000_000;
const host = (name: string, lastAgo: number, over: Partial<Host> = {}): Host => ({ host: name, first: NOW / 1000 - 900_000,
  last: NOW / 1000 - lastAgo, count: 3, modules: ["basil.integrations.google"], local: false, ...over });

test("rows split outside from home, newest contact first, with a new mark for a day", () => {
  const hosts = [host("a.example", 7200), host("b.example", 30, { first: NOW / 1000 - 30 }), host("127.0.0.1", 5, { local: true })];
  const out = hostRows(hosts, false, NOW);
  assert.deepEqual(out.map((r) => [r.host, r.when, r.fresh]), [["b.example", "just now", true], ["a.example", "2 h ago", false]]);
  assert.deepEqual(hostRows(hosts, true, NOW).map((r) => r.host), ["127.0.0.1"]);
});

test("callers read as short names without repeats", () => {
  assert.equal(callers(["basil.integrations.google", "basil.cos.google", "basil.server"]), "google, server");
  assert.equal(callers(["a.one", "a.two", "a.three", "a.four"]), "one, two, three +1");
  assert.equal(ago(NOW / 1000 - 3 * 86_400, NOW), "3 days ago");
  assert.equal(ago(NOW / 1000 - 600, NOW), "10 min ago");
});
