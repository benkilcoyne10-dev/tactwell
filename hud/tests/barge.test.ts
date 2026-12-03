import { test } from "node:test";
import assert from "node:assert/strict";
import { BARGE_MS, BARGE_WARM_MS, bargeStart, bargeStep, bargeThreshold, type BargeState } from "../src/lib.ts";

const FRAME = 2048 / 48000 * 1000; // ~42.7 ms, the HUD's ScriptProcessor frame at 48 kHz

function run(levels: number[], noise = 0.008, s: BargeState = bargeStart()): { state: BargeState; firedAt: number } {
  let state = s;
  for (let i = 0; i < levels.length; i++) {
    const out = bargeStep(state, levels[i], FRAME, noise);
    state = out.state;
    if (out.fire) return { state, firedAt: i };
  }
  return { state, firedAt: -1 };
}

const warm = (echo: number) => Array(Math.ceil(BARGE_WARM_MS / FRAME)).fill(echo);

test("nothing fires while the echo is being learned, even if it's loud", () => {
  assert.equal(run(warm(0.2)).firedAt, -1);
});

test("Basil's own voice leaking through never cuts him off", () => {
  const leak = [...warm(0.03), ...Array(60).fill(0.03), ...Array(20).fill(0.05)];
  assert.equal(run(leak).firedAt, -1);
});

test("the user talking over him fires after about a quarter second", () => {
  const w = warm(0.02);
  const { firedAt } = run([...w, ...Array(20).fill(0.2)]);
  assert.ok(firedAt > w.length, "not on the first loud frame");
  assert.ok((firedAt - w.length + 1) * FRAME >= BARGE_MS && (firedAt - w.length) * FRAME < BARGE_MS + FRAME);
});

test("a cough or a clap (one or two loud frames) doesn't add up", () => {
  const spikes = [...warm(0.02)];
  for (let i = 0; i < 10; i++) spikes.push(0.3, 0.3, 0.02, 0.02, 0.02);
  assert.equal(run(spikes).firedAt, -1);
});

test("the bar sits above the echo and the room noise", () => {
  assert.equal(bargeThreshold({ echo: 0.001, loudMs: 0, warmMs: 999 }, 0.001), 0.045);
  assert.ok(Math.abs(bargeThreshold({ echo: 0.05, loudMs: 0, warmMs: 999 }, 0.001) - 0.15) < 1e-9);
  assert.ok(Math.abs(bargeThreshold({ echo: 0.001, loudMs: 0, warmMs: 999 }, 0.02) - 0.12) < 1e-9);
  assert.equal(run([...warm(0.02), NaN, NaN]).firedAt, -1);
});
