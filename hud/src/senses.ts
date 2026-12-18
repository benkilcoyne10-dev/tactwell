/** The Noticed card's words (SENSES.md). */
export type Dry = { ran: number; days: number; note: string; rows: { at: number; why: string }[] };
export type Offer = { says: string; ask: string; hits: number; chances: number; private: boolean; marks: [string, boolean][]; dry: Dry; taken?: boolean };
export type Undone = { id: string; text: string; undone: number; of: number; adjust: string };
export type SensesPage = {
  on: boolean; demo: boolean; keeps: string; keep_days: number; events: number; days: number; days_left: number;
  offer: Offer | null; undone: Undone[]; rules: { id: string; text: string; on: boolean }[];
};

const times = (n: number) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);

export const dryLine = (d: Dry) =>
  d.ran ? `Tried on the last ${d.days} days: it would have run ${times(d.ran)}.` : `Tried on the last ${d.days} days: it would not have run.`;

export const undoneLine = (u: Undone) => `You put this back ${times(u.undone)} of the last ${u.of}.`;

/** What the card says while there is nothing to offer. */
export function waiting(p: SensesPage): string {
  if (p.offer || p.undone.length) return "";
  if (p.days_left) return `Nothing yet. About ${p.days_left} more day${p.days_left === 1 ? "" : "s"} before it can be sure of anything.`;
  return "Nothing it is sure enough of this week.";
}

export const keptLine = (p: SensesPage) =>
  p.events ? `${p.events.toLocaleString("en-US")} change${p.events === 1 ? "" : "s"} kept, at most ${p.keep_days} days back.` : "Nothing kept.";
