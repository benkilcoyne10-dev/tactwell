import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { motionAt } from "../src/lib.ts";
import { currentWeather, dayChip, dueLabel, rowDays } from "../src/reviewToday.ts";
import { upNext } from "../src/station.ts";

const today = readFileSync(join(import.meta.dirname, "..", "src", "components", "Today.tsx"), "utf8");

test("HT4: body numbers from before today are marked", () => {
  const now = new Date(2026, 11, 1, 6);
  assert.equal(dayChip("2026-12-01", now), "");
  assert.equal(dayChip(undefined, now), "");
  assert.equal(dayChip("2026-11-30", now), "yesterday");
  assert.match(dayChip("2026-11-28", now), /28/);
  assert.match(today, /dayChip\(health\.data\?\.latest\?\.date, now\)/);
  assert.match(today, /\{vitalsDay\}<\/span>/);
  assert.match(today, /dayChip\(v\.as_of/);
});

const at = (h: number, day = 30) => new Date(2026, 10, day, h).getTime();

test("HS4: the wall never calls tomorrow's all-day event today's", () => {
  const tomorrow = { title: "Move", start: new Date(at(0, 31)).toISOString(), end: new Date(at(0, 32)).toISOString(), all_day: true };
  assert.equal(upNext([tomorrow], at(13)), null);
  assert.equal(upNext([tomorrow], at(0, 31))?.chip, "Today");
});

test("HT5: old weather drops past hours and days and says it is old", () => {
  const w = { stale: false, hours: [{ time: "2026-11-30T22:00" }, { time: "2026-11-30T23:00" }, { time: "2026-12-01T06:00" }],
    days: [{ date: "2026-11-30" }, { date: "2026-12-01" }] };
  const fresh = currentWeather(w, new Date(2026, 10, 30, 22, 40));
  assert.deepEqual([fresh.stale, fresh.hours?.length, fresh.days?.length], [false, 3, 2]);
  const old = currentWeather(w, new Date(2026, 11, 1, 6, 10));
  assert.deepEqual([old.stale, old.hours?.[0].time, old.days?.[0].date], [true, "2026-12-01T06:00", "2026-12-01"]);
  assert.equal(currentWeather({ ...w, stale: true }, new Date(2026, 10, 30, 22, 40)).stale, true);
  assert.match(today, />out of date</);
  assert.match(today, /<WeatherPill w=\{wx\}/);
});

test("HH7: the room sheet reads Home Assistant's motion time", () => {
  assert.ok(motionAt("2026-11-30T20:00:00-06:00"));
  const strip = readFileSync(join(import.meta.dirname, "..", "src", "components", "RoomsStrip.tsx"), "utf8");
  assert.match(strip, /const ts = motionAt\(v\)/);
});

test("HT6: calendar answers say which day each event is on", () => {
  const now = new Date(2026, 10, 30, 9);
  assert.deepEqual(rowDays(["2026-11-30T14:00", "2026-11-30T16:00"], now), ["", ""]);
  const [a, b, c] = rowDays(["2026-11-30T14:00", "2026-12-01T09:00", "2026-12-08"], now);
  assert.equal(a, "Today");
  assert.equal(b, new Date(2026, 11, 1).toLocaleDateString([], { weekday: "short" }));
  assert.match(c, /8/);
  assert.notEqual(rowDays(["2026-12-01T09:00"], now)[0], "");
  const cards = readFileSync(join(import.meta.dirname, "..", "src", "components", "AnswerCards.tsx"), "utf8");
  assert.match(cards, />\{days\[i\]\}</);
});

test("HT8: reminders on Today say which day they are for", () => {
  const now = new Date(2026, 10, 30, 21);
  assert.match(dueLabel("2026-11-30T22:00", now), /^10:00/);
  assert.match(dueLabel("2026-12-01T07:00", now), /^Tomorrow 7:00/);
  assert.match(dueLabel("2026-11-28T07:00", now), /28 7:00/);
  const more = readFileSync(join(import.meta.dirname, "..", "src", "components", "TodayMore.tsx"), "utf8");
  assert.match(more, /sub: dueLabel\(r\.due, /);
});

test("HT11: a late plan step shows its date, with no blame wording or red", () => {
  assert.match(today, /was due \$\{md\(`\$\{m\.due\}T12:00`\)\}/);
  assert.doesNotMatch(today, /d overdue|m\.days_left < 0 \? "text-bad"/);
});
