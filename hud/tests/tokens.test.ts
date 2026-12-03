import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { T, MOOD, SERIES, LIGHT, TOPIC, RADIUS_SCALE, scoreColor, withAlpha } from "../src/tokens.ts";

const SRC = join(import.meta.dirname, "..", "src");
const CSS = readFileSync(join(SRC, "index.css"), "utf8");
const COMPONENTS = join(SRC, "components");
const sources = () => [
  ...readdirSync(COMPONENTS).filter((f) => f.endsWith(".tsx") || f.endsWith(".ts")).map((f) => join(COMPONENTS, f)),
  join(SRC, "App.tsx"),
];
const code = (src: string) => src.split("\n").filter((l) => !/^\s*(\/\/|\/\*|\*)/.test(l)).join("\n");

test("tokens.ts mirrors the @theme colors in index.css", () => {
  const css = (name: string) => CSS.match(new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1].toLowerCase();
  const names: Record<keyof typeof T, string> = {
    ink: "ink", panel: "panel", raised: "raised", edge: "edge", text: "text", dim: "dim", faint: "faint",
    glow: "glow", warn: "warn", bad: "bad", warm: "warm", sky: "sky", sleep: "sleep", rose: "rose",
    chat: "chat", selected: "selected", amber: "amber", sage: "sage",
  };
  for (const [k, name] of Object.entries(names)) assert.equal(T[k as keyof typeof T], css(name), `--color-${name}`);
});

test("data series, moods and the score ramp stay on the palette", () => {
  const palette = new Set<string>(Object.values(T));
  for (const c of [...Object.values(SERIES), ...Object.values(MOOD)]) assert.ok(palette.has(c), c);
  assert.equal(scoreColor(null), T.faint);
  assert.equal(scoreColor(82), T.glow);
  assert.equal(scoreColor(50), T.warm);
  assert.equal(scoreColor(20), T.bad);
  assert.equal(LIGHT.length, new Set(LIGHT.map((l) => l.key)).size);
  assert.equal(TOPIC.length, 10);
});

test("the stylesheet spells colors only inside @theme (tints of a token go through color-mix)", () => {
  const start = CSS.indexOf("@theme {");
  const rest = CSS.slice(CSS.indexOf("}", start) + 1).split("\n").filter((l) => !/^\s*\/\*/.test(l)).join("\n");
  const hexes = [...rest.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]).filter((h) => h !== "#000"); // #000 = mask alpha
  assert.deepEqual(hexes, []);
  const tokenRgb = ["134, 214, 176", "232, 189, 106", "239, 125, 112", "240, 211, 154"];
  const literal = [...rest.matchAll(/rgba\((\d+),\s*(\d+),\s*(\d+)/g)].map((m) => `${m[1]}, ${m[2]}, ${m[3]}`).filter((t) => tokenRgb.includes(t));
  assert.deepEqual(literal, []);
});

test("withAlpha appends a two-digit alpha", () => {
  assert.equal(withAlpha(T.glow, 0.1), "#7e9fd91a");
  assert.equal(withAlpha(T.glow, 0), "#7e9fd900");
  assert.equal(withAlpha(T.glow, 2), "#7e9fd9ff");
});

test("no raw 6-digit hex colors in components (they come from tokens.ts)", () => {
  const bad: string[] = [];
  for (const f of sources()) for (const m of code(readFileSync(f, "utf8")).matchAll(/#[0-9a-fA-F]{6}\b/g)) bad.push(`${f.split(/[\\/]/).pop()}: ${m[0]}`);
  assert.deepEqual(bad, []);
});

test("every corner radius is on the stated scale, and the scale is defined in @theme", () => {
  const sizes = RADIUS_SCALE.map((c) => c.replace("rounded-", ""));
  for (const s of sizes) if (s !== "full" && s !== "none") assert.match(CSS, new RegExp(`--radius-${s}:`), `--radius-${s}`);
  const ok = new Set(["xs", ...sizes]);
  const bad: string[] = [];
  const re = /\brounded(?:-(?:t|b|l|r|tl|tr|bl|br|s|e))?(?:-\[[^\]]+\]|-[a-z0-9]+)?(?![\w[-])/g;
  for (const f of [...sources(), join(SRC, "index.css")]) {
    for (const m of code(readFileSync(f, "utf8")).matchAll(re)) {
      const cls = m[0];
      const size = cls === "rounded" ? "" : cls.split("-").pop()!;
      if (cls.includes("[") || !ok.has(size)) bad.push(`${f.split(/[\\/]/).pop()}: ${cls}`);
    }
  }
  assert.deepEqual(bad, []);
});
