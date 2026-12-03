import { test } from "node:test";
import assert from "node:assert/strict";
import { shortDate, signaturePace } from "../src/whatif.ts";

const BASE = { have: 0, min: 100, target: 125, from: "2026-12-01", today: "2026-11-27", lastDay: "2027-01-04" };

test("10 a day from Dec 1: the minimum on day 10, the buffer on day 13", () => {
  const p = signaturePace({ ...BASE, perDay: 10 });
  assert.equal(p.reachMin, "2026-12-10");
  assert.equal(p.reachTarget, "2026-12-13");
  assert.equal(p.collectingDays, 35); // Dec 1 to Jan 4
  assert.equal(p.byLastDay, 350);
  assert.equal(p.spareDays, 22); // Dec 13 to Jan 4
});

test("days away are skipped, and what's in hand counts", () => {
  const away = ["2026-12-05", "2026-12-06", "2026-12-07"];
  const p = signaturePace({ ...BASE, perDay: 10, away });
  assert.equal(p.reachMin, "2026-12-13"); // three days later
  assert.equal(p.awaySkipped, 3);
  const head = signaturePace({ ...BASE, perDay: 10, have: 95 });
  assert.equal(head.reachMin, "2026-12-01");
});

test("too slow: never reached, no spare days; unknown minimum still totals", () => {
  const slow = signaturePace({ ...BASE, perDay: 2 });
  assert.equal(slow.reachMin, null); // 35 days x 2 = 70: short of 100
  assert.equal(slow.byLastDay, 70);
  assert.equal(slow.spareDays, null);
  const edge = signaturePace({ ...BASE, perDay: 3, min: 105 });
  assert.equal(edge.reachMin, "2027-01-04"); // exactly on the last collecting day
  assert.equal(edge.spareDays, null); // the 125 buffer is never reached
  const open = signaturePace({ ...BASE, min: null, target: null, perDay: 5 });
  assert.equal(open.byLastDay, 175);
  assert.equal(open.reachTarget, null);
  assert.equal(shortDate("2026-12-13"), "Dec 13");
});

test("starting mid-window counts from today", () => {
  const p = signaturePace({ ...BASE, today: "2026-12-20", have: 60, perDay: 5 });
  assert.equal(p.reachMin, "2026-12-27");
  assert.equal(p.collectingDays, 16);
});
