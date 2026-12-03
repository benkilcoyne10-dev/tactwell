import { test } from "node:test";
import assert from "node:assert/strict";
import { councilStamp, daysLeftLabel, focalMission, freshBlockers, paceVsPlan, ringDash, ringLabel, tally, tallyTiles, type Mission } from "../src/missions.ts";

test("missions 2.0: the tally as tiles, worst first, empty statuses left out", () => {
  const t = tallyTiles({ on_track: 1, at_risk: 1, unknown: 2, behind: 0 });
  assert.deepEqual(t.map((x) => [x.n, x.word]), [[1, "At risk"], [1, "On track"], [2, "No data yet"]]);
  assert.equal(t[0].tone, "bad");
});

test("missions 2.0: a blocker already said on the card isn't said again", () => {
  const school = {
    detail: "0 signatures so far. The required range isn't known yet: ask the clerk.",
    next_move: { move: "Get the range", why: "At 0 signatures with no target, Basil can't tell (the clerk's required range plus 25%, once the clerk gives it).", source: "s" },
    blockers: ["no target yet (the clerk's required range plus 25%, once the clerk gives it)", "waiting for your yes"],
  };
  assert.deepEqual(freshBlockers(school), ["waiting for your yes"]);
  assert.deepEqual(freshBlockers({ detail: "", next_move: null as unknown as Mission["next_move"], blockers: ["no paying clients on file yet"] }),
    ["no paying clients on file yet"]);
});

const base: Mission = {
  id: "x", name: "X", outcome: "", why: "", unit: "signatures", kind: "total", value: 10, target: 150, progress: 0.067,
  status: "on_track", status_label: "on track", days_left: 30, deadline: "2027-01-05", source: "s", detail: "", line: "",
  proposed: false, pace: null, trend: [], next_move: { move: "Do it", why: "because 3", source: "s" }, blockers: [],
};
const m = (kw: Partial<Mission>): Mission => ({ ...base, ...kw });

test("the ring draws its share of the circle, with a sliver above zero and nothing at zero", () => {
  const c = 2 * Math.PI * 20;
  const [d, g] = ringDash(0.5, 20);
  assert.ok(Math.abs(d - c / 2) < 0.02 && Math.abs(d + g - c) < 0.02);
  assert.deepEqual(ringDash(null, 20), [0, c]);
  assert.deepEqual(ringDash(0, 20), [0, c]);
  assert.ok(ringDash(0.001, 20)[0] > 1.8); // 1.5% minimum so a start is visible
  assert.ok(Math.abs(ringDash(1.7, 20)[0] - c) < 0.02); // clamped
});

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

test("pace against plan: need vs doing, and only with a real forecast", () => {
  assert.equal(paceVsPlan(m({ pace: null })), null);
  assert.equal(paceVsPlan(m({ target: null, pace: { need_per_day: 2 } })), null);
  assert.deepEqual(paceVsPlan(m({ pace: { need_per_day: 4.2, per_day: 1.5 } })),
    { need: "4.2 a day", actual: "1.5 a day lately", enough: false });
  assert.deepEqual(paceVsPlan(m({ pace: { need_per_day: 0.3, per_day: 0.5 } })),
    { need: "2.1 a week", actual: "3.5 a week lately", enough: true });
  assert.deepEqual(paceVsPlan(m({ pace: { need_per_day: 4, per_day: null } })),
    { need: "4 a day", actual: "too early to say", enough: false });
  assert.deepEqual(paceVsPlan(m({ kind: "rate", target: 4, pace: { per_week: 2.5 } })),
    { need: "4 a week", actual: "2.5 a week lately", enough: false });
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

test("the council stamp names its Sunday and its cost", () => {
  assert.equal(councilStamp({ sunday: "2026-11-29", cost_line: "one model call, about $0.012" }),
    "Sun Nov 29 · one model call, about $0.012");
  assert.equal(councilStamp({ sunday: "2026-12-06", cost_line: "no model call" }), "Sun Dec 6 · no model call");
});

test("the tally reads worst first and skips empty counts", () => {
  assert.equal(tally({ on_track: 2, at_risk: 1, unknown: 1, behind: 0 }), "1 at risk · 2 on track · 1 no data yet");
  assert.equal(tally({}), "");
});
