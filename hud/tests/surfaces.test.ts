import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// DESIGN.md "Surfaces": a gradient or a backdrop blur is allowed only with a reason, and the reason lives here.
// A new one fails until it's added with its why; a removed one can only lower the count.
const SRC = join(import.meta.dirname, "..", "src");
const files = [
  ...readdirSync(join(SRC, "components")).filter((f) => f.endsWith(".tsx")).map((f) => `components/${f}`),
  "App.tsx",
];
const code = (f: string) =>
  readFileSync(join(SRC, f), "utf8").split("\n").filter((l) => !/^\s*(\/\/|\/\*|\*)/.test(l)).join("\n");
const count = (f: string, re: RegExp) => (code(f).match(re) ?? []).length;

const GRADIENTS: Record<string, [number, string]> = {
  "components/Floorplan.tsx": [2, "a scrim so text reads over the listing photo; the glow of a lamp that's actually on"],
  "components/Ambient.tsx": [1, "the wall's scrim over the photo"],
  "components/HomeMap.tsx": [1, "the shaded face of a wall in the 3D map"],
  "components/Vision.tsx": [1, "a caption scrim over a camera frame"],
  "App.tsx": [1, "a fade under the phone's floating tab bar, so scrolled content does not peek out below it"],
  "components/SpokenLayer.tsx": [1, "the cyan core behind Basil while he is spoken to (the Hybrid look)"],
};
const BLURS: Record<string, [number, string]> = {
  "components/Ambient.tsx": [3, "the wall's panels float over a full-bleed photo"],
  "components/StationHome.tsx": [1, "the wall's weather tiles, over the photo (moved here from Ambient)"],
  "components/AttentionQueue.tsx": [1, "its wall variant, over the photo"],
  "components/DayRing.tsx": [1, "its wall variant, over the photo"],
  "App.tsx": [2, "the phone tab bar and the floating talk button, over scrolling content"],
  "components/Sheet.tsx": [1, "the sheet's scrim"],
  "components/CommandPalette.tsx": [1, "the command bar's scrim"],
  "components/Debrief.tsx": [1, "a full-screen overlay"],
  "components/HomeMap.tsx": [1, "the room drawer's scrim"],
  "components/MilestoneMoment.tsx": [1, "a toast-like banner over content"],
  "components/NotificationDrawer.tsx": [1, "the drawer's scrim"],
  "components/RadialMenu.tsx": [1, "the radial menu's center, over content"],
  "components/Toasts.tsx": [1, "toasts over content"],
  "components/TwoMinute.tsx": [1, "a floating timer over content"],
};

test("every gradient has a stated reason", () => {
  const bad: string[] = [];
  for (const f of files) {
    const n = count(f, /gradient\(|bg-gradient|from-\[|via-\[/g);
    const ok = GRADIENTS[f]?.[0] ?? 0;
    if (n > ok) bad.push(`${f}: ${n} gradients, ${ok} allowed`);
  }
  assert.deepEqual(bad, []);
});

test("backdrop blur only on overlays and over photos, never on ordinary cards", () => {
  const bad: string[] = [];
  for (const f of files) {
    const n = count(f, /backdrop-blur|backdropFilter|backdrop-filter/g);
    const ok = BLURS[f]?.[0] ?? 0;
    if (n > ok) bad.push(`${f}: ${n} blurs, ${ok} allowed`);
  }
  assert.deepEqual(bad, []);
});

test("no colored glow shadow on the shell either (App.tsx)", () => {
  const src = code("App.tsx");
  const bad = [...src.matchAll(/shadow-\[0_0_[^\]]*rgba\((\d+),(\d+),(\d+)/g)].filter((m) => !(m[1] === "0" && m[2] === "0" && m[3] === "0")).map((m) => m[0]);
  for (const m of src.matchAll(/shadow-\[0_0_[^\]]*var\(--color-[^\]]*\]/g)) bad.push(m[0]);
  assert.deepEqual(bad, []);
});
