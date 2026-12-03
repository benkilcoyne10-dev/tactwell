import { test } from "node:test";
import assert from "node:assert/strict";
import { debriefScript, debriefSlides, nightKey, shouldAutoOpen, type DebriefItem } from "../src/debrief.ts";

const item = (n: number, extra: Partial<DebriefItem> = {}): DebriefItem => ({
  at: `2026-11-27 0${n % 10}:00`, name: `Item ${n}`, id: `x-${n}`, result: "shipped", summary: `What ${n} does.`, try: "Today", ...extra,
});

test("slides: an intro, the top picks in order, what waits on the user, and the rest", () => {
  const items = [item(1, { name: "Basil's read on today", try: "Today" }), item(2, { name: '"What did I miss?"', try: "Memory" }),
    ...Array.from({ length: 8 }, (_, i) => item(i + 3)), item(11, { result: "partial" })];
  const slides = debriefSlides(items, [{ name: "Presence that works", id: "p" }]);
  assert.equal(slides[0].kind, "intro");
  assert.equal(slides[0].body, "10 upgrades shipped overnight, and 1 more under way. Here are the 5 you asked for most.");
  const picks = slides.filter((s) => s.kind === "item");
  assert.equal(picks.length, 5);
  assert.deepEqual(picks.map((s) => s.title).slice(0, 2), ["Basil's read on today", "What did I miss?"]);  // quotes dropped
  assert.equal(picks[1].kind === "item" && picks[1].tab, "Memory");
  const waiting = slides.find((s) => s.kind === "waiting");
  assert.ok(waiting && waiting.kind === "waiting" && waiting.title === "1 thing waits on you" && waiting.names[0] === "Presence that works");
  assert.deepEqual(slides[slides.length - 1], { kind: "outro", title: "And 6 more", body: "Everything else is in Assistant → Roadmap, with what each one does." });
});

test("slides: a short night and an empty one", () => {
  const two = debriefSlides([item(1), item(2)]);
  assert.equal(two[0].body, "2 upgrades shipped overnight. Here are the 2 you asked for most.");
  assert.equal(two[two.length - 1].title, "That's the night");
  assert.ok(!two.some((s) => s.kind === "waiting"));
  assert.deepEqual(debriefSlides([]), []);
});

test("script: a few sentences in his voice, never the whole list", () => {
  const items = [item(1, { name: "Basil's character, sharpened" }), item(2, { name: "What Basil has noticed" }),
    item(3, { name: "Wall display, rebuilt" }), item(4, { name: "Not said" })];
  const said = debriefScript(items, [{ name: "a", id: "a" }, { name: "b", id: "b" }], 7);
  assert.equal(said, "Good morning. While you slept I shipped 4 upgrades. The ones you asked for first: "
    + "Basil's character sharpened, What Basil has noticed and Wall display rebuilt. 2 things are waiting on you. "
    + "The rest is in the roadmap.");
  assert.ok(!debriefScript(items, [], 15).startsWith("Good morning"));
  assert.ok(!debriefScript(items, []).includes("waiting"));
  assert.equal(debriefScript([]), "");
});

test("auto-open: once per night, in the morning, only with news", () => {
  const morning = new Date(2026, 10, 27, 7, 15);
  assert.equal(nightKey(morning), "2026-11-26");  // a 7 AM debrief is about the night that started at 9 PM
  assert.equal(nightKey(new Date(2026, 10, 26, 23, 0)), "2026-11-26");
  assert.equal(shouldAutoOpen(true, "", morning), true);
  assert.equal(shouldAutoOpen(true, "2026-11-26", morning), false);  // already seen on this device
  assert.equal(shouldAutoOpen(false, "", morning), false);
  assert.equal(shouldAutoOpen(true, "", new Date(2026, 10, 27, 3, 0)), false);  // the runs are still going
  assert.equal(shouldAutoOpen(true, "", new Date(2026, 10, 27, 13, 0)), false);  // afternoon: the card is enough
  assert.equal(shouldAutoOpen(true, "2026-11-25", morning), true);  // yesterday's seen doesn't count
});

test("slides: an item's live-demo phrase rides along, empty when none was logged", () => {
  const slides = debriefSlides([item(1, { demo: "Basil, plan my week" }), item(2)]);
  const picks = slides.filter((s) => s.kind === "item");
  assert.equal(picks[0].kind === "item" && picks[0].demo, "Basil, plan my week");
  assert.equal(picks[1].kind === "item" && picks[1].demo, "");
});