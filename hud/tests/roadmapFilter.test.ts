import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_FILTER, filtering, matches, readFilter, type FilterItem } from "../src/roadmapFilter.ts";

const item = (o: Partial<FilterItem> = {}): FilterItem => ({
  name: "Hold time on the calendar", desc: "Basil, hold Saturday 2 to 4", done: false, dropped: false, starred: true,
  when: "NOW", ...o,
});

test("search needs every word, in the name or the details", () => {
  assert.equal(matches(item(), 21, { ...DEFAULT_FILTER, q: "hold saturday" }), true);
  assert.equal(matches(item(), 21, { ...DEFAULT_FILTER, q: "hold sunday" }), false);
  assert.equal(matches(item(), 21, { ...DEFAULT_FILTER, q: "  CALENDAR " }), true);
});

test("status, starred, needs the user, section and when", () => {
  const f = DEFAULT_FILTER;
  assert.equal(matches(item({ done: true }), 21, { ...f, status: "open" }), false);
  assert.equal(matches(item({ done: true }), 21, { ...f, status: "done" }), true);
  assert.equal(matches(item({ starred: false }), 21, { ...f, starred: true }), false);
  assert.equal(matches(item(), 21, { ...f, needsYou: true }), false);
  assert.equal(matches(item({ needs_you: true }), 21, { ...f, needsYou: true }), true);
  assert.equal(matches(item(), 20, { ...f, section: 21 }), false);
  assert.equal(matches(item(), 21, { ...f, when: "Q1" }), false);
  assert.equal(matches(item({ dropped: true }), 21, { ...f, status: "open" }), false);
  assert.equal(filtering(f), false);
  assert.equal(filtering({ ...f, starred: true }), true);
});

test("a saved filter is read defensively", () => {
  assert.deepEqual(readFilter(JSON.stringify({ q: "voice", status: "open", section: 21 })),
    { q: "voice", status: "open", starred: false, needsYou: false, section: 21, when: "" });
  assert.deepEqual(readFilter("not json"), DEFAULT_FILTER);
  assert.deepEqual(readFilter(JSON.stringify({ status: "weird", section: -3 })), DEFAULT_FILTER);
});
