import { test } from "node:test";
import assert from "node:assert/strict";
import { betChip } from "../src/missions.ts";

const bet = { mission: "school-board", name: "School board seat", move: "Collect 20 signatures", why: "" };

test("war council chips: undecided, taken, yours, skipped", () => {
  assert.equal(betChip(bet), "");
  assert.equal(betChip({ ...bet, state: "accepted" }), "taken");
  assert.equal(betChip({ ...bet, state: "accepted", by: "owner" }), "yours");
  assert.equal(betChip({ ...bet, state: "skipped" }), "skipped");
});
