// Tasks 2.0 (hud/research/tasks/patterns.md): the task counts and open loops as tiles, the loops in the order
// The user can act on them.

const TASK_ORDER: [string, string, string][] = [
  ["waiting_on_you", "Waiting on you", "warn"], ["blocked", "Blocked", "bad"], ["working", "Working", "glow"], ["done", "Done", "faint"],
];

/** Task counts as tiles, the ones that need the user first; empty states left out. */
export function taskTiles(counts: Record<string, number> | undefined): { key: string; n: number; word: string; tone: string }[] {
  const c = counts ?? {};
  return TASK_ORDER.filter(([k]) => (c[k] ?? 0) > 0).map(([key, word, tone]) => ({ key, n: c[key], word, tone }));
}

type LoopLike = { id: number; direction: string; due: string };

/** You owe / owed to you / follow-ups Basil has written. */
export function loopTiles(loops: LoopLike[] | null | undefined, drafts: number): { word: string; n: number; tone: string }[] {
  const ls = loops ?? [];
  const owe = ls.filter((l) => l.direction === "i_owe").length;
  return [
    { word: "You owe", n: owe, tone: owe ? "warn" : "faint" },
    { word: "Owed to you", n: ls.length - owe, tone: "faint" },
    { word: "Follow-ups", n: drafts, tone: drafts ? "glow" : "faint" },
  ];
}

/** What you owe first, then the ones with a follow-up ready (longest quiet first), then by due date, then the rest
 *  in their original order. */
export function sortLoops<T extends LoopLike>(loops: T[] | null | undefined, waited: Map<number, number>): T[] {
  const rank = (l: T) => (l.direction === "i_owe" ? 0 : waited.has(l.id) ? 1 : l.due ? 2 : 3);
  return (loops ?? []).map((l, i) => ({ l, i })).sort((a, b) =>
    rank(a.l) - rank(b.l)
    || (waited.get(b.l.id) ?? 0) - (waited.get(a.l.id) ?? 0)
    || (a.l.due || "9999").localeCompare(b.l.due || "9999")
    || a.i - b.i).map((x) => x.l);
}

const edits = new Map<number, string>();

/** The user's changes to a follow-up draft, per loop, kept while the page is open until he copies them. */
export const draftEdit = {
  text: (loop: number, written: string) => edits.get(loop) ?? written,
  keep: (loop: number, text: string) => void edits.set(loop, text),
  copied: (loop: number) => void edits.delete(loop),
};
