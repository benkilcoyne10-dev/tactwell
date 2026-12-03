import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = (path: string) => readFileSync(new URL(`../src/components/${path}`, import.meta.url), "utf8");

test("the first run asks about Home Assistant only", () => {
  const form = src("HouseSetup.tsx");
  assert.ok(form.includes("I use Home Assistant") && form.includes("Not yet"));
  assert.ok(form.includes("not yet verified on a clean install"));
  assert.doesNotMatch(form, /Alexa|[Dd]oorbell|[Cc]amera|Cast|[Pp]lug/);
  // the network lookup and the connect steps wait for that pick
  assert.ok(form.indexOf("{ha && (") < form.indexOf("Look for it on this network"));
});

test("no sparkle avatar", () => {
  assert.doesNotMatch(src("avatarArt.tsx"), /spark/);
  assert.match(src("avatarArt.tsx"), /house: <path/);
});
