import { test } from "node:test";
import assert from "node:assert/strict";
import { GO_KEYS, goChord } from "../src/lib.ts";

test("g then a letter opens the page", () => {
  let s = goChord(null, "g", 1000);
  assert.deepEqual(s, { pendingAt: 1000, target: null });
  s = goChord(s.pendingAt, "t", 1500);
  assert.deepEqual(s, { pendingAt: null, target: "Today" });
  assert.equal(goChord(goChord(null, "g", 0).pendingAt, "P", 100).target, "Fresh start"); // shift-safe
  assert.equal(goChord(goChord(null, "g", 0).pendingAt, "i", 100).target, "Inbox"); // a section alias
  assert.equal(goChord(goChord(null, "g", 0).pendingAt, "g", 100).target, "Gym");
});

test("too slow, unknown, or no g first does nothing", () => {
  assert.deepEqual(goChord(0, "t", 5000), { pendingAt: null, target: null });
  assert.deepEqual(goChord(0, "z", 100), { pendingAt: null, target: null });
  assert.deepEqual(goChord(null, "t", 100), { pendingAt: null, target: null });
});

test("every letter is unique and single-character", () => {
  for (const k of Object.keys(GO_KEYS)) assert.equal(k.length, 1);
  const targets = Object.values(GO_KEYS).map(([t]) => t);
  assert.equal(new Set(targets).size, targets.length);
});
