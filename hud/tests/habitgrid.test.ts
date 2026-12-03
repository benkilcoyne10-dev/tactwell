import { test } from "node:test";
import assert from "node:assert/strict";
import { weeksGrid } from "../src/habitgrid.ts";

test("weeks run newest first, Monday on top, and the future is blank", () => {
  const w = weeksGrid("2026-10-26", "2026-11-04"); // a Wednesday
  assert.equal(w.length, 2);
  assert.deepEqual(w[0].days, ["2026-11-02", "2026-11-03", "2026-11-04", null, null, null, null]);
  assert.equal(w[1].days[0], "2026-10-26");
  assert.equal(w[1].days[6], "2026-11-01");
});

test("a month is named on the week it starts, not before it has", () => {
  assert.deepEqual(weeksGrid("2026-10-26", "2026-11-04").map((w) => w.month), ["", "Nov"]);
  assert.equal(weeksGrid("2026-11-30", "2026-11-30")[0].month, ""); // Dec 1 is tomorrow
  assert.equal(weeksGrid("2026-11-30", "2026-12-01")[0].month, "Dec");
});

test("a year across both clock changes has every day exactly once", () => {
  const days = weeksGrid("2025-12-01", "2026-11-30").flatMap((w) => w.days).filter(Boolean);
  assert.equal(days.length, 365);
  assert.equal(new Set(days).size, 365);
});
