import { test } from "node:test";
import assert from "node:assert/strict";
import { standingChip, teamTiles } from "../src/team.ts";

test("team: tiles count staff, who's working and jobs done; finds only when waiting", () => {
  const staff = [{ working: [1], jobs_done: 4 }, { working: [], jobs_done: 7 }];
  const work = [
    { status: "done", cost_usd: 0, started_at: 0, verdict: { found: true }, response: "" },
    { status: "done", cost_usd: 0, started_at: 0, verdict: { found: true }, response: "in" },
  ];
  assert.deepEqual(teamTiles(staff, work).map((t) => [t.word, t.n, t.tone]), [
    ["On staff", "2", "faint"], ["Working now", "1", "glow"], ["Jobs done", "11", "faint"], ["Find for you", "1", "warm"],
  ]);
  assert.deepEqual(teamTiles(undefined, undefined).map((t) => t.n), ["0", "0", "0"]);
});

test("team: standing orders as short chips", () => {
  assert.equal(standingChip({ task: "x", at: "07:00", days: "daily" }), "Daily 7 AM");
  assert.equal(standingChip({ task: "x", at: "02:30", days: "daily", kind: "watch" }), "Nightly 2:30 AM");
  assert.equal(standingChip({ task: "x", at: "21:00", days: "Mon,Thu", kind: "hunt" }), "Hunting Mon,Thu 9 PM");
  assert.equal(standingChip({ task: "x", at: "12:00", days: "weekends" }), "Weekends 12 PM");
  assert.equal(standingChip(null), "");
});
