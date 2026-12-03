import { test } from "node:test";
import assert from "node:assert/strict";
import { freshness, pullState } from "../src/lib.ts";

const now = 1_800_000_000_000;

test("freshness text and staleness", () => {
  assert.deepEqual(freshness(null, now), { text: "not loaded yet", stale: true });
  assert.deepEqual(freshness(now - 10_000, now), { text: "updated just now", stale: false });
  assert.deepEqual(freshness(now - 3 * 60_000, now), { text: "updated 3 min ago", stale: false });
  assert.deepEqual(freshness(now - 45 * 60_000, now), { text: "updated 45 min ago", stale: true });
  assert.equal(freshness(now - 3 * 3600_000, now).text, "updated 3 h ago");
  assert.equal(freshness(now - 2 * 86400_000, now).text, "updated 2 d ago");
  assert.equal(freshness(now + 5000, now).text, "updated just now"); // clock skew never goes negative
});

test("pull to refresh needs a real pull, with resistance", () => {
  assert.deepEqual(pullState(null, 300), { dist: 0, ready: false });
  assert.equal(pullState(100, 80).dist, 0); // pushing up is not a pull
  assert.equal(pullState(100, 160).ready, false); // 60 px finger travel isn't enough
  assert.equal(pullState(100, 200).ready, true); // 100 px is
  assert.equal(pullState(0, 1000).dist, 110); // capped
});
