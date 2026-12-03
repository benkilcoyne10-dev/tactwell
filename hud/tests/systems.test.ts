import { test } from "node:test";
import assert from "node:assert/strict";
import { subsystemRows, systemsVerdict } from "../src/systems.ts";

const s = (name: string, ok = true) => ({ name, ok, detail: "" });

test("systems: verdict names what's down, else errors today, else all normal", () => {
  assert.deepEqual(systemsVerdict([s("Gmail"), s("Voice", false)]), { word: "1 needs a look", line: "Voice", tone: "warn", ok: 1, total: 2 });
  assert.equal(systemsVerdict([s("A", false), s("B", false), s("C", false), s("D", false)]).line, "A and B +2");
  assert.equal(systemsVerdict([s("A", false), s("B", false), s("C", false)]).tone, "bad");
  assert.deepEqual(systemsVerdict([s("A")], 3), { word: "Running", line: "3 errors logged today", tone: "warn", ok: 1, total: 1 });
  assert.deepEqual(systemsVerdict([s("A"), s("B")]), { word: "All systems normal", line: "2 of 2 parts healthy", tone: "glow", ok: 2, total: 2 });
  assert.equal(systemsVerdict(undefined).line, "");
});

test("systems: trouble always shows; healthy parts fold past four rows", () => {
  const list = [s("A"), s("B"), s("C"), s("D"), s("E"), s("X", false)];
  const r = subsystemRows(list, false);
  assert.deepEqual(r.shown.map((x) => x.name), ["X", "A", "B", "C"]);
  assert.equal(r.hidden, 2);
  assert.equal(subsystemRows(list, true).shown.length, 6);
  const bad = [s("1", false), s("2", false), s("3", false), s("4", false), s("5", false), s("ok")];
  assert.deepEqual(subsystemRows(bad, false), { shown: bad.slice(0, 5), hidden: 1 });
});
