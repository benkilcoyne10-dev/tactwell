import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fillScreenOnFirstClick } from "../src/install.ts";

// The user (2026-11-28): "when I scroll on the plan page I often lose the menu buttons on the bottom". The Burndown's
// hidden data table carried sr-only itself; a table ignores width: 1px and overflow, so it kept its full width,
// pushed the page 32 px past a phone's screen and 450 px below it, and the fixed tab bar sat under the visible area.
const SRC = join(import.meta.dirname, "..", "src");
const DIRS = [SRC, join(SRC, "components")];
const sources = DIRS.flatMap((d) => readdirSync(d).filter((f) => f.endsWith(".tsx")).map((f) => join(d, f)));

test("sr-only never sits on a table element (it can't shrink one: put it on a wrapping div)", () => {
  const bad: string[] = [];
  for (const path of sources) {
    const src = readFileSync(path, "utf8");
    for (const m of src.matchAll(/<(table|caption|thead|tbody|tfoot|tr|td|th)\b[^>]*\bclassName=["'`{][^>]*\bsr-only\b/g)) {
      bad.push(`${path.split(/[\\/]/).pop()}: <${m[1]}>`);
    }
  }
  assert.deepEqual(bad, []);
});

test("only the PC app asks for full screen, on the first click", () => {
  const asked = (matching: string[]) => {
    const heard: string[] = [];
    (globalThis as { window?: unknown }).window = {
      matchMedia: (q: string) => ({ matches: matching.includes(q) }),
      addEventListener: (name: string) => heard.push(name),
    };
    try { fillScreenOnFirstClick(); } finally { delete (globalThis as { window?: unknown }).window; }
    return heard;
  };
  const mouse = "(hover: hover) and (pointer: fine)";
  assert.deepEqual(asked(["(display-mode: window-controls-overlay)", mouse]), ["pointerdown"]);
  assert.deepEqual(asked(["(display-mode: standalone)"]), []); // the phone and the tablet
  assert.deepEqual(asked([mouse]), []); // a browser tab
});

test("screen-reader-only content is pinned top left, so it can't make the page scroll into nothing", () => {
  const css = readFileSync(join(SRC, "index.css"), "utf8");
  assert.match(css, /\.sr-only\s*\{[^}]*top:\s*0[^}]*left:\s*0/);
});

test("the page can never be wider than the screen, so the phone's tab bar stays in view", () => {
  const css = readFileSync(join(SRC, "index.css"), "utf8");
  assert.match(css, /html,\s*body\s*\{[^}]*overflow-x:\s*clip/);
});
