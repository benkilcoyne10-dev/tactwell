import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { deckMissions, wallChips, wallRemainingMs, wallScreen, wallThrow } from "../src/wall.ts";

test("wall: heads-up chips urgent first, capped, never folding anything urgent", () => {
  const items = [{ key: "a" }, { key: "b", tone: "warn" }, { key: "c", urgent: true }, { key: "d" }, { key: "e" }];
  const r = wallChips(items, 3);
  assert.deepEqual(r.shown.map((x) => x.key), ["c", "b", "a"]);
  assert.equal(r.more, 2);
  const urgent = [{ key: "1", urgent: true }, { key: "2", urgent: true }, { key: "3", urgent: true }, { key: "4" }];
  assert.deepEqual(wallChips(urgent, 2), { shown: urgent.slice(0, 3), more: 1 });
  assert.deepEqual(wallChips(undefined, 3), { shown: [], more: 0 });
});

test("wall and station: the house chip only for a live house, never 'secure' for one with no readings", () => {
  const read = (name: string) => readFileSync(new URL(`../src/components/${name}.tsx`, import.meta.url), "utf8");
  assert.match(read("StationHome"), /if \(!h \|\| basil\.state\?\.hardware !== "live"\) return null;/);
  for (const name of ["Ambient", "StationHome"]) {
    assert.match(read(name), /<HouseChip basil=\{basil\}/, name);
    assert.equal(read(name).match(/"House secure"/g)?.length ?? 0, name === "StationHome" ? 1 : 0, name);
  }
});

test("command deck: open missions only, the ones that need the user first, five at most", () => {
  const m = (id: string, status: string) => ({ id, status });
  const all = [m("a", "unknown"), m("b", "on_track"), m("c", "done"), m("d", "at_risk"), m("e", "behind"),
    m("f", "unknown"), m("g", "unknown")];
  assert.deepEqual(deckMissions(all).map((x) => x.id), ["d", "e", "b", "a", "f"]);
  assert.deepEqual(deckMissions(undefined), []);
});

const NOW = 1_800_000_000_000; // ms

test("wall screen: asleep only when the server says so, brightness clamped 10-100", () => {
  assert.deepEqual(wallScreen({ asleep: true, brightness: 40 }), { asleep: true, brightness: 40 });
  assert.deepEqual(wallScreen({ asleep: "yes", brightness: 3 }), { asleep: false, brightness: 10 });
  assert.deepEqual(wallScreen({ brightness: "x" }), { asleep: false, brightness: 100 });
  assert.equal(wallScreen(null), null);
});

test("a live throw is used, with its page and end time", () => {
  const w = wallThrow({ tab: "Home", until: NOW / 1000 + 300, minutes: 5, label: "the floorplan" }, NOW);
  assert.deepEqual(w, { tab: "Home", until: NOW / 1000 + 300, minutes: 5, label: "the floorplan" });
  assert.equal(wallRemainingMs(w!, NOW), 300_000);
});

test("expired, empty or junk throws send the station home", () => {
  assert.equal(wallThrow({ tab: "Home", until: NOW / 1000 - 1 }, NOW), null);
  assert.equal(wallThrow({ tab: "", until: NOW / 1000 + 60 }, NOW), null);
  assert.equal(wallThrow({ tab: "Home", until: "soon" }, NOW), null);
  assert.equal(wallThrow(null, NOW), null);
  assert.equal(wallThrow("Home", NOW), null);
});

test("the time left is never negative and never more than half an hour", () => {
  assert.equal(wallRemainingMs({ tab: "Home", until: NOW / 1000 + 7200 }, NOW), 30 * 60_000);
  assert.equal(wallRemainingMs({ tab: "Home", until: NOW / 1000 - 5 }, NOW), 0);
});
