import { test } from "node:test";
import assert from "node:assert/strict";
import { bars, hm, type HoursRow } from "../src/missionhours.ts";

const row = (id: string, minutes: number, planned_min = 0): HoursRow =>
  ({ id, name: id, minutes, planned_min, share: null, line: "", sources: [] });

test("hours: formats minutes", () => {
  assert.equal(hm(45), "45m");
  assert.equal(hm(120), "2h");
  assert.equal(hm(95), "1h 35");
});

test("hours: the plan is the track, capped at full", () => {
  const [a, b] = bars([row("a", 60, 120), row("b", 200, 90)]);
  assert.equal(a.fill, 0.5);
  assert.equal(a.label, "1h of 2h");
  assert.equal(b.fill, 1);
  assert.equal(b.over, true);
});

test("hours: with no plan, the biggest mission sets the scale", () => {
  const [a, b] = bars([row("a", 120), row("b", 30)]);
  assert.equal(a.fill, 1);
  assert.equal(b.fill, 0.25);
  assert.equal(b.over, false);
});
