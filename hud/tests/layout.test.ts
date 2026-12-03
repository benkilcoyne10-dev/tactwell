import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { DEEPEST, ringLayout } from "../src/ringLayout.ts";

const src = (name: string) => readFileSync(join(import.meta.dirname, "..", "src", "components", name), "utf8");

test("team: the staff grid has a phone column that can shrink, so a long standing job can't push it off screen", () => {
  assert.match(src("Team.tsx"), /<ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">/);
});

test("day ring: centre text stays between 6a and 6p, labels inside the track, at every overlap depth", () => {
  const ring = src("DayRing.tsx");
  assert.match(ring, /const S = 232, C = S \/ 2;\r?\nconst R_SUN = 106, R_EV = 92, LANE = 11, W_EV = 9;/);
  assert.match(ring, /Math\.min\(a\.lane, DEEPEST\) \* LANE/);
  for (const deepest of [0, 1, 2, 3, 6]) {
    const { labelR, textShare } = ringLayout(deepest);
    const innermost = 92 - Math.min(deepest, DEEPEST) * 11 - 9 / 2; // the inner edge of the deepest lane drawn
    assert.ok((textShare * 232) / 2 <= labelR - 8, `text reaches the side labels at ${deepest}`);
    assert.ok(labelR + 8 <= innermost, `a label sits on the event track at ${deepest}`);
  }
  // the wall at 240 px with a clear day: room for "Free till 10 PM" at 15 px on one line
  assert.ok(ringLayout(0).textShare * 240 >= 115);
});

test("day ring: the daylight words have their own line, apart from sunrise and sunset", () => {
  assert.doesNotMatch(src("DayRing.tsx"), /↑ \{fmt\(r\)\}<\/span><span[^>]*>\{mid\}/);
});

test("vitals: 'today' is the local date, evening included", () => {
  const line = src("Sparkline.tsx").match(/const today = (.+?);/)?.[1];
  assert.equal(line, 'new Date().toLocaleDateString("sv")');
  // the locale gives the server's YYYY-MM-DD from local parts, in any timezone
  assert.equal(new Date(2026, 10, 29, 23, 30).toLocaleDateString("sv"), "2026-11-29");
  assert.equal(new Date(2026, 0, 5, 0, 5).toLocaleDateString("sv"), "2026-01-05");
});
