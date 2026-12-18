import { test } from "node:test";
import assert from "node:assert/strict";
import { hearsNothing, levelToBar, liftFloor, micRetryMs, pcListens, pushLevel, spaceTalk } from "../src/lib.ts";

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

test("hold Space: every release stops the mic, and Space on a button is left alone", () => {
  const calls: string[] = [];
  const space = spaceTalk(() => calls.push("start"), () => calls.push("stop"));
  const key = (over: object = {}) => ({ code: "Space", repeat: false, target: null, preventDefault() {}, ...over }) as unknown as KeyboardEvent;
  space.down(key()); space.down(key({ repeat: true })); space.up(key()); // a quick tap, before the mic has opened
  assert.deepEqual(calls, ["start", "stop"]);
  space.down(key()); space.release(); space.up(key()); // the window lost focus mid-hold
  assert.deepEqual(calls, ["start", "stop", "start", "stop"]);
  space.down(key({ target: { closest: () => ({}) } })); space.up(key());
  assert.equal(calls.length, 4);
});

test("an always-listening mic that stops or fails to open is tried again, further apart, never past a minute", async () => {
  assert.deepEqual([0, 1, 2, 5, 30].map(micRetryMs), [2000, 4000, 8000, 60000, 60000]);
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../src/components/Console.tsx", import.meta.url), "utf8");
  assert.match(src, /getAudioTracks\(\)\[0\]\.onended = /);
  assert.match(src, /setMicError\(describeMicError\(e\)\);\s+retryMic\(\);/);
  assert.match(src, /window\.clearTimeout\(retry\.current\.timer\);/);
});
