import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { glanceEvent } from "../src/lib.ts";
import { nightUrgent } from "../src/lib.ts";
import { catchUpThread, degrees, houseHeadline, houseSecure, litRooms, protocolSaid, unlockedDoors, unreadDoors,
  controllable, thermostatSteps,
  weekChange } from "../src/truth.ts";

test("lock up says what the server says, and warns when a step failed", () => {
  const text = "Lockdown. Couldn't do: anything in the house (it isn't connected).";
  assert.deepEqual(protocolSaid({ text, failed: ["anything in the house (it isn't connected)"] }), { text, warn: true });
  assert.deepEqual(protocolSaid({ text: "Doors locked.", failed: [] }), { text: "Doors locked.", warn: false });
});

test("no report is never a success", () => {
  assert.equal(protocolSaid(undefined).warn, true);
  assert.equal(protocolSaid({ failed: ["front door locked (timeout)"] }).text, "Couldn't do: front door locked (timeout)");
});

test("an unread house is not 'lights already off'", () => {
  assert.equal(litRooms({ connected: false, rooms: {} }).unread, true);
  assert.equal(litRooms(undefined).unread, true);
  assert.deepEqual(litRooms({ rooms: { den: { light: { on: false } }, hall: { light: { on: true } } } }),
    { rooms: ["hall"], unread: false });
});

test("the quick look says when the next event is tomorrow", () => {
  const ev = { title: "Dentist", start: "2026-12-01T09:00:00", end: "2026-12-01T10:00:00" };
  const fmt = () => "9:00 AM";
  assert.equal(glanceEvent([ev], Date.parse("2026-11-30T20:00:00"), fmt)?.when, "tomorrow at 9:00 AM");
  assert.equal(glanceEvent([ev], Date.parse("2026-12-01T06:00:00"), fmt)?.when, "at 9:00 AM");
});

test("a thermostat with no reading shows a dash, never 0 or a crash", () => {
  assert.equal(degrees(undefined), "—");
  assert.equal(degrees(null), "—");
  assert.equal(degrees(68.4), "68°");
});

test("after a dropped link, missed turns appear once and a half reply is replaced", () => {
  const turn = (ts: number, role: "you" | "basil", text: string) => ({ ts, role, text, session: "console", surface: "chat" });
  const shown = [
    { role: "basil" as const, text: "Morning.", ts: 100 },
    { role: "you" as const, text: "What's next?", ts: 500 },
    { role: "basil" as const, text: "Your next", ts: 501, streaming: true },
    { role: "you" as const, text: "add milk", ts: 510, qid: "q1" },
  ];
  const turns = [turn(100, "basil", "Morning."), turn(501, "you", "What's next?"), turn(505, "basil", "Your next step is the form."),
    turn(900, "you", "add milk"), turn(902, "basil", "Added.")];
  assert.deepEqual(catchUpThread(turns, shown).map((m) => m.text),
    ["Morning.", "What's next?", "Your next step is the form.", "add milk", "Added."]);
});

test("a reply still arriving is left alone, and nothing missed changes nothing", () => {
  const shown = [{ role: "basil" as const, text: "Working", ts: 100, streaming: true }];
  assert.equal(catchUpThread([], shown), shown);
});

test("no week change without an average, or for a total still growing", () => {
  assert.equal(weekChange(12, null), null);
  assert.equal(weekChange(900, 8000, true), null);
  assert.equal(weekChange(66, 60), 0.1);
});

test("the service worker treats a restarting Basil as out of reach, and the app view offers no key swap", () => {
  const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
  assert.match(read("public/sw.js"), /res\.status >= 502 && res\.status <= 504 \? outOfReach\(\) : res/);
  assert.match(read("src/components/DeviceKeysCard.tsx"), /data\.me === "master" && !inApp && \(\s*<button/);
});

const shut = () => ({ open: false });

test("a house is secure only when it has locks and they all report locked", () => {
  assert.equal(houseSecure({ locks: {}, garage: shut() }), false);
  assert.equal(houseSecure({ locks: { front: { locked: true } }, garage: shut() }), true);
  assert.equal(houseSecure({ locks: { front: { locked: true }, back: { locked: false } }, garage: shut() }), false);
  assert.equal(houseSecure({ locks: { front: { locked: true } }, garage: { open: true } }), false);
});

test("an offline or unmapped lock or garage is never told as locked, closed or unlocked", () => {
  const front = { name: "Front door", locked: true };
  const gone = { locks: { front, back: { name: "Back door", locked: null } }, garage: { open: null } };
  assert.equal(houseSecure(gone), false);
  assert.deepEqual(unlockedDoors(gone), []);
  assert.deepEqual(unreadDoors(gone), ["Back door", "garage"]);
  assert.deepEqual(houseHeadline(gone), { text: "Can't read Back door, garage", warn: true });
  assert.deepEqual(nightUrgent(gone), []);
  // a garage that isn't set up: the doors are locked, but nothing is called all secure
  const noGarage = { locks: { front }, garage: { open: null, available: false } };
  assert.equal(houseSecure(noGarage), false);
  assert.deepEqual(houseHeadline(noGarage), { text: "Doors locked", warn: false });
  assert.deepEqual(houseHeadline({ locks: { front }, garage: shut() }), { text: "All secure", warn: false });
  // something open comes before something unread
  const open = { locks: { back: { name: "Back door", locked: false } }, garage: { open: null } };
  assert.deepEqual(houseHeadline(open), { text: "1 door unlocked", warn: true });
});

test("the house screens read locks and the garage as true, false or unknown, never by falsiness", () => {
  for (const f of ["Floorplan", "HomeMap", "CommandPalette", "StationHome", "Today", "TodayMore"]) {
    const src = readFileSync(new URL(`../src/components/${f}.tsx`, import.meta.url), "utf8");
    assert.doesNotMatch(src, /!l(ock)?\.locked\b(?! &&)(?!.*id: `lock:)|!house\.garage\.open|!garage\.open/, f);
  }
});

test("the command list offers house controls only with a house, and steps only from a real set point", () => {
  assert.equal(controllable({ connected: false }), null);
  assert.equal(controllable(undefined), null);
  const live = { mode: "home" } as { connected?: boolean; mode: string };
  assert.equal(controllable(live), live);
  assert.deepEqual(thermostatSteps(null), []);
  assert.deepEqual(thermostatSteps(undefined), []);
  assert.deepEqual(thermostatSteps(68).map((s) => s.to), [69, 67]);
});
