import { test } from "node:test";
import assert from "node:assert/strict";
import { burndown, type BurnItem } from "../src/lib.ts";

const now = new Date(2026, 11, 3, 15, 0); // Thu Dec 3, local
const at = (y: number, m: number, d: number) => new Date(y, m, d, 10, 0).getTime() / 1000;

test("left counts down as steps are resolved, future days are empty", () => {
  const items: BurnItem[] = [
    { status: "done", updated_at: at(2026, 10, 29), due: "2026-11-30" },
    { status: "skipped", updated_at: at(2026, 11, 2), due: "2026-12-05" },
    { status: "todo", due: "2026-12-01" },
    { status: "todo" },
  ];
  const b = burndown(items, now, "2026-12-01");
  assert.equal(b.total, 4);
  assert.equal(b.days[0].day, "2026-11-19"); // 14 days back
  assert.equal(b.days[b.days.length - 1].day, "2026-12-17"); // 14 ahead
  const by = Object.fromEntries(b.days.map((d) => [d.day, d]));
  assert.equal(by["2026-11-28"].left, 4);
  assert.equal(by["2026-11-29"].left, 3); assert.equal(by["2026-11-29"].resolved, 1);
  assert.equal(by["2026-12-03"].left, 2);
  assert.equal(by["2026-12-04"].left, null);
  assert.equal(by["2026-12-01"].dueLeft, 2); // two due on or before Dec 1
  assert.equal(by["2026-12-05"].dueLeft, 1); // the undated step never comes due
  assert.equal(b.days[b.todayIndex].day, "2026-12-03");
  assert.equal(b.days[b.movedIndex!].day, "2026-12-01");
  assert.equal(b.left, 2);
  assert.equal(b.behind, 0); // 2 open, due line allows 2
});

test("behind when more is open than the due line, window stretches back to the first win", () => {
  const items: BurnItem[] = [
    { status: "done", updated_at: at(2026, 10, 10) },
    { status: "todo", due: "2026-12-01" },
    { status: "todo", due: "2026-12-02" },
  ];
  const b = burndown(items, now);
  assert.equal(b.days[0].day, "2026-11-10");
  assert.equal(b.behind, 1); // 2 open, the due line allows 1 (the done one never had a date)
  assert.equal(b.movedIndex, null);
  const old = burndown([{ status: "done", updated_at: at(2026, 6, 1) }], now);
  assert.equal(old.days[0].day, "2026-11-03"); // capped at 30 days back
});
