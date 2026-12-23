// The training plan: what the server sends, and the short lines the card shows for it.
export type PlanRow = {
  exercise: string; sets: number; reps: number; range: string; weight: number | null; effort: number; rest: number; move: string; why: string;
  harder: string | null; done: string;
};
export type Session = { name: string; week: number; weeks: number; easy: boolean; light: string; rows: PlanRow[]; done: boolean; minutes: number };
export type PlanWeek = { week: number; easy: boolean; effort: number; sessions: { name: string; done: boolean; rows: { exercise: string; sets: number; reps: string; rest: string }[] }[] };
export type PlanPage = {
  on: boolean; old?: boolean; rule?: string; say?: string;
  plan?: null | { goal: string; person: string; days: number; careful: boolean; avoid: string[]; hold: string; over: boolean; say: string; weeks: PlanWeek[]; today: Session | null };
};

export const GOALS = [["general", "Stay fit"], ["strength", "Get stronger"], ["muscle", "Build muscle"], ["endurance", "Stamina"]] as const;
export const GEAR = [["d", "Dumbbells"], ["b", "Barbell"], ["m", "Machines"], ["r", "Bands"], ["u", "Pull-up bar"]] as const;

/** "3 × 8 at 40 lb", "3 × 8" without a weight, "3 × 8, you pick the weight" the first time. */
export function target(r: Pick<PlanRow, "sets" | "reps" | "weight">): string {
  const count = `${r.sets} × ${r.reps}`;
  return r.weight === null ? `${count}, you pick the weight` : r.weight ? `${count} at ${r.weight} lb` : count;
}

/** "Stop with 3 reps left, rest 1:30". */
export function effortLine(r: Pick<PlanRow, "effort" | "rest">): string {
  return `Stop with ${r.effort} rep${r.effort === 1 ? "" : "s"} left, rest ${Math.floor(r.rest / 60)}:${String(r.rest % 60).padStart(2, "0")}`;
}

/** The lift that is open: the one picked, else the first that isn't done. */
export function openLift(rows: PlanRow[], picked: string): string {
  return rows.some((r) => r.exercise === picked) ? picked : rows.find((r) => !r.done)?.exercise ?? "";
}
