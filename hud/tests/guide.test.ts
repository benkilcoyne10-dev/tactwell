import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { canTip, closed, load, showed, TIP_MS, TIPS, TOUR, TOUR_KEY, type Ctx } from "../src/guideRules.ts";

const MIN = 60_000, DAY = 86_400_000, T0 = 1_800_000_000_000;
const src = (path: string) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");
// the app opened 10 minutes ago, last keypress 5 minutes ago, chat box idle
const ctx = (over: Partial<Ctx> = {}): Ctx => ({ now: T0, opened: T0 - 10 * MIN, typed: T0 - 5 * MIN, busy: false, touring: false, ...over });

test("a tip waits 2 minutes after opening and 1 minute after typing", () => {
  const s = load(null);
  assert.equal(canTip(s, ctx()), true);
  assert.equal(canTip(s, ctx({ opened: T0 - 2 * MIN + 1 })), false);
  assert.equal(canTip(s, ctx({ opened: T0 - 2 * MIN })), true);
  assert.equal(canTip(s, ctx({ typed: T0 - MIN + 1 })), false);
  assert.equal(canTip(s, ctx({ typed: T0 - MIN })), true);
});

test("never while the chat box is busy (focus, text or listening) or during the tour", () => {
  assert.equal(canTip(load(null), ctx({ busy: true })), false);
  assert.equal(canTip(load(null), ctx({ touring: true })), false);
});

test("at most 1 tip a day and 3 a week", () => {
  let s = showed(load(null), T0 - 23 * 60 * MIN);
  assert.equal(canTip(s, ctx()), false, "one in the last 24 h");
  s = showed(load(null), T0 - DAY);
  assert.equal(canTip(s, ctx()), true);
  s = [6, 4, 2].reduce((a, d) => showed(a, T0 - d * DAY), load(null));
  assert.equal(canTip(s, ctx()), false, "three in the last 7 days");
  assert.equal(canTip(s, ctx({ now: T0 + DAY, opened: T0, typed: T0 })), true, "the oldest has left the week");
  assert.equal(showed(s, T0 + 3 * DAY).shown.length, 2, "older than a week is dropped");
});

test("3 dismissed in a row means quiet for 14 days; a tip left to fade breaks the run", () => {
  let s = load(null);
  s = closed(s, T0, true); s = closed(s, T0, true);
  assert.equal(closed(closed(s, T0, false), T0, true).quiet, 0);
  s = closed(s, T0, true);
  assert.equal(s.quiet, T0 + 14 * DAY);
  assert.equal(s.streak, 0);
  assert.equal(canTip(s, ctx({ now: T0 + 14 * DAY - 1, opened: 0, typed: 0 })), false);
  assert.equal(canTip(s, ctx({ now: T0 + 14 * DAY, opened: 0, typed: 0 })), true);
});

test("the switch: Tips off and Off show no tips; a broken saved value falls back to On", () => {
  assert.equal(canTip({ ...load(null), mode: "tips" }, ctx()), false);
  assert.equal(canTip({ ...load(null), mode: "off" }, ctx()), false);
  assert.equal(load("{not json").mode, "on");
  assert.equal(load('{"mode":"tips"}').mode, "tips");
  assert.equal(TIP_MS, 12_000);
});

test("the tour: six steps on the planned pages, by name", () => {
  assert.equal(TOUR.length, 6);
  assert.deepEqual(TOUR.map((t) => t.tab), ["Today", "Today", "Fresh start", "Home", "Today", "Basil"]);
  assert.match(TOUR[0].say, /^Hi, I'm \{name\}/);
  assert.match(TOUR[3].say, /demo house/);
  assert.match(TOUR[4].say, /Hey \{name\}/);
  assert.match(TOUR[5].say, /rename me or turn me off/);
  const app = src("App.tsx");
  for (const t of TOUR) assert.ok(app.includes(`key: "${t.tab}"`), `${t.tab} is a page`);
});

test("every bubble has Next, Back, Skip tour, an X, Don't show again and Esc; no sounds or AI calls", () => {
  const g = src("components/Guide.tsx");
  for (const s of [">Back<", '"Next"', ">Skip tour<", 'aria-label="Close"', ">Don't show again<", '"Escape"', "prefers-reduced-motion"])
    assert.ok(g.includes(s), s);
  assert.doesNotMatch(g, /new Audio|\.play\(|fetch\(|\bpost\(|\bapi\(/);
  for (const t of TIPS) assert.ok(t.length < 90, t);
});

test("the guide loads lazily, outside the entry bundle", () => {
  assert.match(src("components/Console.tsx"), /lazy\(\(\) => import\("\.\/Guide"\)\)/);
  assert.doesNotMatch(src("App.tsx"), /from "\.\/components\/Guide"|guideRules/);
});

test("the tour runs once, only after a real first run", () => {
  assert.equal(TOUR_KEY, "tactwell.tour"); // the first-run files spell it out so they don't pull in the guide's chunk
  assert.match(src("components/AssistantCard.tsx"), /localStorage\.setItem\("tactwell\.tour", "1"\)/);
  const house = src("components/HouseSetup.tsx");
  assert.match(house, /getItem\("tactwell\.tour"\) === "1"\) localStorage\.setItem\("tactwell\.tour", "go"\)/);
  assert.match(src("components/Guide.tsx"), /localStorage\.removeItem\(TOUR_KEY\)/);
});
