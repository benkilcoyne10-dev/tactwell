// Bill checker: a medical bill beside the insurer's explanation of benefits, as /api/bill-check answers it.
// Every amount arrives as whole cents with its printed form beside it; the screen never does a sum of its own.
export type BillLine = {
  no: number; date: string; code: string; text: string; row: number;
  amount?: number; amount_shown?: string; qty?: number; unit_shown?: string;
  allowed_shown?: string; paid_shown?: string; owe_shown?: string;
};
export type TotalRow = { paper: "bill" | "eob"; column: string; read_shown: string; printed_shown: string; difference_shown: string; adds_up: boolean };
export type Flag = { id: string; kind: string; title: string; says: string; bill_lines: number[]; eob_lines: number[] };
export type PaperOut = { name: string; lines: BillLine[]; notes: string[]; header: { [k: string]: string } };
export type Result = {
  bill: PaperOut; eob: PaperOut | null; totals: TotalRow[]; adds_up: boolean; stopped: string;
  side_by_side: { bill: BillLine | null; eob: BillLine | null; note: string }[];
  flags: Flag[]; not_compared: string[]; letter: string; call_points: string[]; wording: string; wording_note?: string;
  nothing_found?: string; not_advice: string; sample?: { about: string };
};
export type PaperIn = { name: string; text?: string; data?: string };
export type BillPage = { on: boolean; reads?: string; cant?: string; keeps?: string; not_advice?: string };

export const MAX_FILE = 9_000_000; // each; both papers go in one request, which the app caps at 25 MB

/** "bill.pdf is too big" style refusal before anything is sent, or "". */
export function tooBig(size: number): string {
  return size > MAX_FILE ? "That file is over 9 MB, which is too big to read here." : "";
}

/** "line 3" or "lines 2 and 3", as the letter quotes them. */
export function linesLabel(nos: number[]): string {
  const n = [...new Set(nos)].sort((a, b) => a - b);
  if (n.length === 0) return "";
  if (n.length === 1) return `line ${n[0]}`;
  return `lines ${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
}

/** Where a flag rests, for the line under it: "Bill lines 2 and 3 · insurer's line 2". */
export function restsOn(f: Flag): string {
  const parts = [];
  if (f.bill_lines.length) parts.push(`Bill ${linesLabel(f.bill_lines)}`);
  if (f.eob_lines.length) parts.push(`insurer's ${linesLabel(f.eob_lines)}`);
  return parts.join(" · ");
}

/** The bill line numbers any flag rests on, so the side-by-side rows can be marked. */
export function flaggedBillLines(flags: Flag[]): Set<number> {
  return new Set(flags.flatMap((f) => f.bill_lines));
}

/** A paper is ready to send when it has typed text or a read file. */
export const hasPaper = (p: PaperIn | null): boolean => !!p && (!!p.data || !!p.text?.trim());

/** A file as base64, for the JSON body (no sum is done here: the server reads the file). */
export async function fileToPaper(file: File): Promise<PaperIn> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { name: file.name, data: btoa(bin) };
}
