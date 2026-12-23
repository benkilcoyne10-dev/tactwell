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

test("Today loads the pack card, not the app-wide welcome a second time", () => {
  const today = src("Today.tsx");
  const line = today.split("\n").find((l) => l.includes("const FirstRunCard = lazy("));
  assert.ok(line, "Today has a lazy FirstRunCard");
  assert.match(line, /import\("\.\/FirstRun"\)\.then\(\(m\) => \(\{ default: m\.FirstRunCard \}\)\)/);
  assert.match(src("FirstRun.tsx"), /export function FirstRunCard\(/);
  assert.match(src("FirstRun.tsx"), /export \{ FirstRun as default \} from "\.\/AssistantCard"/); // why the plain import was wrong
});

test("the name question waits until the welcome and the house step are over", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /<NamePrompt basil=\{basil\} wait=\{!STATION && !signIn\} \/>/);
  const prompt = src("NamePrompt.tsx");
  assert.match(prompt, /if \(!basil\.state\?\.needs_name \|\| !ready\) return null;/);
  assert.match(prompt, /addEventListener\("tactwell:first-run-done"/);
  const house = src("HouseSetup.tsx");
  const done = house.slice(house.indexOf("function firstRunDone"), house.indexOf("export function HouseFirstRun"));
  assert.match(done, /dataset\.firstRun = "done"/);
  assert.match(done, /new Event\("tactwell:first-run-done"\)/);
});

test("the tour waits until the name question is answered", () => {
  assert.match(src("Console.tsx"), /<Guide [^>]*hold=\{!basil\.state \|\| !!basil\.state\.needs_name\}/);
  const guide = src("Guide.tsx");
  assert.match(guide, /if \(hold\) return;[\s\S]*localStorage\.removeItem\(TOUR_KEY\)[\s\S]*\}, \[hold\]\);/);
});

test("each setup step opens at its top, and the tour waits for the setup card's Done", () => {
  const card = src("FirstRun.tsx");
  const body = card.slice(card.indexOf("export function FirstRunCard"));
  assert.match(body, /top\.current\?\.scrollIntoView\(\{ block: "start" \}\)/);
  assert.match(body, /root\.setupCard = "open"/);
  assert.match(body, /delete root\.setupCard; dispatchEvent\(new Event\("tactwell:tour"\)\)/);
  const guide = src("Guide.tsx");
  const tour = guide.slice(guide.indexOf("const tour = () =>"), guide.indexOf("const key = () =>"));
  assert.ok(tour.indexOf('dataset.setupCard === "open") return') < tour.indexOf("removeItem(TOUR_KEY)"), "the tour is kept for later, not used up");
});

test("toasts move up while the phone's More sheet is open", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /<Toasts basil=\{basil\} lift=\{moreOpen\} \/>/);
  assert.match(src("Toasts.tsx"), /lift \? "top-\[calc\(64px\+env\(safe-area-inset-top\)\)\] lg:top-auto" : "bottom-\[calc\(84px/);
});

test("no empty page names a file", () => {
  const empty = readFileSync(new URL("../src/empty.ts", import.meta.url), "utf8");
  assert.doesNotMatch(empty, /\.ya?ml|data\//);
});
