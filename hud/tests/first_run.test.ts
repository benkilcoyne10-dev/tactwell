import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = (path: string) => readFileSync(new URL(`../src/components/${path}`, import.meta.url), "utf8");

test("the first run offers the demo house in one press, and nothing unverified", () => {
  const file = src("HouseSetup.tsx");
  const offer = file.slice(file.indexOf("function DemoOffer"), file.indexOf("export function HouseFirstRun"));
  assert.match(offer, /send\(\{ devices: \[\], house: "demo" \}\)/);
  assert.doesNotMatch(offer, /Home Assistant|Alexa|[Dd]oorbell|[Cc]amera|Cast|[Pp]lug|type="(radio|checkbox)"/);
  assert.equal(offer.split("Request a device").length, 2); // one link, shown only once it has an address
  assert.match(offer, /DEVICE_REQUEST_URL && \(/);
});

test("Settings asks about Home Assistant only, and says what is unverified", () => {
  const form = src("HouseSetup.tsx");
  assert.ok(form.includes("I use Home Assistant") && form.includes("Not yet"));
  assert.ok(form.includes("not yet verified on a clean install"));
  // the connect steps wait for that pick; the lookup runs only when its button is pressed
  assert.ok(form.indexOf("{ha && (") < form.indexOf("HA_TOKEN"));
  assert.match(form, /onClick=\{\(\) => void look\(\)\}>Look for devices on this network/);
});

test("no sparkle avatar", () => {
  assert.doesNotMatch(src("avatarArt.tsx"), /spark/);
  assert.match(src("avatarArt.tsx"), /house: <path/);
});
