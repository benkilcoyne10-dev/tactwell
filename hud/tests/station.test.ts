import { test } from "node:test";
import assert from "node:assert/strict";
import { captionLine, inAppStation, upNext } from "../src/station.ts";

const at = (h: number, m = 0, day = 28) => new Date(2026, 10, day, h, m).getTime();
const ev = (title: string, s: number, e: number, all_day = false) =>
  ({ title, start: new Date(s).toISOString(), end: new Date(e).toISOString(), all_day });

test("up next: the live event first, then the next one with a countdown", () => {
  const now = at(19, 40);
  const live = upNext([ev("Call", at(19, 30), at(20, 0)), ev("Later", at(21, 0), at(22, 0))], now);
  assert.equal(live?.live, true);
  assert.equal(live?.when, "Now");
  assert.match(live?.chip ?? "", /^until /);
  const soon = upNext([ev("Cancel Paramount+", at(20, 0), at(20, 15))], now);
  assert.deepEqual([soon?.title, soon?.chip, soon?.live], ["Cancel Paramount+", "in 20 min", false]);
  assert.equal(soon?.when, new Date(at(20, 0)).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
});

test("up next: hours later today, tomorrow, nothing past 36 hours", () => {
  const now = at(9, 0);
  assert.equal(upNext([ev("Lunch", at(11, 30), at(12, 30))], now)?.chip, "in 2 h 30 m");
  assert.equal(upNext([ev("Meditate", at(9, 40, 29), at(9, 50, 29))], now)?.chip, "Tomorrow");
  assert.equal(upNext([ev("Far", at(9, 0, 30), at(10, 0, 30))], now), null);
  assert.equal(upNext([ev("Done", at(7, 0), at(8, 0))], now), null); // over already
});

test("up next: an all-day event only when nothing timed is coming", () => {
  const now = at(15, 0);
  const allDay = ev("Thanksgiving weekend", at(0, 0), at(0, 0, 29), true);
  assert.equal(upNext([allDay], now)?.when, "All day");
  assert.equal(upNext([allDay, ev("Dinner", at(18, 0), at(19, 0))], now)?.title, "Dinner");
});

test("the Basil app's WebView is an in-app station; Chrome isn't", () => {
  const wv = "Mozilla/5.0 (Linux; Android 16; SM-X230; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/142.0 Safari/537.36";
  const chrome = "Mozilla/5.0 (Linux; Android 16; SM-X230) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36";
  assert.equal(inAppStation(wv), true);
  assert.equal(inAppStation(chrome), false);
});

test("the caption band: live words, then the last reply for a while, then quiet", () => {
  const last = { text: "Here's what I found.", ts: 1000 };
  assert.equal(captionLine("Saying this now", last, 1_010_000), "Saying this now");
  assert.equal(captionLine("", last, 1_030_000), "Here's what I found.");
  assert.equal(captionLine("", last, 1_100_000), "");
  assert.equal(captionLine("", undefined, 1_000_000), "");
});
