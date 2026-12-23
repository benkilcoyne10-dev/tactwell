import assert from "node:assert/strict";
import { test } from "node:test";
import { effortLine, openLift, target, type PlanRow } from "../src/trainplan.ts";

const row = (exercise: string, done = ""): PlanRow =>
  ({ exercise, sets: 3, reps: 8, range: "8–12", weight: 40, effort: 3, rest: 90, move: "reps", why: "", harder: null, done });

test("the target line says the weight, no weight, or that it is the first time", () => {
  assert.equal(target(row("squat")), "3 × 8 at 40 lb");
  assert.equal(target({ sets: 2, reps: 12, weight: 0 }), "2 × 12");
  assert.equal(target({ sets: 2, reps: 8, weight: null }), "2 × 8, you pick the weight");
});

test("effort and rest in plain words", () => {
  assert.equal(effortLine({ effort: 3, rest: 90 }), "Stop with 3 reps left, rest 1:30");
  assert.equal(effortLine({ effort: 1, rest: 180 }), "Stop with 1 rep left, rest 3:00");
});

test("the next lift to do is open, unless another was picked", () => {
  const rows = [row("squat", "8, 8 at 40 lb"), row("row"), row("press")];
  assert.equal(openLift(rows, ""), "row");
  assert.equal(openLift(rows, "press"), "press");
  assert.equal(openLift(rows, "gone after a swap"), "row");
  assert.equal(openLift([row("squat", "8 at 40 lb")], ""), "");
});
