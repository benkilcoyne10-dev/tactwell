// Home 2.0 (hud/research/home/patterns.md): house upkeep as tiles and rings instead of a list of sentences.

export type UpkeepStatus = "overdue" | "soon" | "ok" | "not_started";
export type UpkeepJob = { every_days: number; days_left: number | null; status: UpkeepStatus };

const ORDER: [UpkeepStatus, string, string][] = [
  ["overdue", "Past date", "warn"], ["soon", "Due soon", "warm"], ["ok", "On schedule", "glow"], ["not_started", "Not logged", "faint"],
];

/** The jobs counted by status, worst first, statuses with none left out. */
export function upkeepTiles(jobs: UpkeepJob[] | undefined): { status: UpkeepStatus; n: number; word: string; tone: string }[] {
  const list = jobs ?? [];
  return ORDER.map(([status, word, tone]) => ({ status, word, tone, n: list.filter((j) => j.status === status).length }))
    .filter((t) => t.n > 0);
}

/** How much of the job's cycle is left, 0..1, for its ring: full right after "did it", empty when due. A past-date
 *  job reads 0; one never logged has no ring (null). */
export function cycleLeft(j: UpkeepJob): number | null {
  if (j.status === "not_started" || j.days_left == null || j.every_days <= 0) return null;
  return Math.max(0, Math.min(1, j.days_left / j.every_days));
}

/** The number in the ring: days left, or days over as a negative ("-3"), or "–" when never logged. */
export function ringDays(j: UpkeepJob): string {
  if (j.status === "not_started" || j.days_left == null) return "–";
  return j.days_left > 99 ? `${Math.round(j.days_left / 30)}mo` : `${j.days_left}d`;
}
