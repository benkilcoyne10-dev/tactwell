import { test } from "node:test";
import assert from "node:assert/strict";
import { groupCount, kpiOrder, kpiVerdict, shortDelta, type KpiStatus } from "../src/kpis.ts";

const k = (label: string, status: KpiStatus) => ({ label, status });

test("kpis: the verdict names what's off track first, then what's worth a look", () => {
  const groups = [{ kpis: [k("Sleep", "good"), k("Training", "off"), k("Habits", "off"), k("Clients", "none")] },
    { kpis: [k("Jobs done", "watch"), k("Answer time", "good")] }];
  assert.deepEqual(kpiVerdict(groups), { word: "2 off track", line: "Training and Habits +1", tone: "warn", on: 2, rated: 5 });
  assert.deepEqual(kpiVerdict([{ kpis: [k("Jobs", "watch")] }]), { word: "1 worth a look", line: "Jobs", tone: "warn", on: 0, rated: 1 });
  assert.equal(kpiVerdict([{ kpis: [k("A", "off"), k("B", "off"), k("C", "off")] }]).tone, "bad");
});

test("kpis: all on track, or nothing rated yet, says so plainly", () => {
  assert.deepEqual(kpiVerdict([{ kpis: [k("A", "good"), k("B", "none")] }]), { word: "All on track", line: "1 of 1 on track", tone: "glow", on: 1, rated: 1 });
  assert.deepEqual(kpiVerdict(undefined), { word: "Nothing rated yet", line: "", tone: "glow", on: 0, rated: 0 });
});

test("kpis: trouble first, unrated last, original order kept within each", () => {
  const order = kpiOrder([k("A", "good"), k("B", "none"), k("C", "off"), k("D", "watch"), k("E", "off"), k("F", "good")]);
  assert.deepEqual(order.map((x) => x.label), ["C", "E", "D", "A", "F", "B"]);
});

test("kpis: deltas drop the 'vs the week before' the tile already implies", () => {
  assert.equal(shortDelta("+2.0 h vs the week before"), "+2.0 h");
  assert.equal(shortDelta("+9 pts vs last week"), "+9 pts");
  assert.equal(shortDelta("-3%"), "-3%");
});

test("kpis: a group's heading count is on-track over rated", () => {
  assert.equal(groupCount([k("A", "good"), k("B", "off"), k("C", "none")]), "1/2");
  assert.equal(groupCount([k("A", "none")]), "");
});
