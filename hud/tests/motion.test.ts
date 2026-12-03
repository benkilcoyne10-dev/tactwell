import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// DESIGN.md "Motion": easings and durations come from the @theme motion tokens; UI arrives in under 300 ms; exits
// are quicker than arrivals; press feedback is a 0.97 scale; reduced motion stops everything.
const SRC = join(import.meta.dirname, "..", "src");
const CSS = readFileSync(join(SRC, "index.css"), "utf8");
const theme = CSS.slice(CSS.indexOf("@theme {"), CSS.indexOf("}", CSS.indexOf("@theme {")));
const outside = CSS.replace(theme, "");
const ms = (name: string) => Number(theme.match(new RegExp(`--dur-${name}:\\s*(\\d+)ms`))?.[1]);

test("motion tokens: UI under 300 ms, exits faster than arrivals", () => {
  for (const n of ["respond", "move", "arrive", "exit"]) assert.ok(ms(n) > 0 && ms(n) < 300, `--dur-${n}`);
  assert.ok(ms("exit") < ms("arrive"));
  assert.ok(ms("respond") <= ms("move") && ms("move") <= ms("arrive"));
});

test("no hand-written easing curves outside the tokens", () => {
  assert.deepEqual(outside.match(/cubic-bezier\([^)]*\)/g) ?? [], []);
  const bad: string[] = [];
  for (const f of readdirSync(join(SRC, "components")).filter((f) => f.endsWith(".tsx"))) {
    for (const m of readFileSync(join(SRC, "components", f), "utf8").matchAll(/cubic-bezier\([^)]*\)/g)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});

test("one-shot UI animations in the stylesheet use the duration tokens", () => {
  const bad: string[] = [];
  for (const m of outside.matchAll(/animation:\s*([\w-]+)\s+(\d+)ms[^;]*;/g)) {
    if (!m[0].includes("infinite")) bad.push(m[0]);
  }
  assert.deepEqual(bad, []);
});

test("press feedback is a 0.97 scale", () => {
  assert.deepEqual(outside.match(/active:scale-\[(?!0\.97\])[^\]]+\]/g) ?? [], []);
  assert.match(outside, /\.btn \{[^}]*active:scale-\[0\.97\]/);
  assert.match(outside, /\.btn-primary \{[^}]*active:scale-\[0\.97\]/);
});

test("reduced motion stops every animation and transition", () => {
  assert.match(CSS, /@media \(prefers-reduced-motion: reduce\) \{\s*\*, \*::before, \*::after \{ animation-duration: 0\.01ms !important; transition-duration: 0\.01ms !important; \}/);
});
