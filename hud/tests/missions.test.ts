import { test } from "node:test";
import assert from "node:assert/strict";
import { daysLeftLabel, focalMission, missionLine, ringLabel, type Mission } from "../src/missions.ts";

const base: Mission = {
  id: "x", name: "X", outcome: "", why: "", unit: "signatures", kind: "total", value: 10, target: 150, progress: 0.067,
  status: "on_track", status_label: "on track", days_left: 30, deadline: "2027-01-05", source: "s", detail: "", line: "",
  proposed: false, pace: null, trend: [], next_move: { move: "Do it", why: "because 3", source: "s" }, blockers: [],
};
const m = (kw: Partial<Mission>): Mission => ({ ...base, ...kw });

test("the ring reads a percent, or the bare count without a target", () => {
  assert.equal(ringLabel({ progress: 0.644, value: 97 }), "64%");
  assert.equal(ringLabel({ progress: null, value: 12 }), "12");
  assert.equal(ringLabel({ progress: null, value: null }), "–");
});

test("days left says over, today, and the singular right", () => {
  assert.equal(daysLeftLabel(null), "ongoing");
  assert.equal(daysLeftLabel(0), "due today");
  assert.equal(daysLeftLabel(1), "1 day left");
  assert.equal(daysLeftLabel(38), "38 days left");
  assert.equal(daysLeftLabel(-1), "1 day over");
  assert.equal(daysLeftLabel(-4), "4 days over");
});

test("the focal mission is the worst rated with a move, soonest deadline first; done never leads", () => {
  const ms = [
    m({ id: "a", status: "on_track", days_left: 3 }),
    m({ id: "b", status: "behind", days_left: 40 }),
    m({ id: "c", status: "behind", days_left: 10 }),
    m({ id: "d", status: "at_risk", next_move: null }),
    m({ id: "e", status: "done" }),
  ];
  assert.equal(focalMission(ms)?.id, "c");
  assert.equal(focalMission([m({ status: "done" })]), null);
  assert.equal(focalMission([]), null);
});


test("one line per mission: the count, and where the pace lands only when it lands short", () => {
  const stars = m({ value: 4, target: 25, unit: "GitHub stars", deadline: "2027-03-31", pace: { projected: 13 } });
  assert.equal(missionLine(stars), "4 of 25 GitHub stars, heading for 13 by Mar 31");
  assert.equal(missionLine({ ...stars, pace: { projected: 25 } }), "4 of 25 GitHub stars");
  assert.equal(missionLine(m({ kind: "rate", value: 4, target: 4, unit: "training days a week", pace: { per_week: 2.8 } })),
    "4 of 4 training days this week, 2.8 a week over the last four");
  assert.equal(missionLine(m({ value: null })), "nothing to measure yet");
});
