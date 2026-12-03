// Mission replay's arithmetic (hud/research/mission-replay): the range pills, the chart's two lines and the headline.
export type ReplayDay = { day: string; value: number; pace: number | null };
export type ReplayData = { id: string; name: string; unit: string; target: number | null; days: ReplayDay[];
  events: { day: string; kind: string; text: string }[] };
export const RANGES = [["2W", 14], ["3M", 92], ["All", 0]] as const;

const at = (iso: string) => Date.parse(`${iso}T12:00:00Z`);
export const shortDay = (iso: string) => new Date(at(iso)).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

/** The readings from the last `span` days before the newest one; 0 is all of them. */
export function inRange(days: ReplayDay[], span: number): ReplayDay[] {
  if (!span || !days.length) return days;
  const from = at(days[days.length - 1].day) - span * 86400000;
  return days.filter((d) => at(d.day) >= from);
}

/** The change from the first reading shown to the scrubbed one, in words. */
export function change(days: ReplayDay[], i: number): string {
  if (i <= 0) return "where this range starts";
  const diff = Math.round((days[i].value - days[0].value) * 10) / 10;
  return `${diff > 0 ? "+" : ""}${diff} since ${shortDay(days[0].day)}`;
}

/** SVG geometry: x by calendar date (a gap in readings stays a gap on the axis), y from zero or the lowest value. */
export function geometry(days: ReplayDay[], w: number, h: number) {
  const first = at(days[0].day), span = Math.max(1, at(days[days.length - 1].day) - first);
  const all = days.flatMap((d) => (d.pace == null ? [d.value] : [d.value, d.pace]));
  const lo = Math.min(0, ...all), hi = Math.max(lo + 1, ...all);
  const x = (iso: string) => Math.round((4 + ((at(iso) - first) / span) * (w - 8)) * 10) / 10;
  const y = (v: number) => Math.round((h - 4 - ((v - lo) / (hi - lo)) * (h - 8)) * 10) / 10;
  const path = (pts: [string, number][]) => pts.map(([d, v], i) => `${i ? "L" : "M"}${x(d)} ${y(v)}`).join("");
  return { x, y, line: path(days.map((d) => [d.day, d.value])),
    pace: path(days.filter((d) => d.pace != null).map((d) => [d.day, d.pace as number])) };
}
