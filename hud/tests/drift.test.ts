import { test } from "node:test";
import assert from "node:assert/strict";
import { DRIFT_DEFAULT_MIN, driftMinutes, startDrift } from "../src/drift.ts";

/** Fake timers: one interval, advanced by hand. */
function fakeClock() {
  let t = 0;
  let fn: (() => void) | null = null;
  let every = 0;
  let next = 0;
  return {
    now: () => t,
    every: (f: () => void, ms: number) => { fn = f; every = ms; next = ms; return 1; },
    stop: () => { fn = null; },
    advance(ms: number) {
      const end = t + ms;
      while (fn && next <= end) { t = next; fn(); next += every; }
      t = end;
    },
  };
}

function rig(opts: { busy?: () => boolean; minutes?: number } = {}) {
  const clock = fakeClock();
  const state = { home: false, drifts: 0 };
  const w = startDrift({
    idleMs: (opts.minutes ?? 3) * 60_000, now: clock.now, every: clock.every, stop: clock.stop,
    busy: opts.busy ?? (() => false), home: () => state.home,
    goHome: () => { state.home = true; state.drifts++; },
  });
  return { clock, state, w };
}

test("per-station minutes from the URL", () => {
  assert.equal(driftMinutes(""), DRIFT_DEFAULT_MIN);
  assert.equal(driftMinutes("?station=upstairs&drift=5"), 5);
  assert.equal(driftMinutes("?drift=0"), 0);
  assert.equal(driftMinutes("?drift=999"), 60);
  assert.equal(driftMinutes("?drift=0.2"), 1);
  assert.equal(driftMinutes("?drift=soon"), DRIFT_DEFAULT_MIN);
});

test("goes home after 3 quiet minutes, not before", () => {
  const { clock, state } = rig();
  clock.advance(170_000);
  assert.equal(state.drifts, 0);
  clock.advance(15_000);
  assert.equal(state.drifts, 1);
  assert.equal(state.home, true);
});

test("a touch restarts the clock", () => {
  const { clock, state, w } = rig();
  clock.advance(150_000);
  w.poke();
  clock.advance(150_000);
  assert.equal(state.drifts, 0);
  clock.advance(35_000);
  assert.equal(state.drifts, 1);
});

test("voice or an open confirmation holds the page, and the clock starts over after", () => {
  let busy = true;
  const { clock, state } = rig({ busy: () => busy });
  clock.advance(10 * 60_000);
  assert.equal(state.drifts, 0);
  busy = false;
  clock.advance(120_000);
  assert.equal(state.drifts, 0); // two quiet minutes since the confirmation closed
  clock.advance(65_000);
  assert.equal(state.drifts, 1);
});

test("time on Ambient doesn't count toward the next drift", () => {
  const { clock, state } = rig();
  state.home = true;
  clock.advance(30 * 60_000);
  state.home = false; // The user opens a page from the wall
  clock.advance(60_000);
  assert.equal(state.drifts, 0);
});

test("dispose stops it", () => {
  const { clock, state, w } = rig({ minutes: 1 });
  w.dispose();
  clock.advance(5 * 60_000);
  assert.equal(state.drifts, 0);
});
