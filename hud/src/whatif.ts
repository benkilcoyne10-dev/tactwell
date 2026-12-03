/** The signature what-if: at N signatures a day, when does the user reach the minimum and the buffer, and how many
 *  days are left to spare before the deadline? Pure (no imports) so the node tests load it as is. */
export type Pace = {
  reachMin: string | null; reachTarget: string | null; byLastDay: number; collectingDays: number;
  awaySkipped: number; spareDays: number | null;
};

const DAY = 86400000;
const toDay = (iso: string) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);

/** Collect `perDay` a day from `from` (or today, if later) through `lastDay`, skipping `away` days, starting
 *  with `have`. `spareDays` counts the days after the buffer (or the minimum, when there's no buffer) is reached,
 *  up to and including `lastDay`: room for a slow week. */
export function signaturePace(o: {
  perDay: number; have: number; min: number | null; target: number | null;
  from: string; today: string; lastDay: string; away?: string[];
}): Pace {
  const away = new Set(o.away ?? []);
  const start = Math.max(toDay(o.from), toDay(o.today));
  const end = toDay(o.lastDay);
  let total = o.have;
  let reachMin: string | null = o.min !== null && total >= o.min ? iso(Math.min(start, end)) : null;
  let reachTarget: string | null = o.target !== null && total >= o.target ? iso(Math.min(start, end)) : null;
  let days = 0;
  let skipped = 0;
  for (let t = start; t <= end; t += DAY) {
    if (away.has(iso(t))) { skipped++; continue; }
    days++;
    total += Math.max(0, o.perDay);
    if (o.min !== null && reachMin === null && total >= o.min) reachMin = iso(t);
    if (o.target !== null && reachTarget === null && total >= o.target) reachTarget = iso(t);
  }
  const goal = o.target !== null ? reachTarget : reachMin;
  const spare = goal === null ? null : Math.max(0, Math.round((end - toDay(goal)) / DAY));
  return { reachMin, reachTarget, byLastDay: total, collectingDays: days, awaySkipped: skipped, spareDays: spare };
}

/** "Dec 13" from "2026-12-13". */
export function shortDate(isoDay: string): string {
  const m = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][+isoDay.slice(5, 7) - 1];
  return `${m} ${+isoDay.slice(8, 10)}`;
}
