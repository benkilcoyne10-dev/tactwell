/** Today's plain rules for saying how old or which day something is (no React), pinned by tests/review_today.test.ts. */

import { hm, md, wd } from "./clock.ts";
import { isoDay } from "./lib.ts";

/** "" for today's (or undated) body numbers, else the word to show beside them: "yesterday", or "Nov 28". */
export function dayChip(date: unknown, now: Date): string {
  if (typeof date !== "string" || !date || date === isoDay(now)) return "";
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  return date === isoDay(yesterday) ? "yesterday" : md(`${date}T12:00`);
}

type Forecast = { stale?: boolean; hours?: { time: string }[]; days?: { date: string }[] };

/** The forecast with past hours and days dropped. Two or more past hours means it is old even when nobody said so
 * (a cached page that can't reach Basil). Times are the home's local clock, with no offset. */
export function currentWeather<W extends Forecast>(w: W, now: Date): W {
  const hours = w.hours?.filter((h) => Date.parse(h.time) > now.getTime() - 3600_000);
  const past = (w.hours?.length ?? 0) - (hours?.length ?? 0);
  return { ...w, stale: !!w.stale || past >= 2, hours, days: w.days?.filter((d) => d.date >= isoDay(now)) } as W;
}

/** The day to print on each row of a calendar answer: all "" when every row is today, else "Today", a weekday for
 * the six days ahead, or "Dec 8" further out (and for the past, where a weekday alone would read as coming up). */
export function rowDays(starts: string[], now: Date): string[] {
  const today = isoDay(now);
  const weekOut = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7);
  const days = starts.map((s) => {
    const d = new Date(s.length <= 10 ? `${s}T12:00` : s);
    if (Number.isNaN(d.getTime())) return "";
    const iso = isoDay(d);
    return iso === today ? "Today" : iso < today || d >= weekOut ? md(d) : wd(d);
  });
  return days.every((d) => d === "Today" || !d) ? days.map(() => "") : days;
}

/** A reminder's time, with its day when that isn't today: "7:00 AM", "Tomorrow 7:00 AM", "Nov 28 7:00 AM". */
export function dueLabel(due: string, now: Date): string {
  const d = new Date(due);
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const iso = isoDay(d);
  return (iso === isoDay(now) ? "" : iso === isoDay(tomorrow) ? "Tomorrow " : `${md(d)} `) + hm(d);
}
