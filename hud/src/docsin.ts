// Documents in: a dropped file's draft, as the review queue shows it.
export type DocDraft = { id: number; name: string; date: string; amount: string; sender: string; task: string; note: string; mind: string };
export type DocsPage = { on: boolean; drafts?: DocDraft[]; reads?: string; cant?: string; where?: string };
export type Fields = { date: string; amount: string; sender: string; task: string };

export const fieldsOf = (d: DocDraft): Fields => ({ date: d.date, amount: d.amount, sender: d.sender, task: d.task });

/** Why Approve is not ready yet, or "" when it is. A draft adds one task, so it needs one. */
export function approveProblem(f: Fields): string {
  if (!f.task.trim()) return "Write the task first.";
  if (f.date && !/^\d{4}-\d{2}-\d{2}$/.test(f.date)) return "The date needs to be a day, like 2027-01-15.";
  return "";
}

/** Who read it, for the line under a draft. */
export function readBy(d: DocDraft): string {
  if (d.mind === "local") return "Read on this PC";
  if (d.mind === "claude") return "Read by Claude";
  return "Not read";
}

/** "bill.pdf is 31 MB" style refusal before anything is sent, or "". */
export function tooBig(size: number): string {
  return size > 25 * 1024 * 1024 ? "That file is over 25 MB, which is too big to read here." : "";
}
