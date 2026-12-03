// Pure helper for the Activity section (HUD 2.0): what's new always shows, the rest folds behind "More".

/** Unseen notices first (always shown), then the newest seen ones up to `limit` rows; the rest are counted. */
export function activityRows<T extends { seen: number }>(notes: T[], open: boolean, limit = 6): { shown: T[]; hidden: number } {
  const fresh = notes.filter((n) => !n.seen);
  const seen = notes.filter((n) => n.seen);
  if (open) return { shown: [...fresh, ...seen], hidden: 0 };
  const keep = Math.max(0, limit - fresh.length);
  return { shown: [...fresh, ...seen.slice(0, keep)], hidden: Math.max(0, seen.length - keep) };
}
