import assert from "node:assert/strict";
import { test } from "node:test";
import { remainingLabel, STARTERS, surfaceFor } from "../src/missionModes.ts";

test("mission modes stay hidden until the feature is on", () => {
  assert.equal(surfaceFor(null, false), "off");
  assert.equal(surfaceFor({ enabled: false, active: false }, true), "off");
  assert.equal(surfaceFor({ enabled: true, active: false }, false), "idle");
});

test("an active mission picks the PC HUD or the phone remote", () => {
  const on = { enabled: true, active: true, name: "Workshop", minutes_left: 12, paused: false };
  assert.equal(surfaceFor(on, false), "hud");
  assert.equal(surfaceFor(on, true), "phone");
  assert.equal(remainingLabel(on), "Workshop · 12 min left");
  assert.equal(remainingLabel({ ...on, paused: true }), "Workshop · 12 min left · paused");
});

test("the four starter missions are the catalog", () => {
  assert.deepEqual(STARTERS.map((m) => m.id), ["workshop", "call_prep", "decompress", "deadline_sprint"]);
});
