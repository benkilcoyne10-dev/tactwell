import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  SESSION_GAP_MS, applySync, emptyWalk, pace, paceLine, parseWalk, places, shellAssets, syncLine, tap, toSend, totals,
  undo, unsentCount, type Snapshot, type Walk,
} from "../src/walk.ts";

const at = (day: number, hour = 10, minute = 0) => new Date(2026, 11, day, hour, minute);
const kit = (over: Partial<Snapshot> = {}): Snapshot => ({ sheets: [], target: 125, required_min: 100, required_max: 200,
  collect_from: "2026-12-01", collect_by: "2027-01-04", due: "2027-01-05T17:00:00-06:00", ...over });
const start = (over: Partial<Walk> = {}): Walk => ({ ...emptyWalk(), where: "Library", kit: kit(), ...over });
const ids = (w: Walk) => w.sessions.map((s) => s.id);

test("taps count at once, on one sheet per outing", () => {
  let w = tap(start(), 1, at(2), "first-1");
  w = tap(w, 5, at(2, 10, 5), "unused-1");
  assert.deepEqual(ids(w), ["first-1"]);
  assert.deepEqual(totals(w, at(2, 10, 6)), { total: 6, today: 6, here: 6 });
  assert.equal(unsentCount(w), 6);
});

test("a new place, a long pause or a new day starts a new sheet", () => {
  let w = tap(start(), 1, at(2), "first-1");
  w = tap({ ...w, where: "Farmers market" }, 1, at(2, 10, 1), "market-1");
  w = tap(w, 1, new Date(at(2, 10, 1).getTime() + SESSION_GAP_MS), "later-1");
  w = tap(w, 1, at(3), "next-day");
  assert.deepEqual(ids(w), ["first-1", "market-1", "later-1", "next-day"]);
  assert.deepEqual(totals(w, at(3)), { total: 4, today: 1, here: 1 });
  assert.deepEqual(places(w), ["Farmers market", "Library"]);
});

test("undo takes back the last tap whole, and only this phone's taps", () => {
  let w = tap(tap(start(), 1, at(2), "first-1"), 5, at(2, 10, 1), "unused-1");
  w = undo(w, at(2, 10, 2));
  assert.equal(totals(w, at(2)).total, 1);
  w = undo(undo(w, at(2, 10, 3)), at(2, 10, 4));
  assert.equal(totals(w, at(2)).total, 0);
  assert.deepEqual(toSend(w).map((s) => s.count), [0]); // Basil is told the sheet is empty
});

test("the total lays unsent walks over Basil's sheets without counting any twice", () => {
  const server = kit({ sheets: [{ date: "2026-12-01", count: 20, where: "Fair" }, { date: "2026-12-02", count: 3, where: "Library", walk: "first-1" }] });
  const w: Walk = start({ kit: server, sessions: [{ id: "first-1", date: "2026-12-02", hour: 10, where: "Library", count: 7, rev: 9, synced: 4, at: at(2).getTime() }] });
  assert.deepEqual(totals(w, at(2, 10, 1)), { total: 27, today: 7, here: 7 });
  assert.equal(unsentCount(w), 4);
});

test("a sync marks what was sent, keeps taps made meanwhile, and a repeat sends nothing new", () => {
  let w = tap(start(), 3, at(2), "first-1");
  const sent = toSend(w);
  w = tap(w, 1, at(2, 10, 1), "unused-1"); // tapped while the request was in the air
  const back = kit({ sheets: [{ date: "2026-12-02", count: 3, where: "Library", walk: "first-1" }] });
  w = applySync(w, sent, { saved: ["first-1"], rejected: [], kit: back }, at(2, 10, 1));
  assert.equal(totals(w, at(2)).total, 4);
  assert.deepEqual(toSend(w).map((s) => s.count), [4]);
  w = applySync(w, toSend(w), { saved: ["first-1"], rejected: [], kit: kit({ sheets: [{ ...back.sheets[0], count: 4 }] }) }, at(2, 10, 2));
  assert.deepEqual(toSend(w), []);
  assert.equal(totals(w, at(2)).total, 4);
});

