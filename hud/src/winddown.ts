// After the user's bedtime (9 PM, until 5 AM) Today's top card points at the next morning instead of at work.

/** The first timed event of the coming morning, or null when it's daytime or nothing is on. */
export function firstThing<E extends { start: string; all_day?: boolean }>(events: E[], now: Date): E | null {
  const h = now.getHours();
  if (h >= 5 && h < 21) return null;
  const end = new Date(now);
  end.setDate(end.getDate() + (h >= 21 ? 1 : 0));
  end.setHours(12, 0, 0, 0); // that morning, up to noon
  const next = events.filter((e) => !e.all_day && new Date(e.start) > now && new Date(e.start) <= end)
    .sort((a, b) => +new Date(a.start) - +new Date(b.start));
  return next[0] ?? null;
}
