import { test } from "node:test";
import assert from "node:assert/strict";
import { bandRows, type SinceSleptBand } from "../src/sinceslept.ts";

const base: SinceSleptBand = { basis: "overnight", since: "2026-11-28T22:00", items: [], night_shift: [], lines: [],
  say: "", moved: true, show: true };

test("since you slept: signs the delta and names the flip", () => {
  const rows = bandRows({ ...base, items: [{ mission: "school-board", name: "School board seat", from: 41, to: 44,
    delta: 3, unit: "signatures", status_from: "behind", status_to: "on_track", flipped: true, line: "" }] });
  assert.equal(rows[0].delta, "+3");
  assert.equal(rows[0].tone, "up");
  assert.equal(rows[0].text, "School board seat: 41 → 44 signatures, now on track");
});

test("since you slept: a status-only flip and the night shift", () => {
  const rows = bandRows({ ...base, items: [{ mission: "strength", name: "Strength", from: 3, to: 3, delta: 0,
    unit: "days", status_from: "on_track", status_to: "behind", flipped: true, line: "" }],
    night_shift: [{ task: "summarize", path: "a.md" }] });
  assert.equal(rows[0].text, "Strength is now behind");
  assert.match(rows[1].text, /Night shift finished "summarize"/);
});

test("since you slept: a drop reads as a minus", () => {
  const rows = bandRows({ ...base, items: [{ mission: "x", name: "X", from: 5, to: 4, delta: -1, unit: "u",
    status_from: null, status_to: "on_track", flipped: false, line: "" }] });
  assert.equal(rows[0].delta, "−1");
  assert.equal(rows[0].tone, "down");
});
