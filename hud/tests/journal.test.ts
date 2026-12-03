import { test } from "node:test";
import assert from "node:assert/strict";
import { dateBlock } from "../src/journal.ts";

test("journal: the date block keeps the entry's own day", () => {
  assert.deepEqual(dateBlock("2026-11-29"), { dow: "Sun", num: "29", month: "Nov" });
  assert.deepEqual(dateBlock("2027-01-01"), { dow: "Fri", num: "1", month: "Jan" });
});
