import { test } from "node:test";
import assert from "node:assert/strict";
import { loopTiles, sortLoops, taskTiles, draftEdit } from "../src/loops.ts";

test("tasks: counts as tiles, what needs the user first, zeros left out", () => {
  assert.deepEqual(taskTiles({ working: 0, waiting_on_you: 2, blocked: 0, done: 1 }).map((t) => [t.word, t.n]),
    [["Waiting on you", 2], ["Done", 1]]);
  assert.deepEqual(taskTiles(undefined), []);
});

test("loops: three tiles", () => {
  const t = loopTiles([{ id: 1, direction: "i_owe", due: "" }, { id: 2, direction: "owed_to_me", due: "" }, { id: 3, direction: "owed_to_me", due: "" }], 1);
  assert.deepEqual(t.map((x) => [x.word, x.n, x.tone]), [["You owe", 1, "warn"], ["Owed to you", 2, "faint"], ["Follow-ups", 1, "glow"]]);
});

test("loops: what you owe, then ready follow-ups longest quiet first, then due dates", () => {
  const ls = [
    { id: 1, direction: "owed_to_me", due: "" },
    { id: 2, direction: "owed_to_me", due: "2026-12-05" },
    { id: 3, direction: "owed_to_me", due: "" },
    { id: 4, direction: "i_owe", due: "" },
    { id: 5, direction: "owed_to_me", due: "" },
  ];
  const waited = new Map([[3, 9], [5, 16]]);
  assert.deepEqual(sortLoops(ls, waited).map((l) => l.id), [4, 5, 3, 2, 1]);
  assert.deepEqual(sortLoops(undefined, waited), []);
});

test("loops: an edited follow-up stays until it is copied", () => {
  assert.equal(draftEdit.text(7, "written"), "written");
  draftEdit.keep(7, "mine");
  assert.equal(draftEdit.text(7, "written"), "mine");
  assert.equal(draftEdit.text(8, "other"), "other");
  draftEdit.copied(7);
  assert.equal(draftEdit.text(7, "written"), "written");
});
