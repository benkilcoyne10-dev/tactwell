import { test } from "node:test";
import assert from "node:assert/strict";
import { branches, kindColor } from "../src/lifegraph.ts";

test("one branch per kind, with its color and how many more the graph holds", () => {
  const out = branches({ subject: "x", center: null, second: [], found: 9, linked: [
    { kind: "loop", count: 8, items: [{ id: "loop:1", kind: "loop", label: "call" }] },
    { kind: "mission", count: 1, items: [{ id: "mission:a", kind: "mission", label: "School board" }] },
  ] });
  assert.deepEqual(out.map((b) => [b.name, b.count, b.more]), [["Open loops", 8, 7], ["Missions", 1, 0]]);
  assert.equal(out[1].color, "var(--color-sleep)");
  assert.equal(kindColor("unknown"), "var(--color-faint)");
});
