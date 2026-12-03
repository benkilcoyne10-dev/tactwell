import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// The server now names the engine on every model reply. The chat badge keys on "local" only, so "claude" and
// "backup" draw as they did when the field was missing.
test("the only engine the chat badges is local", () => {
  const src = readFileSync(new URL("../src/components/Console.tsx", import.meta.url), "utf8");
  const uses = [...src.matchAll(/\.engine\b[^\n]*/g)].map((m) => m[0]);
  assert.ok(uses.length > 0);
  for (const u of uses) assert.match(u, /^\.engine === "local"/);
});
