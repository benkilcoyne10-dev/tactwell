export type JournalEntry = { day: string; kind: string; text: string; source: string };
export type Journal = { entries: JournalEntry[]; note: string };

/** "2026-11-29" as the entry's date block. Noon keeps the day the same in every time zone. */
export function dateBlock(day: string): { dow: string; num: string; month: string } {
  const d = new Date(`${day}T12:00:00`);
  const part = (o: Intl.DateTimeFormatOptions) => d.toLocaleDateString("en-US", o);
  return { dow: part({ weekday: "short" }), num: String(d.getDate()), month: part({ month: "short" }) };
}
