import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { contrast, scan, smooth } from "../src/a11y.ts";
import { T } from "../src/tokens.ts";

const SRC = join(import.meta.dirname, "..", "src");
const files = [
  ...readdirSync(join(SRC, "components")).filter((f) => f.endsWith(".tsx")).map((f) => `components/${f}`),
  "App.tsx",
];
const css = readFileSync(join(SRC, "index.css"), "utf8");

test("every button, input, select and textarea has a name a screen reader can say", () => {
  const found = files.flatMap((f) => scan(f, readFileSync(join(SRC, f), "utf8")));
  assert.deepEqual(found.map((x) => `${x.file}:${x.line} ${x.why}`), []);
});

test("the scanner catches what it should and passes what it should", () => {
  const bad = scan("x.tsx", `<button onClick={go}><Icon name="x" /></button>\n<input value={v} />\n<button className="switch" />`);
  assert.equal(bad.length, 3);
  const good = scan("x.tsx", [
    `<button aria-label="Close" onClick={go}><Icon name="x" /></button>`,
    `<button onClick={go}>Save</button>`,
    `<button onClick={go}>{label}</button>`,
    `<label>Name <input value={v} /></label>`,
    `<input id="who" value={v} />`,
    `<input type="hidden" value={v} />`,
    `<button title="More" onClick={() => a > b && go()} />`,
  ].join("\n"));
  assert.deepEqual(good, []);
});

test("text colors meet WCAG AA (4.5:1) on every surface", () => {
  for (const fg of ["text", "dim", "faint"] as const) {
    for (const bg of ["ink", "panel", "raised"] as const) {
      const r = contrast(T[fg], T[bg]);
      assert.ok(r >= 4.5, `${fg} on ${bg} is ${r.toFixed(2)}:1`);
    }
  }
  for (const accent of ["glow", "warn", "bad"] as const) {
    assert.ok(contrast(T[accent], T.panel) >= 4.5, `${accent} on panel`);
  }
});

test("keyboard focus is always visible", () => {
  assert.match(css, /:focus-visible\s*\{[^}]*outline:\s*2px solid/);
  assert.doesNotMatch(css, /:focus-visible\s*\{[^}]*outline:\s*(none|0)/);
});

test("reduced motion is honoured in the stylesheet and in scripted scrolling", () => {
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  for (const f of files) {
    assert.doesNotMatch(readFileSync(join(SRC, f), "utf8"), /behavior:\s*"smooth"/, `${f} glides without asking smooth()`);
  }
  assert.equal(smooth(), "smooth");  // node has no matchMedia: the normal glide
});
