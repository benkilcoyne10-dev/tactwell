import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { getPref } from "../src/prefs.ts";

test("arc reactor is opt-in, themes only its own screen, and never animates", () => {
  assert.equal(getPref("arc"), false);
  const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
  const block = css.slice(css.indexOf("/* Arc reactor"));
  assert.ok(block.includes('html[data-theme="arc"] body::after') && block.includes("pointer-events: none"));
  assert.ok(!/animation|transition/.test(block.split("\n/*")[0]));
});
