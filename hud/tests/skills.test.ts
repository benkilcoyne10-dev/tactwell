import { test } from "node:test";
import assert from "node:assert/strict";
import { skillOrder, skillTitle } from "../src/skills.ts";

test("skills: names read as words, short leading acronyms in capitals", () => {
  assert.equal(skillTitle("one_rep_max"), "One rep max");
  assert.equal(skillTitle("va_combined_rating"), "VA combined rating");
  assert.equal(skillTitle("plate_math"), "Plate math");
  assert.equal(skillTitle("unit_convert"), "Unit convert");
});

test("skills: waiting for review first, blocked next, approved last", () => {
  const s = (name: string, status: string) => ({ name, status });
  const order = skillOrder([s("a", "approved"), s("b", "blocked"), s("c", "pending"), s("d", "approved"), s("e", "pending")]);
  assert.deepEqual(order.map((x) => x.name), ["c", "e", "b", "a", "d"]);
});
