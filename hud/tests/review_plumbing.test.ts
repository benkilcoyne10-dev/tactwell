import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";

const src = (path: string) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");

test("every server change event refreshes the screen", () => {
  const re = src("useBasil.ts").match(/if \(\/(\^\([a-z|]+\))\/\.test\(ev\.topic\)\)/);
  assert.ok(re, "refresh topic list not found");
  const topics = new RegExp(re[1]);
  for (const t of ["twominute.started", "flags.changed", "driving.changed", "pins.changed",
    "missions.changed", "weekplan.changed", "packages.updated", "aikey.changed"]) assert.ok(topics.test(t), t);
});

test("a reload asked mid-fetch gets a fresh answer, same-tick cards share one", async () => {
  const code = src("components/useData.ts");
  const map = code.match(/^const inflight = .*$/m)![0];
  const fn = code.slice(code.indexOf("function fetchShared("), code.indexOf("const hidden = ()"));
  const calls: ((v: unknown) => void)[] = [];
  const api = () => new Promise((resolve) => calls.push(resolve));
  const fetchShared = new Function("api", `${stripTypeScriptTypes(`${map}\n${fn}`)}\nreturn fetchShared;`)(api);
  const tick = () => new Promise((r) => setTimeout(r, 0));

  const a = fetchShared("/x"), b = fetchShared("/x");
  assert.equal(a, b);
  await tick();
  assert.equal(calls.length, 1);
  const c = fetchShared("/x"), d = fetchShared("/x"); // a change landed while the request was out
  assert.equal(c, d);
  assert.notEqual(c, a);
  calls[0]("old");
  assert.equal((await a).value, "old");
  await tick();
  assert.equal(calls.length, 2);
  calls[1]("new");
  assert.equal((await c).value, "new");
  await tick();
  assert.equal(calls.length, 2); // no further fetch nobody asked for
});

test("reduced motion stops loops: one CSS pass, and no SVG animate", () => {
  assert.match(src("index.css"), /reduce\) \{(\s*\*, \*::before, \*::after \{[^}]*\})*?\s*\*, \*::before, \*::after \{ animation-iteration-count: 1 !important/);
  const map = src("components/HomeMap.tsx");
  const animates = map.split("<animate ").length - 1;
  assert.ok(animates > 0);
  assert.equal(map.match(/!still\(\) && <animate /g)?.length, animates);
});

test("cards put calendar titles and locations through the street-address scrub", () => {
  const raw: [string, RegExp][] = [
    ["MeetingPrepCard", /\{m\.title\}|\$\{m\.title\}/],
    ["LeaveByChip", /\{(p\.event|n\.event|r\.label)\}/],
    ["VAHubCard", /\{a\.(title|location)\}/],
    ["TravelCard", /tripSteps\(events,/],
  ];
  for (const [name, unscrubbed] of raw) {
    const code = src(`components/${name}.tsx`);
    assert.doesNotMatch(code, unscrubbed, name);
    assert.match(code, /import \{[^}]*(eventTitle|placeName)[^}]*\} from "\.\.\/lib"/, name);
  }
});

test("week plan card only asks about holds still ahead", () => {
  const code = src("components/WeekPlanCard.tsx");
  assert.match(code, /Date\.parse\(h\.start\) < Date\.now\(\)/);
  assert.match(code, /for \(const h of holds\)/);
  assert.match(code, /const open = holds\.filter/);
});

test("phone quick look clamps the long lines so it fits one screen", () => {
  const code = src("components/Glance.tsx");
  assert.match(code, /line-clamp-3[^"]*">\{ev \? ev\.title/);
  assert.match(code, /line-clamp-3[^"]*">\{step\.first_action\}/);
});