test("a refused sheet keeps its count and its reason and isn't resent; old sent sheets leave the phone", () => {
  let w = tap(start(), 2, at(2), "first-1");
  w = applySync(w, toSend(w), { saved: [], rejected: [{ id: "first-1", error: "check the phone's date" }], kit: kit() }, at(2));
  assert.equal(totals(w, at(2)).total, 2);
  assert.deepEqual(toSend(w), []);
  assert.match(w.sessions[0].error!, /date/);
  let old = tap(start(), 1, at(2), "old-one-1");
  old = applySync(old, toSend(old), { saved: ["old-one-1"], rejected: [], kit: kit() }, at(9));
  assert.deepEqual(ids(old), []);
  assert.deepEqual(old.undo, []);
});

test("the pace runs to Jan 4 and starts when collecting opens", () => {
  const before = pace(kit(), 0, new Date(2026, 10, 29, 12));
  assert.deepEqual(before, { phase: "before", goal: 125, days: 35, perDay: 4 });
  assert.equal(paceLine(before, kit(), 0), "4 a day from Dec 1 reaches 125 by Jan 4.");
  const late = pace(kit(), 105, new Date(2027, 0, 1, 12));
  assert.deepEqual(late, { phase: "open", goal: 125, days: 4, perDay: 5 });
  assert.equal(pace(kit(), 105, new Date(2027, 0, 5, 9)).perDay, null);
  assert.equal(pace(kit(), 105, new Date(2027, 0, 6)).phase, "closed");
});

test("no invented target: unknown without the clerk's number or a first connection", () => {
  const none = kit({ target: null, required_min: null, required_max: null });
  assert.match(paceLine(pace(none, 5, at(2)), none, 5), /clerk/);
  assert.match(paceLine(pace(null, 5, at(2)), null, 5), /Connect to Tactwell once/);
  assert.match(paceLine(pace(kit(), 130, at(2)), kit(), 130), /ready to check and file/);
  assert.match(paceLine(pace(kit(), 201, at(2)), kit(), 201), /no more than that/);
});

test("the status line says whether counts are safe", () => {
  assert.equal(syncLine(0, true, ""), "Saved to Tactwell");
  assert.equal(syncLine(3, false, ""), "3 to sync · no signal, kept on this phone");
  assert.equal(syncLine(3, true, "Failed to fetch"), "3 to sync · can't reach Tactwell, kept on this phone");
  assert.match(syncLine(3, true, "401 Unauthorized"), /isn't signed in/);
});

test("stored state survives a reload and junk is ignored", () => {
  const w = tap(start({ light: false }), 2, at(2), "first-1");
  assert.deepEqual(parseWalk(JSON.stringify(w)), w);
  assert.deepEqual(parseWalk("{oops"), emptyWalk());
  assert.deepEqual(parseWalk(JSON.stringify({ sessions: [{ id: 3 }], kit: 7 })).sessions, []);
});

test("the offline copy is stored only for the running build, and the service worker keeps and serves it", () => {
  const html = '<script type="module" crossorigin src="/assets/index-a.js"></script><link rel="stylesheet" href="/assets/index-a.css">';
  assert.deepEqual(shellAssets(html, "/assets/index-a.js", ["/assets/WalkScreen-b.js", "/api/candidacy", "/assets/index-a.js"]),
    ["/assets/index-a.js", "/assets/index-a.css", "/assets/WalkScreen-b.js"]);
  assert.equal(shellAssets(html, "/assets/index-old.js", []), null);
  const sw = readFileSync(join(import.meta.dirname, "..", "public", "sw.js"), "utf8");
  assert.match(sw, /k !== WALK_CACHE/);
  assert.match(sw, /searchParams\.has\("walk"\)/);
});
