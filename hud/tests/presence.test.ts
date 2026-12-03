import { test } from "node:test";
import assert from "node:assert/strict";
import { greeting, lightLevel, motionShare, presence, screenBrightness, toGray } from "../src/presence.ts";

const flat = (v: number, n = 768) => new Uint8Array(n).fill(v);

test("gray conversion weights green most", () => {
  assert.deepEqual([...toGray([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255])], [76, 149, 28]);
});

test("someone moving counts, noise and a lamp switching on don't", () => {
  const a = flat(100);
  const walk = flat(100);
  for (let i = 0; i < 100; i++) walk[i] = 200;  // a body in a corner of the frame
  assert.ok(motionShare(a, walk) > 0.1);
  const noise = a.map((v, i) => v + (i % 2 ? 6 : -6));
  assert.equal(motionShare(a, noise), 0);
  assert.equal(motionShare(a, flat(160)), 0);  // the whole room brighter: exposure, not a person
  assert.equal(motionShare(new Uint8Array(0), a), 0);
});

test("light level and screen brightness", () => {
  assert.equal(lightLevel(flat(0)), 0);
  assert.equal(lightLevel(flat(255)), 1);
  assert.equal(screenBrightness(0), 0.35);   // dark room: dim, never black
  assert.equal(screenBrightness(1), 1);
  assert.ok(screenBrightness(0.25) > 0.35 && screenBrightness(0.25) < 1);
});

test("arrives after the room was empty, dims after three quiet minutes", () => {
  assert.deepEqual(presence({ moved: true, nowMs: 1_000_000, lastMotionMs: 0 }), { present: true, arrived: true });
  assert.deepEqual(presence({ moved: true, nowMs: 1_000_000, lastMotionMs: 990_000 }), { present: true, arrived: false });
  assert.deepEqual(presence({ moved: false, nowMs: 1_000_000, lastMotionMs: 900_000 }), { present: true, arrived: false });
  assert.deepEqual(presence({ moved: false, nowMs: 1_000_000, lastMotionMs: 800_000 }), { present: false, arrived: false });
  assert.deepEqual(presence({ moved: true, nowMs: 1_000_000, lastMotionMs: 800_000 }), { present: true, arrived: true });
});

test("greeting by the time of day", () => {
  assert.equal(greeting(7), "Morning, friend.");
  assert.equal(greeting(14), "Afternoon, friend.");
  assert.equal(greeting(21), "Evening, friend.");
  assert.equal(greeting(2), "Evening, friend.");
});
