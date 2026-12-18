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

test("every control has a name a screen reader can say, and every toggle says its state", () => {
  const found = files.flatMap((f) => scan(f, readFileSync(join(SRC, f), "utf8")));
  assert.deepEqual(found.map((x) => `${x.file}:${x.line} ${x.why}`), []);
});

test("the scanner catches what it should and passes what it should", () => {
  const bad = scan("x.tsx", `<button onClick={go}><Icon name="x" /></button>\n<input value={v} />\n<button className="switch" />`);
  assert.equal(bad.length, 4);  // the bare switch has no name and no state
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

test("a switch or picker that only looks on is caught", () => {
  const bad = scan("x.tsx", [
    `<button className="switch mt-0.5" data-on={on} aria-label="Sounds" />`,
    `<button data-active={mode === m} onClick={go}>{m}</button>`,
    `<button className={c === value ? "chip chip-glow" : "chip"}>{c}</button>`,
    `<button className={\`chip \${lit ? "chip-glow" : ""}\`}>{c}</button>`,
  ].join("\n"));
  assert.equal(bad.length, 4);
  const good = scan("x.tsx", [
    `<button className="switch" role="switch" aria-checked={on} data-on={on} aria-label="Sounds" />`,
    `<button aria-pressed={mode === m} data-active={mode === m}>{m}</button>`,
    `<button aria-haspopup="dialog" className={\`chip \${unseen ? "chip-glow" : ""}\`} aria-label="Notifications" />`,
    `<button className="chip">Switch it</button>`,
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

test("faint text is never thinned further: it only just passes AA at full strength", () => {
  const thinned = files.filter((f) => /text-faint\/\d/.test(readFileSync(join(SRC, f), "utf8")));
  assert.deepEqual(thinned, []);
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

test("a countdown is announced when it starts and finishes, not every second", () => {
  for (const f of ["TwoMinute", "GymGlance", "RoomMode"]) {
    const s = readFileSync(join(SRC, "components", `${f}.tsx`), "utf8");
    assert.match(s, /<TimerNews timers=/, `${f} says nothing about its timer`);
    assert.doesNotMatch(s, /aria-live=/, `${f} puts the ticking clock in a live region`);
  }
  const news = readFileSync(join(SRC, "components", "TimerNews.tsx"), "utf8");
  assert.doesNotMatch(news, /timerLabel|seconds/);  // only the two states, never the digits
});
