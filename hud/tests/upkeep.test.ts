import { test } from "node:test";
import assert from "node:assert/strict";
import { cycleLeft, ringDays, upkeepTiles, type UpkeepJob } from "../src/upkeep.ts";

const job = (status: UpkeepJob["status"], days_left: number | null, every_days = 90): UpkeepJob => ({ status, days_left, every_days });

test("upkeep: tiles count by status, worst first, empty ones left out", () => {
  const t = upkeepTiles([job("ok", 40), job("overdue", -3), job("not_started", null), job("not_started", null)]);
  assert.deepEqual(t.map((x) => [x.word, x.n]), [["Past date", 1], ["On schedule", 1], ["Not logged", 2]]);
  assert.deepEqual(upkeepTiles(undefined), []);
});

test("upkeep: the ring is the share of the cycle left", () => {
  assert.equal(cycleLeft(job("ok", 45, 90)), 0.5);
  assert.equal(cycleLeft(job("overdue", -5, 90)), 0);
  assert.equal(cycleLeft(job("ok", 200, 90)), 1);
  assert.equal(cycleLeft(job("not_started", null)), null);
});

test("upkeep: the ring's number", () => {
  assert.equal(ringDays(job("ok", 12)), "12d");
  assert.equal(ringDays(job("overdue", -3)), "-3d");
  assert.equal(ringDays(job("ok", 300, 365)), "10mo");
  assert.equal(ringDays(job("not_started", null)), "–");
});
