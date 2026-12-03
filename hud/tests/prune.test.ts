import { test } from "node:test";
import assert from "node:assert/strict";
import { buildCutoff, planPrune } from "../scripts/prune.mjs";

// Old HUD builds are pruned from dist/assets (hud/scripts/prune.mjs, run by `npm run build`): the current build, the
// last few builds and the last few hours stay, so a tab still running a recent build can load its lazy pages.

const H = 3_600_000;
const now = Date.parse("2026-11-28T13:00:00Z");

test("builds are told apart by the quiet gaps between their file writes", () => {
  // three builds: one now (its files written over 2 s), one an hour ago, one 20 hours ago
  const times = [now, now - 1000, now - 2000, now - H, now - H - 1000, now - 20 * H];
  assert.equal(buildCutoff(times, 1), now - 2000);
  assert.equal(buildCutoff(times, 2), now - H - 1000);
  assert.equal(buildCutoff(times, 3), -Infinity); // only three builds: keep them all
});

test("pruning keeps the current build and recent builds, and takes the compressed copies along", () => {
  const age: Record<string, number> = { // hours since written
    "index-new.js": 0, "Plan-new.js": 0, "index-new.css": 0, "logo-old.svg": 40, // the current build, and an old logo it still uses
    "index-mid.js": 3, "Plan-mid.js": 3, // three hours ago: an open tab may still need it
    "index-old.js": 30, "Plan-old.js": 30, // yesterday: gone
  };
  const files = Object.keys(age).flatMap((f) => [f, `${f}.br`, `${f}.gz`]);
  const text: Record<string, string> = {
    "index-new.js": 'import("./Plan-new.js"); const logo = "/assets/logo-old.svg";',
    "Plan-new.js": "export default 1", "index-new.css": "body{}", "logo-old.svg": "<svg/>",
  };
  const html = '<script type="module" src="/assets/index-new.js"></script><link rel="stylesheet" href="/assets/index-new.css">';
  const plan = planPrune(files, html, (n: string) => text[n] ?? "", (n: string) => now - age[n] * H, now,
    { keepBuilds: 1, keepHours: 12 });
  assert.deepEqual([...plan.used].sort(), ["Plan-new.js", "index-new.css", "index-new.js", "logo-old.svg"]);
  assert.deepEqual([...plan.keep].sort(),
    ["Plan-mid.js", "Plan-new.js", "index-mid.js", "index-new.css", "index-new.js", "logo-old.svg"]);
  assert.deepEqual([...plan.drop].sort(),
    ["Plan-old.js", "Plan-old.js.br", "Plan-old.js.gz", "index-old.js", "index-old.js.br", "index-old.js.gz"]);
});

test("a build that names nothing marks nothing as current (the script then refuses to prune)", () => {
  const plan = planPrune(["a-1.js"], "", () => "", () => now - 100 * H, now, { keepBuilds: 0, keepHours: 0 });
  assert.deepEqual(plan.used, []);
});
