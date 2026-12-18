import assert from "node:assert/strict";
import { test } from "node:test";
import { bestLine, changes, restLine, type Draft } from "../src/workoutlog.ts";

const draft: Draft = { id: 1, text: "bench press, 3 sets of 5 at 185 pounds", kind: "strength", exercise: "bench press", sets: 3, reps: 5, weight_lb: 185 };

test("the record line names what was beaten, and is empty when nothing was", () => {
  assert.equal(bestLine({ new: ["weight", "e1rm"], first: false, weight: 185, e1rm: 211.6, text: "" }), "New best: 185 lb, estimated max 212 lb");
  assert.equal(bestLine({ new: ["weight"], first: false, weight: 187.5, e1rm: 200, text: "" }), "New best weight: 187.5 lb");
  assert.equal(bestLine({ new: ["e1rm"], first: false, weight: 180, e1rm: 225.6, text: "" }), "New best estimated max: 226 lb");
  assert.equal(bestLine({ new: [], first: true, weight: 185, e1rm: 212, text: "" }), "");
  assert.equal(bestLine(null), "");
});

test("the rest line", () => {
  assert.equal(restLine(180), "Rest 3:00");
  assert.equal(restLine(90), "Rest 1:30");
  assert.equal(restLine(0), "");
});

test("a save sends only what was changed, and refuses a number that isn't one", () => {
  assert.deepEqual(changes(draft, { exercise: "Bench press", sets: "3", reps: "5", weight: "185" }), {});
  assert.deepEqual(changes(draft, { exercise: "incline bench", sets: "2", reps: "5", weight: "155" }), { exercise: "incline bench", sets: 2, weight_lb: 155 });
  assert.equal(changes(draft, { exercise: "", sets: "three", reps: "5", weight: "185" }), null);
  assert.equal(changes(draft, { exercise: "", sets: "3", reps: "5", weight: "-5" }), null);
});
