import { test } from "node:test";
import assert from "node:assert/strict";
import { continuityOn, deskMode, handoffLabel, pocketCards, pocketMode } from "../src/continuity.ts";

test("continuity stays hidden until the user turns it on", () => {
  assert.equal(continuityOn(null), false);
  assert.equal(continuityOn({ enabled: false, mode: "desk" }), false);
  assert.equal(pocketMode({ enabled: false, mode: "pocket" }), false);
  assert.equal(deskMode({ enabled: true, mode: "desk" }), true);
});

test("pocket cards keep checklist, loops and pending approvals at the top", () => {
  const cards = pocketCards({
    tasks: [{ title: "Call the plumber" }, { title: "Send notes" }],
    loops: [{ what: "Waiting on Sam" }],
    pending: [{ description: "Unlock the front door" }],
  });
  assert.deepEqual(cards.tasks.map((t) => t.title), ["Call the plumber", "Send notes"]);
  assert.equal(cards.loops[0].what, "Waiting on Sam");
  assert.equal(cards.pending[0].description, "Unlock the front door");
});

test("handoff labels name the one-tap action for phone and desk", () => {
  assert.equal(handoffLabel(true, ""), "Hand off to desk");
  assert.equal(handoffLabel(false, "desk"), "Take to phone");
  assert.equal(handoffLabel(false, ""), "Hand off to desk");
});
