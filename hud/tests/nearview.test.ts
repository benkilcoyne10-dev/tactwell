import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { FIRST_SCREEN_FEEDS, NEAR_MARGIN, shouldMountNow } from "../src/nearview.ts";

const SRC = join(import.meta.dirname, "..", "src");
const today = readFileSync(join(SRC, "components", "Today.tsx"), "utf8");

test("mounts at once only where lazy mounting can't work", () => {
  assert.equal(shouldMountNow(undefined), true);
  assert.equal(shouldMountNow({}), true);
  assert.equal(shouldMountNow({ IntersectionObserver: function IO() {} }), false);
});

test("starts loading about a phone screen ahead", () => {
  assert.match(NEAR_MARGIN, /^\d{3,4}px 0px$/);
  assert.ok(parseInt(NEAR_MARGIN, 10) >= 600);
});

test("the first screen opens from cache", () => {
  for (const p of ["/api/today", "/api/weather", "/api/overnight", "/api/attention"]) {
    assert.ok((FIRST_SCREEN_FEEDS as readonly string[]).includes(p), p);
  }
});

test("Today's below-the-fold cards are lazy and inside NearView", () => {
  const near = today.slice(today.indexOf("<NearView"), today.indexOf("</NearView>"));
  assert.ok(near.length > 0, "Today has a NearView block");
  for (const card of ["WeekendCard", "MoveInCard", "CandidacyCard", "ChainCard", "KeyDatesHorizon", "Dock", "NeedsYou"]) {
    assert.ok(near.includes(`<${card} `), `${card} is mounted near view`);
  }
  for (const card of ["WeekendCard", "MoveInCard", "CandidacyCard", "ChainCard", "KeyDatesHorizon", "Dock", "NeedsYou"]) {
    assert.match(today, new RegExp(`const ${card} = lazy\\(`), `${card} is split out of the entry bundle`);
    assert.doesNotMatch(today, new RegExp(`^import ${card}\\b`, "m"), `${card} isn't imported eagerly`);
  }
});

// HUD 2.0 (hud/research/today/patterns.md, Structured's daily timeline): the day itself is on the first screen. It
// costs the phone nothing extra: it draws from /api/today, which the first screen loads anyway.
test("Your day is on the first screen, drawn from the feed the first screen already loads", () => {
  const near = today.slice(today.indexOf("<NearView"), today.indexOf("</NearView>"));
  assert.ok(!near.includes("<Timeline "), "the timeline isn't held back below the fold");
  assert.match(today, /<Timeline feed=\{data\}/);
  assert.ok((FIRST_SCREEN_FEEDS as readonly string[]).includes("/api/today"));
});
