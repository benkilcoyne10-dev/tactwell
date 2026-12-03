import { test } from "node:test";
import assert from "node:assert/strict";
import { EMPTY, type Wit } from "../src/empty.ts";

const WITS: Wit[] = ["off", "light", "full"];

test("every empty state says what appears, in every wit", () => {
  for (const [key, fn] of Object.entries(EMPTY)) {
    for (const wit of WITS) {
      const s = fn(wit);
      const sentences = s.split(/(?<=[.!?])\s+/).filter(Boolean);
      assert.ok(sentences.length >= 2, `${key}/${wit} is a bare "nothing": ${s}`);
      assert.ok(s.length <= 160, `${key}/${wit} is too long for a card: ${s}`);
      assert.doesNotMatch(s, /grab your|don't forget|remember to/i, `${key}/${wit} nags`);
    }
  }
});

test("default wit is light", () => {
  assert.equal(EMPTY.calendar(), EMPTY.calendar("light"));
  assert.notEqual(EMPTY.notifications("full"), EMPTY.notifications("off"));
});
