import { test } from "node:test";
import assert from "node:assert/strict";
import { cards, HINTS } from "../src/opmanual.ts";

const section = (key: string, extra = {}) => ({ key, title: key, said: [], observed: [], ...extra });

test("what lifts and what drains lead, every section has a hint, unknown ones are left out", () => {
  const out = cards(["energy", "stuck", "drains", "helps", "rules", "mystery"].map((k) => section(k)));
  assert.deepEqual(out.map((c) => c.key), ["helps", "drains", "energy", "stuck", "rules"]);
  assert.equal(out[0].title, "▲ What lifts me");
  for (const c of out) assert.ok(HINTS[c.key]);
});

test("his words come newest first, then the data, each line with its source", () => {
  const [card] = cards([section("helps", {
    said: [{ id: "a", text: "music", day: "2026-11-28" }, { id: "b", text: "a walk", day: "2026-11-29" }],
    observed: ["3 focus blocks in the last 30 days, usually 25 minutes."],
  })]);
  assert.deepEqual(card.lines.map((l) => [l.text.split(" ")[0], l.said]), [["a", true], ["music", true], ["3", false]]);
  assert.equal(card.lines[0].why, "You said this on Nov 29.");
  assert.match(card.lines[2].why, /your own focus history/);
});
