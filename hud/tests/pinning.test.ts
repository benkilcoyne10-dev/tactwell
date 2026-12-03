import { test } from "node:test";
import assert from "node:assert/strict";
import { pinText, untilWords } from "../src/pinning.ts";

test("a card pins by what it says, not its eyebrow or its count", () => {
  const card = "NEXT STEP\n11/30 · 37%\nAsk the clerk whether you can file for school board\nCall the district office and ask the deputy clerk\n~10 min\nDone";
  assert.deepEqual(pinText(card), {
    text: "Ask the clerk whether you can file for school board",
    sub: "Call the district office and ask the deputy clerk",
  });
});

test("a chip is its one line; empty text pins nothing", () => {
  assert.deepEqual(pinText("Airport by 3:33 PM · in 7 h 32 m"), { text: "Airport by 3:33 PM · in 7 h 32 m", sub: "" });
  assert.deepEqual(pinText("  \n "), { text: "", sub: "" });
  assert.equal(pinText("x".repeat(300)).text.length, 200);
});

test("until words", () => {
  const now = new Date(2026, 10, 27, 9, 0);
  assert.equal(untilWords(new Date(2026, 10, 28, 5, 0).toISOString(), now), "until tomorrow morning");
  assert.equal(untilWords(new Date(2026, 10, 29, 5, 0).toISOString(), new Date(2026, 10, 27, 23, 30)), "until Sunday morning");
  assert.equal(untilWords("nonsense", now), "until tomorrow morning");
});
