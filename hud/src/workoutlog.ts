// Workouts logged by voice: what the Gym page shows for a held line and for the one just saved.
export type Draft = { id: number; text: string; kind: string; exercise: string; sets: number | null; reps: number | null; weight_lb: number | null };
export type Mark = { new: string[]; first: boolean; weight: number; e1rm: number; text: string };
export type Last = { text: string; record: Mark | null; rest_s: number; at: number };
export type Best = { exercise: string; weight: number; e1rm: number };
export type LogPage = { on: boolean; drafts?: Draft[]; last?: Last | null; records?: Best[] };

const lb = (n: number) => `${Number.isInteger(n) ? n : n.toFixed(1)} lb`;

/** "New best: 185 lb, estimated max 212 lb", or "" when the set beat nothing. */
export function bestLine(record: Mark | null | undefined): string {
  if (!record || !record.new.length) return "";
  const weight = record.new.includes("weight"), max = record.new.includes("e1rm");
  if (weight && max) return `New best: ${lb(record.weight)}, estimated max ${lb(Math.round(record.e1rm))}`;
  return weight ? `New best weight: ${lb(record.weight)}` : `New best estimated max: ${lb(Math.round(record.e1rm))}`;
}

/** "Rest 3:00" for the timer that started with the save. */
export function restLine(seconds: number): string {
  if (!(seconds > 0)) return "";
  return `Rest ${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, "0")}`;
}

/** What a tap on Save sends: only the numbers that were changed, and only real ones. */
export function changes(draft: Draft, edit: { exercise: string; sets: string; reps: string; weight: string }): { [k: string]: string | number } | null {
  const out: { [k: string]: string | number } = {};
  if (edit.exercise.trim() && edit.exercise.trim().toLowerCase() !== draft.exercise) out.exercise = edit.exercise.trim();
  for (const [key, field] of [["sets", "sets"], ["reps", "reps"], ["weight_lb", "weight"]] as const) {
    const raw = edit[field].trim();
    if (!raw) continue;
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) return null;
    if (n !== draft[key]) out[key] = n;
  }
  return out;
}
