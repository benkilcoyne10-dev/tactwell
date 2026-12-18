import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";

// The server serves only /assets and a few root files: a font at /fonts/... is a 404 on every screen.
test("every font in index.css is a relative file Vite builds into /assets", () => {
  const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
  const urls = [...css.matchAll(/url\(([^)]*woff2)\)/g)].map((m) => m[1]);
  assert.ok(urls.length > 0);
  for (const u of urls) assert.ok(u.startsWith("./") && existsSync(new URL(`../src/${u}`, import.meta.url)), u);
});
