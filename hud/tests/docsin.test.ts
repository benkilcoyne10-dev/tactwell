import assert from "node:assert/strict";
import { test } from "node:test";
import { approveProblem, fieldsOf, readBy, tooBig, type DocDraft } from "../src/docsin.ts";

const draft: DocDraft = { id: 1, name: "bill.pdf", date: "2027-01-15", amount: "$84.20", sender: "City Water", task: "Pay the water bill", note: "", mind: "local" };

test("a draft can be approved only with a task and a real-looking date", () => {
  assert.equal(approveProblem(fieldsOf(draft)), "");
  assert.equal(approveProblem({ ...fieldsOf(draft), task: "  " }), "Write the task first.");
  assert.equal(approveProblem({ ...fieldsOf(draft), date: "Jan 15" }), "The date needs to be a day, like 2027-01-15.");
  assert.equal(approveProblem({ ...fieldsOf(draft), date: "" }), "");
});

test("the draft says who read it", () => {
  assert.equal(readBy(draft), "Read on this PC");
  assert.equal(readBy({ ...draft, mind: "claude" }), "Read by Claude");
  assert.equal(readBy({ ...draft, mind: "" }), "Not read");
});

test("a file over 25 MB is refused before it is sent", () => {
  assert.equal(tooBig(1024), "");
  assert.notEqual(tooBig(26 * 1024 * 1024), "");
});
