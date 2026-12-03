import { test } from "node:test";
import assert from "node:assert/strict";
import { activityRows } from "../src/activity.ts";

const n = (id: number, seen: number) => ({ id, seen });

test("activity: new notices always show first, seen ones fill to six, the rest are counted", () => {
  const notes = [n(1, 1), n(2, 0), n(3, 1), n(4, 1), n(5, 1), n(6, 1), n(7, 1), n(8, 1), n(9, 0)];
  const { shown, hidden } = activityRows(notes, false);
  assert.deepEqual(shown.map((x) => x.id), [2, 9, 1, 3, 4, 5]);
  assert.equal(hidden, 3);
});

test("activity: more new notices than the limit all show; open shows everything", () => {
  const many = Array.from({ length: 8 }, (_, i) => n(i, 0)).concat([n(99, 1)]);
  assert.equal(activityRows(many, false).shown.length, 8);
  assert.equal(activityRows(many, false).hidden, 1);
  assert.deepEqual(activityRows(many, true), { shown: many.slice(0, 8).concat([n(99, 1)]), hidden: 0 });
  assert.deepEqual(activityRows([], false), { shown: [], hidden: 0 });
});
