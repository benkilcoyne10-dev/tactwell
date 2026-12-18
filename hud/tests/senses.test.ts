import assert from "node:assert/strict";
import { test } from "node:test";
import { dryLine, keptLine, undoneLine, waiting, type SensesPage } from "../src/senses.ts";

const page: SensesPage = { on: true, demo: false, keeps: "", keep_days: 60, events: 0, days: 0, days_left: 10, offer: null, undone: [], rules: [] };

test("the dry run says how often, in words", () => {
  const dry = { days: 7, note: "", rows: [] };
  assert.equal(dryLine({ ...dry, ran: 5 }), "Tried on the last 7 days: it would have run 5 times.");
  assert.equal(dryLine({ ...dry, ran: 1 }), "Tried on the last 7 days: it would have run once.");
  assert.equal(dryLine({ ...dry, ran: 0 }), "Tried on the last 7 days: it would not have run.");
});

test("with nothing to offer it says how long to wait, and nothing beside an open offer", () => {
  assert.match(waiting(page), /About 10 more days/);
  assert.match(waiting({ ...page, days_left: 1 }), /About 1 more day before/);
  assert.equal(waiting({ ...page, days_left: 0 }), "Nothing it is sure enough of this week.");
  assert.equal(waiting({ ...page, undone: [{ id: "r", text: "", undone: 3, of: 5, adjust: "" }] }), "");
});

test("what is kept and what was undone are plain counts", () => {
  assert.equal(keptLine(page), "Nothing kept.");
  assert.equal(keptLine({ ...page, events: 1204 }), "1,204 changes kept, at most 60 days back.");
  assert.equal(undoneLine({ id: "r", text: "", undone: 3, of: 5, adjust: "" }), "You put this back 3 times of the last 5.");
});
