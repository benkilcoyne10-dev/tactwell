import assert from "node:assert/strict";
import { test } from "node:test";
import { change, geometry, inRange } from "../src/replay.ts";

const days = [{ day: "2026-11-01", value: 2, pace: 0 }, { day: "2026-11-20", value: 9, pace: 50 },
  { day: "2026-11-30", value: 14, pace: null }];

test("a mission replays only its real days, placed by date, with the change said in words", () => {
  assert.deepEqual(inRange(days, 14).map((d) => d.day), ["2026-11-20", "2026-11-30"]);
  assert.equal(inRange(days, 0).length, 3);
  assert.equal(change(days, 2), "+12 since Nov 1");
  assert.equal(change(days, 0), "where this range starts");
  const g = geometry(days, 320, 96);
  assert.equal(g.x("2026-11-01"), 4);
  assert.equal(g.x("2026-11-30"), 316);
  assert.ok(g.x("2026-11-20") > 160); // a 19-day gap looks like one
  assert.equal(g.pace.split("L").length, 2); // a day without a pace point isn't drawn on that line
});
