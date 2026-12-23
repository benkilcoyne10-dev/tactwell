import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { joinSorted } from "../src/braindump.ts";

test("a second capture keeps the first one that is not filed yet", () => {
  const one = { text: "buy tape", items: [{ text: "buy tape" }] };
  const two = { text: "call Sam", items: [{ text: "call Sam" }] };
  assert.equal(joinSorted(null, one), one);
  assert.deepEqual(joinSorted(one, two), { text: "buy tape\ncall Sam", items: [{ text: "buy tape" }, { text: "call Sam" }] });
  assert.match(readFileSync(new URL("../src/components/BrainDump.tsx", import.meta.url), "utf8"), /joinSorted\(s, out\)/);
});
