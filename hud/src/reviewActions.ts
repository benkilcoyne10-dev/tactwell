import { NAME } from "./brand.ts";
/** Small pure helpers behind taps that must not lose or erase anything. */

/** Copy first, in the tap itself, then carry on: a failed copy files nothing. */
export async function copyThen(text: string, write: (t: string) => Promise<void>, then: () => Promise<unknown>): Promise<void> {
  await write(text);
  await then();
}

/** What the user typed as a number, or null when it isn't one ("$20", "7,5", an empty box). */
export function numberFrom(raw: string): number | null {
  const n = Number(raw);
  return raw.trim() && Number.isFinite(n) ? n : null;
}

/** The question before "Forget everything about": the memories that use those words, matched as whole words the way
 *  the server does (memory/learning.py `mentions`). Matches by meaning are only known to the server, so say so. */
export function forgetAsk(what: string, contents: string[]): string {
  const term = what.trim();
  const safe = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const word = new RegExp(`(?<![\\p{L}\\p{N}_])${safe}(?![\\p{L}\\p{N}_])`, "iu");
  const hits = contents.filter((c) => word.test(c));
  const shown = hits.slice(0, 6).map((c) => `• ${c.length > 90 ? `${c.slice(0, 90)}…` : c}`);
  if (hits.length > shown.length) shown.push(`…and ${hits.length - shown.length} more`);
  const found = hits.length ? `These use those words:\n${shown.join("\n")}` : "No memory listed here uses those words.";
  return `Forget everything about "${term}"? This can't be undone.\n\n${found}\n\nMemories close in meaning and conversation summaries that mention it go too, and ${NAME} won't learn it again.`;
}

/** The signature tile's line. `per_day` is 0 once the collecting days are over, which is not "on pace". */
export function signaturePace(s: { collected: number; per_day: number; under: boolean }, goal: number): string {
  if (!s.under) return "Target met";
  return s.per_day ? `${s.per_day} a day to stay on pace` : `${goal - s.collected} short`;
}

/** The loaded day, only while it is the one picked. */
export function forDay<T extends { facts: { date: string } }>(out: T | null, date: string): T | null {
  return out && out.facts.date === date ? out : null;
}
