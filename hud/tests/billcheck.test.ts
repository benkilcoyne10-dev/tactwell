import assert from "node:assert/strict";
import { test } from "node:test";
import { flaggedBillLines, hasPaper, linesLabel, restsOn, tooBig, type Flag } from "../src/billcheck.ts";

const flag: Flag = { id: "F1", kind: "same_charge_twice", title: "The same charge twice", says: "", bill_lines: [3, 2], eob_lines: [2] };

test("line numbers are quoted the way the letter quotes them", () => {
  assert.equal(linesLabel([]), "");
  assert.equal(linesLabel([4]), "line 4");
  assert.equal(linesLabel([3, 2, 3]), "lines 2 and 3");
  assert.equal(linesLabel([1, 2, 5]), "lines 1, 2 and 5");
  assert.equal(restsOn(flag), "Bill lines 2 and 3 · insurer's line 2");
  assert.deepEqual([...flaggedBillLines([flag])].sort(), [2, 3]);
});

test("a paper is ready only with text or a file, and a file over 9 MB is refused before it is sent", () => {
  assert.equal(hasPaper(null), false);
  assert.equal(hasPaper({ name: "bill.txt", text: "   " }), false);
  assert.equal(hasPaper({ name: "bill.txt", text: "1 11/04/2026 99213 Office visit $180.00" }), true);
  assert.equal(hasPaper({ name: "bill.pdf", data: "JVBERi0=" }), true);
  assert.equal(tooBig(9_000_000), "");
  assert.match(tooBig(9_000_001), /over 9 MB/);
});
