import { test } from "node:test";
import assert from "node:assert/strict";
import { contextCommandIds, paletteOrder, pushRecent } from "../src/lib.ts";

test("recents: newest first, deduped, capped, asks not kept", () => {
  let r: string[] = [];
  for (const id of ["a", "b", "a", "c", "ask", "said:4", "suggest:x", "d", "e", "f"]) r = pushRecent(r, id);
  assert.deepEqual(r, ["f", "e", "d", "c", "a"]);
});

test("context commands from the house and the clock", () => {
  assert.deepEqual(contextCommandIds({ hour: 23, unlocked: 1, lightsOn: 2, mode: "home" }), ["lockup", "lights:off", "protocol:goodnight"]);
  assert.deepEqual(contextCommandIds({ hour: 8, unlocked: 0, lightsOn: 3 }), ["brief"]);
  assert.deepEqual(contextCommandIds({ hour: 21, unlocked: 0, lightsOn: 1, mode: "night" }), []);
  assert.deepEqual(contextCommandIds({ hour: 14, unlocked: 0, lightsOn: 0 }), []);
});

const all = ["tab:Today", "tab:Tasks", "lockup", "brief", "lights:off", "voice"].map((id) => ({ id, text: id.replace(":", " ") }));

test("empty query: recent, then suggested without repeats, then the rest", () => {
  const s = paletteOrder(all, "", ["voice", "gone", "tab:Tasks"], ["tab:Tasks", "lockup", "lockup", "brief", "lights:off"], 7);
  assert.deepEqual(s, [
    { group: "Recent", ids: ["voice", "tab:Tasks"] },
    { group: "Suggested", ids: ["lockup", "brief", "lights:off"] },
    { group: "", ids: ["tab:Today"] },
  ]);
  assert.deepEqual(paletteOrder(all, "", [], [], 2), [{ group: "", ids: ["tab:Today", "tab:Tasks"] }]);
});

test("a query filters and floats recent matches to the top", () => {
  const [s] = paletteOrder(all, "tab", ["tab:Tasks"], []);
  assert.deepEqual(s.ids, ["tab:Tasks", "tab:Today"]);
  assert.deepEqual(paletteOrder(all, "zzz", [], [])[0].ids, []);
});
