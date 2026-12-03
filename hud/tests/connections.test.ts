import { test } from "node:test";
import assert from "node:assert/strict";
import { categoryRows, serverLine, toolTiles } from "../src/connections.ts";

test("connections: tiles for servers up, tools and ask-first", () => {
  const servers = [
    { connected: true, read_tools: ["a", "b"], write_tools: ["w"] },
    { connected: false, read_tools: [], write_tools: [] },
  ];
  assert.deepEqual(toolTiles(servers, [{ name: "x", category: "c" }]).map((t) => [t.word, t.n, t.tone]),
    [["Servers up", "1/2", "warn"], ["Tools", "1", "faint"], ["Ask first", "1", "warn"]]);
  assert.deepEqual(toolTiles(undefined, undefined).map((t) => t.n), ["0", "0", "0"]);
});

test("connections: categories biggest first, tools by name", () => {
  const rows = categoryRows([
    { name: "zeta", category: "home" }, { name: "alpha", category: "home" }, { name: "mail", category: "comms" }, { name: "q", category: "" },
  ]);
  assert.deepEqual(rows.map((r) => [r.category, r.tools.map((t) => t.name)]),
    [["home", ["alpha", "zeta"]], ["comms", ["mail"]], ["other", ["q"]]]);
});

test("connections: one line per server", () => {
  assert.equal(serverLine({ connected: true, read_tools: ["a", "b"], write_tools: ["w"], skipped_writes: [], blocked_money: ["t1", "t2"] }),
    "2 read · 1 ask first · 2 money tools blocked");
  assert.equal(serverLine({ connected: true, read_tools: [], write_tools: [] }), "0 read");
});
