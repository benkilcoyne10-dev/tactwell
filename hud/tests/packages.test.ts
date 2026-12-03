import { test } from "node:test";
import assert from "node:assert/strict";
import { packageMarkers, type TimelinePkg } from "../src/lib.ts";

const now = new Date(2026, 11, 3, 9, 0); // Thu Dec 3, local time
const p = (id: string, status: string, expected: string | null, when = "", expected_end: string | null = null): TimelinePkg =>
  ({ id, label: `Item ${id}`, status, when, tone: "", expected, expected_end });

test("expected deliveries land on their day within the horizon", () => {
  const m = packageMarkers([
    p("a", "shipped", "2026-12-03", "Arriving today"),
    p("b", "shipped", "2026-12-04", "Arriving tomorrow"),
    p("c", "shipped", "2026-12-08", "Arriving Tue"), // past the 2-day horizon
    p("d", "ordered", null, "Ordered"), // no date: Arriving card only
    p("e", "delivered", "2026-12-03", "Delivered today"),
    p("f", "cancelled", "2026-12-03"),
  ], now);
  assert.deepEqual(m.map((x) => [x.id, x.day, x.note]), [["a", "2026-12-03", "arrives"], ["b", "2026-12-04", "arrives"]]);
});

test("out for delivery, late and delayed", () => {
  const m = packageMarkers([
    p("o", "out_for_delivery", "2026-12-03", "Out for delivery"),
    p("l", "shipped", "2026-11-30", "Late · was due Mon"),
    p("d", "delayed", "2026-12-04", "Delayed · now Fri"),
  ], now);
  const by = Object.fromEntries(m.map((x) => [x.id, x]));
  assert.equal(by.o.day, "2026-12-03"); assert.equal(by.o.tone, "glow"); assert.equal(by.o.note, "out for delivery");
  assert.equal(by.l.day, "2026-12-03"); assert.equal(by.l.tone, "warn"); assert.equal(by.l.note, "late");
  assert.equal(by.d.day, "2026-12-04"); assert.equal(by.d.tone, "warn"); assert.equal(by.d.note, "delayed");
});

test("a delivery window shows on its first day as by <weekday>", () => {
  const [m] = packageMarkers([p("w", "shipped", "2026-12-04", "Arriving Fri–Mon", "2026-12-07")], now);
  assert.equal(m.day, "2026-12-04");
  assert.match(m.note, /^by /);
  assert.equal(packageMarkers([p("w", "shipped", "2026-12-05", "x")], now, 3)[0].day, "2026-12-05");
});
