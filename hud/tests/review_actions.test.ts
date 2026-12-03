import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { copyThen, forDay, forgetAsk, numberFrom, signaturePace } from "../src/reviewActions.ts";

const src = (name: string) => readFileSync(new URL(`../src/components/${name}.tsx`, import.meta.url), "utf8");

test("copy then approve: the copy comes first, and a failed copy approves nothing", async () => {
  const seen: string[] = [];
  await copyThen("hi", async (t) => { seen.push(t); }, async () => { seen.push("approved"); });
  assert.deepEqual(seen, ["hi", "approved"]);
  await assert.rejects(copyThen("hi", async () => { throw new Error("no clipboard"); }, async () => { seen.push("again"); }));
  assert.equal(seen.length, 2);
  assert.match(src("InboxActions"), /copyThen\(draft, \(t\) => navigator\.clipboard\.writeText\(t\)/);
});

test("a mistyped or empty number is refused, never read as remove or zero", () => {
  for (const bad of ["$20", "20,00", "7.5h", "", "  ", "Infinity"]) assert.equal(numberFrom(bad), null, bad);
  assert.equal(numberFrom(" 20.5 "), 20.5);
  assert.equal(numberFrom("0"), 0);
  assert.match(src("BrainChoice"), /!clear && budget === null/);
  assert.doesNotMatch(src("SettingsPanel"), /save\(Number\(v\)\)/);
});

test("forget asks first and names the memories that go, by whole words", () => {
  const ask = forgetAsk(" ed ", ["Ed likes tea", "Gym on Wednesday", "call ed."]);
  assert.match(ask, /about "ed"/);
  assert.ok(ask.includes("• Ed likes tea") && ask.includes("• call ed."));
  assert.ok(!ask.includes("Wednesday"));
  assert.match(forgetAsk("c++ (old)", []), /No memory listed here/);
  assert.match(forgetAsk("tea", Array(9).fill("tea")), /and 3 more/);
});

test("every permanent delete asks first", () => {
  for (const [name, taps] of [["Memory", 3], ["Tasks", 1], ["MyProtocols", 1], ["OfferCard", 1]] as const) {
    assert.equal(src(name).split("window.confirm(").length - 1, taps, name);
  }
});

test("signatures short after the collecting window never read as on pace", () => {
  assert.equal(signaturePace({ collected: 40, per_day: 0, under: true }, 55), "15 short");
  assert.equal(signaturePace({ collected: 40, per_day: 3, under: true }, 55), "3 a day to stay on pace");
  assert.equal(signaturePace({ collected: 60, per_day: 0, under: false }, 55), "Target met");
  assert.match(src("WarRoom"), /signaturePace\(s, goal\)/);
});

test("Rewind only shows the day that is picked", () => {
  const out = { facts: { date: "2026-11-29" } };
  assert.equal(forDay(out, "2026-11-29"), out);
  assert.equal(forDay(out, "2026-11-28"), null);
  assert.equal(forDay(null, "2026-11-28"), null);
  assert.doesNotMatch(src("Rewind"), /out\?\./);
});

test("removing a meter reading names it and asks first", () => {
  assert.match(src("Walkthrough"), /window\.confirm\(`Remove the .*\$\{r\.reading\}/s);
});

test("a typo in a KPI target is pointed out, not sent as a reset", () => {
  assert.match(src("Scorecard"), /!reset && target === null/);
});
