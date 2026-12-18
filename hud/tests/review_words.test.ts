import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = (f: string) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("past dates read neutrally on the plan, upkeep and mind map, never in red", () => {
  for (const f of ["components/FreshStart.tsx", "components/Upkeep.tsx", "components/MindMap.tsx", "upkeep.ts", "mindmap.ts", "lib.ts"])
    assert.doesNotMatch(src(f), /[}\d] overdue|d overdue|"Overdue"/, f);
  assert.doesNotMatch(src("components/FreshStart.tsx"), /(late|overdue)[^\n]{0,40}(text|ring)-bad|chip text-bad/);
  assert.doesNotMatch(src("components/MindMap.tsx"), /(t\.late|d < 0)[^\n]{0,60}text-bad/);
});

test("switches and the house mode picker say their state to a screen reader", () => {
  for (const f of ["BluetoothCard", "Floorplan", "PcControl", "PushToggle", "Systems"]) {
    const tags = src(`components/${f}.tsx`).match(/<button className="switch[^\n]*/g) ?? [];
    assert.ok(tags.length, f);
    for (const t of tags) assert.match(t, /role="switch" aria-checked=\{/, f);
  }
  assert.match(src("components/Floorplan.tsx"), /aria-pressed=\{house\.mode === m\.key\}/);
});

test("a new confirm request and its error are announced", () => {
  const s = src("components/Confirmations.tsx");
  assert.match(s, /role="alert"[^>]*>\s*Waiting for your confirmation<span className="sr-only">/);
  assert.match(s, /act\.error && <p role="alert"/);
});

test("a sheet takes focus, keeps Tab inside and gives focus back", () => {
  const s = src("components/Sheet.tsx") + src("components/useModalFocus.ts");  // the focus work lives in the shared hook
  assert.match(s, /ref=\{box\} tabIndex=\{-1\}/);
  assert.match(s, /box\.current\?\.focus\(\)/);
  assert.match(s, /back\.focus\(/);
  assert.match(s, /e\.key !== "Tab"/);
});
