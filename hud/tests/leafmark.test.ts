import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

test("the logo is the Tactwell mark everywhere; the leaf is only a face you can pick", () => {
  const dir = new URL("../src/components/", import.meta.url);
  const all = read("src/App.tsx") + readdirSync(dir).map((f) => readFileSync(new URL(f, dir), "utf8")).join("");
  assert.doesNotMatch(all, /LeafMark|leafPath/);
  const orb = read("src/components/Orb.tsx"); // the chat header and every other live presence
  assert.match(orb, /<Avatar size=/);
  assert.match(orb, /<TactwellMark size=\{32\}/); // the start-up tile
  assert.doesNotMatch(read("public/favicon.svg"), /#165c30|#8ad987/);
  assert.match(read("public/favicon.svg"), /M5\.5 5\.5h21/);
});
