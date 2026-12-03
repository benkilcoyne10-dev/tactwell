// "Since you slept" (BACKLOG §23): the morning band's rows, kept apart from the component so tests can run it.

export type SinceSleptItem = { mission: string; name: string; from: number; to: number; delta: number; unit: string;
  status_from: string | null; status_to: string; flipped: boolean; line: string };
export type SinceSleptBand = { basis: "overnight" | "since yesterday"; since: string | null; items: SinceSleptItem[];
  night_shift: { task: string; path: string }[]; lines: string[]; say: string; moved: boolean; show: boolean };
export type BandRow = { key: string; delta: string; tone: "up" | "down" | "flat"; text: string };

const num = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
const word = (s: string) => s.replace("_", " ");

/** One row per thing that moved, signed delta first. */
export function bandRows(b: SinceSleptBand): BandRow[] {
  const rows: BandRow[] = b.items.map((i) => ({
    key: i.mission,
    delta: i.delta ? `${i.delta > 0 ? "+" : "−"}${num(Math.abs(i.delta))}` : "•",
    tone: i.delta > 0 ? "up" : i.delta < 0 ? "down" : "flat",
    text: i.delta
      ? `${i.name}: ${num(i.from)} → ${num(i.to)} ${i.unit}${i.flipped ? `, now ${word(i.status_to)}` : ""}`
      : `${i.name} is now ${word(i.status_to)}`,
  }));
  if (b.night_shift.length) {
    rows.push({ key: "night-shift", delta: `${b.night_shift.length}`, tone: "up",
      text: `Night shift finished ${b.night_shift.length === 1 ? `"${b.night_shift[0].task}"` : `${b.night_shift.length} jobs`}` });
  }
  return rows;
}
