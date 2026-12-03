import { test } from "node:test";
import assert from "node:assert/strict";
import { errorReport } from "../src/cardError.ts";

test("a crash becomes one clean line naming the card", () => {
  const err = new TypeError("Cannot read properties of undefined (reading 'events')\n    at TravelCard (Today.tsx:12)");
  assert.deepEqual(errorReport("TravelCard", err),
    { card: "TravelCard", message: "TypeError: Cannot read properties of undefined (reading 'events')" });
});

test("odd names and non-errors are made safe", () => {
  assert.deepEqual(errorReport("<script>x", "boom"), { card: "scriptx", message: "boom" });
  assert.deepEqual(errorReport("", undefined), { card: "card", message: "unknown error" });
  assert.equal(errorReport("Long", "x".repeat(900)).message.length, 300);
});

test("cards whose read failed say so instead of looking empty", async () => {
  const { readFileSync } = await import("node:fs");
  for (const name of ["GymGlance", "BriefingCard", "LaunchList", "Horizon90", "TodayMore", "Today"]) {
    const src = readFileSync(new URL(`../src/components/${name}.tsx`, import.meta.url), "utf8");
    assert.match(src, /<CouldntLoad what="[^"]+" retry=/, name);
  }
});
