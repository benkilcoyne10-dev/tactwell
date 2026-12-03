import { test } from "node:test";
import assert from "node:assert/strict";
import { garminChip, reasonChip, reasonChips, seriesStats, verdict, weekTotals } from "../src/health.ts";

test("health: verdict follows Basil's score bands", () => {
  assert.equal(verdict(null), "No data");
  assert.equal(verdict(85), "Primed");
  assert.equal(verdict(80), "Primed");
  assert.equal(verdict(65), "Steady");
  assert.equal(verdict(40), "Take it easy");
});

test("health: each of Basil's reasons becomes a chip with an arrow and a tone", () => {
  assert.deepEqual(reasonChip("short sleep (5.2 h)"), { label: "Sleep", arrow: "▼", value: "5.2 h", tone: "warn" });
  assert.deepEqual(reasonChip("good sleep (7.9 h)"), { label: "Sleep", arrow: "▲", value: "7.9 h", tone: "good" });
  assert.deepEqual(reasonChip("resting HR +4 vs your week"), { label: "Resting HR", arrow: "▲", value: "4 bpm", tone: "warn" });
  assert.deepEqual(reasonChip("resting HR -3 vs your week"), { label: "Resting HR", arrow: "▼", value: "3 bpm", tone: "good" });
  assert.equal(reasonChip("HRV below your baseline").tone, "warn");
  assert.equal(reasonChip("HRV above your baseline").arrow, "▲");
  assert.equal(reasonChip("low body battery").label, "Body battery");
  // an unknown reason is shown as written, never dropped
  assert.deepEqual(reasonChip("no recent Garmin data"), { label: "No recent Garmin data", arrow: "", value: "", tone: "neutral" });
});

test("health: at most three chips, warnings first", () => {
  const chips = reasonChips(["good sleep (8.0 h)", "HRV above your baseline", "resting HR +5 vs your week", "low body battery"]);
  assert.equal(chips.length, 3);
  assert.deepEqual(chips.map((c) => c.tone), ["warn", "warn", "good"]);
  assert.deepEqual(reasonChips(undefined), []);
});

test("health: week totals", () => {
  assert.deepEqual(weekTotals([]), { sessions: 0, minutes: 0, avgHr: null });
  assert.deepEqual(
    weekTotals([{ duration_min: 45.4, avg_hr: 140 }, { duration_min: 30, avg_hr: null }, { duration_min: null, avg_hr: 130 }]),
    { sessions: 3, minutes: 75, avgHr: 135 },
  );
});

test("health: series stats skip gaps and need two days", () => {
  assert.equal(seriesStats([null, 5, null]), null);
  assert.deepEqual(seriesStats([4, null, 6, 8]), { min: 4, avg: 6, max: 8 });
});

test("health: the sync footer is one chip", () => {
  const ago = () => "2h ago";
  assert.deepEqual(garminChip(null, ago), { text: "Garmin · syncs every 4 h", tone: "neutral", detail: "" });
  assert.equal(garminChip({ at: 1, ok: true }, ago).text, "Garmin · synced 2h ago");
  const bad = garminChip({ at: 1, ok: false, error: "login expired" }, ago);
  assert.equal(bad.tone, "warn");
  assert.equal(bad.detail, "login expired");
});
