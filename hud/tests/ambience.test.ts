import { test } from "node:test";
import assert from "node:assert/strict";
import { ACCENT, COOL, NIGHT_RED, ORB_MOOD, WARM, daylightTint, deepOf, hexRgb, moodTint, rgbHex, soundAllowed, soundFor,
  type RGB } from "../src/ambience.ts";

const at = (h: number, m = 0) => new Date(2026, 10, 27, h, m);
const SR = at(7, 11);
const SS = at(16, 20);

test("daylight: cool morning, basil green at midday, warm evening, deep red after 11 PM", () => {
  assert.deepEqual(daylightTint(at(12, 30), SR, SS), ACCENT);
  assert.deepEqual(daylightTint(at(8, 30), SR, SS), COOL);
  assert.deepEqual(daylightTint(at(17, 30), SR, SS), WARM);
  assert.deepEqual(daylightTint(at(23, 30), SR, SS), NIGHT_RED);
  assert.deepEqual(daylightTint(at(3, 0), SR, SS), NIGHT_RED);
  const dawn = daylightTint(at(6, 41), SR, SS); // halfway from night red to the morning's cool
  assert.ok(dawn[0] < NIGHT_RED[0] && dawn[0] > COOL[0]);
  const dusk = daylightTint(at(15, 35), SR, SS); // halfway into the evening warm-up
  assert.ok(dusk[0] > ACCENT[0] && dusk[0] < WARM[0]);
});

test("daylight follows the season and falls back without a sunrise", () => {
  const summer = daylightTint(at(21, 0), at(5, 15), at(20, 45));
  assert.deepEqual(summer, WARM); // a 8:45 PM sunset: still warm at 9
  assert.deepEqual(daylightTint(at(12, 0), at(5, 15), at(20, 45)), ACCENT);
  assert.deepEqual(daylightTint(at(12, 30)), ACCENT); // no feed: 7:00 and 16:30
  assert.deepEqual(daylightTint(at(12, 30), new Date("nope"), null), ACCENT);
});

test("UI sounds: off switch, quiet hours, and a wall display at night stay silent", () => {
  const base = { on: true, quiet: false, wall: false, hour: 14 };
  assert.equal(soundAllowed(base), true);
  assert.equal(soundAllowed({ ...base, on: false }), false);
  assert.equal(soundAllowed({ ...base, quiet: true }), false);
  assert.equal(soundAllowed({ ...base, wall: true }), true); // the wall tablet by day
  assert.equal(soundAllowed({ ...base, wall: true, hour: 22 }), false);
  assert.equal(soundAllowed({ ...base, wall: true, hour: 6 }), false);
  assert.equal(soundAllowed({ ...base, hour: 22 }), true); // his phone at 10 PM, outside quiet hours
});

test("one sound per batch: errors for his own failed taps, heads-up for news", () => {
  assert.equal(soundFor(["done"], true), "confirm");
  assert.equal(soundFor(["warn"], true), "error");
  assert.equal(soundFor(["info"], true), null); // a plain note from his own tap: no sound
  assert.equal(soundFor(["info", "done"], false), "headsup");
  assert.equal(soundFor(["done"], false), "confirm");
  assert.equal(soundFor([], false), null);
});

test("deep companion and hex", () => {
  assert.equal(rgbHex(ACCENT), "#7e9fd9"); // the design system's accent: Tactwell cobalt (Dec 2; was basil #86d6b0)
  assert.equal(rgbHex(deepOf(ACCENT)), "#2f576b"); // its deep companion, the same as --color-glow-deep
});

const IDLE: RGB = [134, 214, 176];

test("each feeling has its tint: proud green, excited amber, focused blue, concerned grey", () => {
  const [r, g, b] = ORB_MOOD.excited;
  assert.ok(r > g && g > b, "amber");
  assert.ok(ORB_MOOD.focused[2] > ORB_MOOD.focused[0], "blue");
  const grey = ORB_MOOD.concerned;
  assert.ok(Math.max(...grey) - Math.min(...grey) < 20, "grey");
  assert.deepEqual(ORB_MOOD.proud, IDLE); // proud is Basil's own green
});

test("the tint is faint and grows with intensity", () => {
  const mild = moodTint(IDLE, { feeling: "focused", intensity: 0.3 });
  const strong = moodTint(IDLE, { feeling: "focused", intensity: 0.9 });
  assert.ok(mild[2] > IDLE[2] && strong[2] > mild[2]);
  assert.ok(strong[1] > ORB_MOOD.focused[1] + 10, "never all the way to the mood's colour");
});

test("no mood, or an unknown one without a colour, leaves the plain halo", () => {
  assert.deepEqual(moodTint(IDLE, null), IDLE);
  assert.deepEqual(moodTint(IDLE, { feeling: "baffled" }), IDLE);
  assert.notDeepEqual(moodTint(IDLE, { feeling: "baffled", color: "#ff0000", intensity: 1 }), IDLE);
  assert.deepEqual(hexRgb("#96c8ff"), [150, 200, 255]);
  assert.equal(hexRgb("blue"), null);
});
