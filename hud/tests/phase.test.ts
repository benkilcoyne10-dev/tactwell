import { test } from "node:test";
import assert from "node:assert/strict";
import { phaseRings, type PhaseItem } from "../src/lib.ts";

const it = (phase: string, status: PhaseItem["status"], days_left: number | null = null, overdue = false): PhaseItem =>
  ({ phase, status, days_left, overdue });

test("rings follow the plan's phase order and count skipped as resolved", () => {
  const r = phaseRings(["Move", "Launch"], [it("Launch", "todo", 30), it("Move", "done"), it("Move", "skipped"), it("Move", "todo", 20)]);
  assert.deepEqual(r.map((x) => x.phase), ["Move", "Launch"]);
  assert.equal(r[0].done, 1); assert.equal(r[0].skipped, 1); assert.equal(r[0].total, 3);
  assert.ok(Math.abs(r[0].pct - 2 / 3) < 1e-9);
  assert.equal(r[0].state, "open");
  assert.equal(r[0].line, "1 left · next in 20d");
});

test("late beats soon, soon is within a week, done and empty", () => {
  const r = phaseRings(["A", "B", "C", "D", "E"], [
    it("A", "todo", -2, true), it("A", "todo", 1),
    it("B", "todo", 0), it("B", "todo", 9),
    it("C", "done"), it("C", "skipped"),
    it("E", "todo"),
  ]);
  assert.equal(r[0].state, "late"); assert.equal(r[0].line, "1 past date");
  assert.equal(r[1].state, "soon"); assert.equal(r[1].line, "2 left · next today"); assert.equal(r[1].nextDays, 0);
  assert.equal(r[2].state, "done"); assert.equal(r[2].pct, 1); assert.equal(r[2].line, "all done");
  assert.equal(r[3].state, "empty"); assert.equal(r[3].pct, 0); assert.equal(r[3].line, "no steps");
  assert.equal(r[4].state, "open"); assert.equal(r[4].line, "1 left"); assert.equal(r[4].nextDays, null);
});
