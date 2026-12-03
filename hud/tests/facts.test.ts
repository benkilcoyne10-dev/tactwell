import { test } from "node:test";
import assert from "node:assert/strict";
import { splitFacts, type Fact } from "../src/facts.ts";

const f = (key: string, value: string): Fact => ({ key, label: key, hint: `where's the ${key}`, value, at: null });

test("filled facts become tiles in their order; blank and whitespace-only ones become add chips", () => {
  const { filled, empty } = splitFacts([f("water", "Basement, north wall"), f("breaker", ""), f("gas", "  "), f("furnace", "Lennox, 2014")]);
  assert.deepEqual(filled.map((x) => x.key), ["water", "furnace"]);
  assert.deepEqual(empty.map((x) => x.key), ["breaker", "gas"]);
});

test("nothing filled yet means every fact is a chip", () => {
  const { filled, empty } = splitFacts([f("water", ""), f("breaker", "")]);
  assert.equal(filled.length, 0);
  assert.equal(empty.length, 2);
});
