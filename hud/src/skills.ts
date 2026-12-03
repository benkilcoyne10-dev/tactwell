// Pure helpers for the Skills section (HUD 2.0): skills waiting for the user's review first, readable names.

/** "va_combined_rating" → "VA combined rating"; "one_rep_max" → "One rep max". */
export function skillTitle(name: string): string {
  const words = name.split(/[_\s-]+/).filter(Boolean);
  return words.map((w, i) => (w.length <= 2 && i === 0 ? w.toUpperCase() : i === 0 ? w[0].toUpperCase() + w.slice(1) : w)).join(" ");
}

/** Waiting for review first, then anything blocked, then the approved ones; original order within each. */
export function skillOrder<T extends { status: string }>(skills: T[]): T[] {
  const rank = (s: string) => (s === "pending" ? 0 : s === "approved" ? 2 : 1);
  return skills.map((s, i) => [s, i] as const).sort((a, b) => rank(a[0].status) - rank(b[0].status) || a[1] - b[1]).map(([s]) => s);
}
