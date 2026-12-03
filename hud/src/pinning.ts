/** Pure helpers for Pin to Today (no imports, so the node tests load this file as it is). */

const says = (l: string) => /[a-z]/.test(l) && l.split(" ").length >= 3 && l !== l.toUpperCase();

/** A card's visible text as a pin: the first line that says something (not an eyebrow like "NEXT STEP" or a
 *  count like "11/30 · 37%") as the title, the next such line under it. A chip is its one line. */
export function pinText(raw: string): { text: string; sub: string } {
  const lines = String(raw ?? "").split(/\n+/).map((l) => l.replace(/\s+/g, " ").trim()).filter((l) => l.length > 1);
  if (!lines.length) return { text: "", sub: "" };
  const i = Math.max(0, lines.findIndex(says));
  const sub = lines.slice(i + 1).find(says) ?? "";
  return { text: lines[i].slice(0, 200), sub: sub.slice(0, 140) };
}

/** "until tomorrow morning" for a pin that lapses at `until`, read at `now`. */
export function untilWords(until: string, now: Date): string {
  const t = new Date(until);
  if (isNaN(+t)) return "until tomorrow morning";
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((day(t) - day(now)) / 86400000);
  if (days <= 0) return "until this morning";
  if (days === 1) return "until tomorrow morning";
  return `until ${t.toLocaleDateString("en-US", { weekday: "long" })} morning`;
}
