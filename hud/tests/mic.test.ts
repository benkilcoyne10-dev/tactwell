import { test } from "node:test";
import assert from "node:assert/strict";
import { hearsNothing, levelToBar, liftFloor, pcListens, pushLevel } from "../src/lib.ts";

test("a HUD on Basil's PC stays off the mic while the PC's own listener runs", () => {
  assert.equal(pcListens(true, { pc_mic: true }), true);
  assert.equal(pcListens(true, { pc_mic: false }), false);
  assert.equal(pcListens(false, { pc_mic: true }), false); // a phone or a tablet: its own ears
  assert.equal(pcListens(true, null), false); // state not loaded yet
});

test("steady sound lifts the background so a long hands-free sentence can end", () => {
  const music = Array(20).fill(0.03);
  assert.equal(liftFloor(0.008, music, 2000), 0.008); // short sentences keep the old background
  const lifted = liftFloor(0.008, music, 6000);
  assert.ok(lifted * 1.8 > 0.03, String(lifted)); // the music now counts as quiet
  assert.equal(liftFloor(0.02, [0.01, ...music], 6000), 0.02); // a real pause in there: nothing to lift
});

test("level curve: silence flat, a voice about half, loud capped", () => {
  assert.equal(levelToBar(0), 0);
  assert.equal(levelToBar(0.003), 0);
  assert.equal(levelToBar(NaN), 0);
  const voice = levelToBar(0.05);
  assert.ok(voice > 0.4 && voice < 0.6, String(voice));
  assert.ok(levelToBar(0.01) > 0.15); // a quiet voice still moves
  assert.equal(levelToBar(0.9), 1);
});

test("scrolling meter keeps n bars, newest last", () => {
  assert.deepEqual(pushLevel([], 0.5, 3), [0, 0, 0.5]);
  assert.deepEqual(pushLevel([0.1, 0.2, 0.3], 0.4, 3), [0.2, 0.3, 0.4]);
});

test("hears nothing only when the whole window is near silent", () => {
  assert.equal(hearsNothing([0, 0.05, 0.02]), true);
  assert.equal(hearsNothing([0, 0.3, 0]), false);
  assert.equal(hearsNothing([]), false);
});
