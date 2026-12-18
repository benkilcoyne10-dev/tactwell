import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { restLine, ringsShown, spokenOn } from "../src/spoken.ts";

const SRC = join(import.meta.dirname, "..", "src");
const read = (f: string) => readFileSync(join(SRC, f), "utf8");

const base = { state: "idle" as const, was: false, quiet: false, pending: 0 };

test("the spoken-to layer comes up when he's heard or speaking, and thinking only keeps it up", () => {
  assert.equal(spokenOn({ ...base, state: "listening" }), true);
  assert.equal(spokenOn({ ...base, state: "speaking" }), true);
  assert.equal(spokenOn({ ...base, state: "thinking" }), false); // a typed message never raises it
  assert.equal(spokenOn({ ...base, state: "thinking", was: true }), true);
  assert.equal(spokenOn({ ...base, state: "thinking", voice: true }), true); // the desk "Hey Basil"
  assert.equal(spokenOn({ ...base, voice: true }), true); // its speaker is still going
  assert.equal(spokenOn({ ...base, was: true }), false);
  assert.equal(spokenOn({ ...base, state: "offline", was: true }), false);
});

test("never over a waiting confirmation or in quiet hours", () => {
  assert.equal(spokenOn({ ...base, state: "speaking", pending: 1 }), false);
  assert.equal(spokenOn({ ...base, state: "speaking", quiet: true }), false);
});

test("no rings on the resting screen; the spoken-to layer keeps them while it leaves", () => {
  assert.equal(ringsShown("idle"), false);
  assert.equal(ringsShown("offline"), false);
  for (const s of ["listening", "thinking", "speaking"]) assert.equal(ringsShown(s), true);
  assert.equal(ringsShown("idle", true), true);
});

test("Today at rest shows one line: the house first, then the one thing, the next event, Basil's read", () => {
  const next = { title: "Dentist", when: "12:30 PM", chip: "in 2 h", live: false };
  assert.deepEqual(restLine({ alert: "Front door is unlocked.", one: "File the form", next, fact: "clear day" }),
    { text: "Front door is unlocked.", sub: "", warn: true });
  assert.deepEqual(restLine({ one: "File the form", next }), { text: "File the form", sub: "The one thing", warn: false });
  assert.deepEqual(restLine({ next }), { text: "Dentist", sub: "12:30 PM · in 2 h", warn: false });
  assert.equal(restLine({ next: { ...next, live: true, when: "Now", chip: "until 1:00 PM" } })?.sub, "Now · until 1:00 PM");
  assert.equal(restLine({ next: null, fact: "nothing on today" })?.text, "Nothing on today");
  assert.equal(restLine({ alert: "", one: "", next: null, fact: "" }), null); // the screen falls back to the greeting
});

test("Today at rest is the clock and the line: no rings, no accent, the rest behind More", () => {
  const today = read("components/Today.tsx");
  const rest = today.slice(today.indexOf("function Rest("), today.indexOf("function Hero("));
  assert.ok(rest.length > 0, "Today has a rest view");
  for (const loud of ["HudRings", "VitalRings", "<Orb", "glow", "color-arc", "deck-card", "<Card"])
    assert.ok(!rest.includes(loud), `${loud} is not on the resting screen`);
  // one line, and one quiet control for everything else
  assert.equal(rest.match(/<button /g)?.length, 2); // the date (Rewind) and More
  assert.match(rest, /aria-controls="today-more"/);
  // everything else mounts only once More is open, or under the first screen on a phone
  const page = today.slice(today.indexOf("export default function Today"));
  const gate = page.indexOf("{(more || !big) && (");
  assert.ok(page.indexOf("<Rest ") > 0 && page.indexOf("<Rest ") < gate, "the rest view comes first");
  for (const card of ["<Hero ", "<MorningCard ", "<MissionOneThing ", 'name="WeekStrip"', "<VitalTiles ", "<Timeline "])
    assert.ok(page.indexOf(card) > gate, `${card} waits behind More`);
  assert.match(today, /const \[more, setMore\] = useState\(false\)/); // every visit starts at rest
});

test("the spoken-to layer is solid, hides the page under it, and still takes no taps", () => {
  const layer = read("components/SpokenLayer.tsx");
  assert.match(layer, /className="pointer-events-none fixed inset-x-0 bottom-28 top-0 [^"]* bg-ink [^"]*lg:bottom-0/);
  assert.doesNotMatch(layer, /bg-ink\/|backdrop-blur|opacity-/); // no glass: nothing reads through
  assert.match(layer, /document\.documentElement\.dataset\.spoken = ""/);
  assert.match(layer, /delete document\.documentElement\.dataset\.spoken/); // the page comes back when it leaves
  assert.match(read("index.css"), /html\[data-spoken\] main \{ visibility: hidden; \}/);
  assert.match(layer, /motion-reduce:animate-none/);
});
