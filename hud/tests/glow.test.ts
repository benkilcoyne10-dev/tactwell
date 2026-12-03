import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// DESIGN.md "Never": glow shadows on content, and colored glow halos. Depth comes from elevation (a dark
// drop shadow, a hairline), never from a colored 0-offset glow. This pins it for every component.
const DIR = join(import.meta.dirname, "..", "src", "components");
const files = readdirSync(DIR).filter((f) => f.endsWith(".tsx"));

test("no colored glow shadows or drop-shadow halos in components", () => {
  const bad: string[] = [];
  for (const f of files) {
    const src = readFileSync(join(DIR, f), "utf8");
    // shadow-[0_0_Npx_rgba(r,g,b,a)] with a non-black color, or any drop-shadow-[0_0_…] halo
    for (const m of src.matchAll(/(?:drop-)?shadow-\[0_0_[^\]]*rgba\((\d+),(\d+),(\d+),[^\]]*\]/g)) {
      if (m[1] !== "0" || m[2] !== "0" || m[3] !== "0") bad.push(`${f}: ${m[0]}`);
    }
  }
  assert.deepEqual(bad, []);
});

test("no decorative colored light blobs (radial gradients) behind content", () => {
  const bad: string[] = [];
  for (const f of files) {
    const src = readFileSync(join(DIR, f), "utf8");
    // Tailwind arbitrary blobs and static inline ones; a computed one (a lamp that's on: Floorplan) is status, not decor
    for (const m of src.matchAll(/radial-gradient\([^`$]*?rgba\((\d+),\s*(\d+),\s*(\d+),\s*[\d.]+\)/g)) {
      const [r, g, b] = [m[1], m[2], m[3]].map(Number);
      if (!(r === g && g === b)) bad.push(`${f}: ${m[0].slice(0, 70)}`);
    }
  }
  assert.deepEqual(bad, []);
});

// no exceptions: the Mind map's topic colors are a tint and a hairline now, not a glow
const INLINE_GLOW_OK = new Set<string>();

test("no inline glow halos (drop-shadow or box-shadow with zero offset) in components", () => {
  const bad: string[] = [];
  for (const f of files) {
    if (INLINE_GLOW_OK.has(f)) continue;
    const src = readFileSync(join(DIR, f), "utf8");
    for (const m of src.matchAll(/drop-shadow\(0 0 [^)]*\)|boxShadow: `0 0 \d+px \$\{/g)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});

test("components use color tokens, not raw hex classes", () => {
  const bad: string[] = [];
  for (const f of [...files, "../App.tsx"]) {
    const src = readFileSync(join(DIR, f), "utf8");
    for (const m of src.matchAll(/\b(?:text|bg|border|ring|from|to|via)-\[#[0-9a-fA-F]{3,8}\]/g)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});

test("no pictographic emoji as icons or bullets (typographic marks like ✓ ✕ ★ are fine)", () => {
  const bad: string[] = [];
  for (const f of [...files, "../App.tsx"]) {
    const src = readFileSync(join(DIR, f), "utf8");
    for (const m of src.matchAll(/[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}]/gu)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});

test("no raw old-accent or ad-hoc hover hex in components", () => {
  const bad: string[] = [];
  for (const f of files) {
    const src = readFileSync(join(DIR, f), "utf8");
    for (const m of src.matchAll(/hover:bg-\[#[0-9a-fA-F]{3,8}\]/g)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});
