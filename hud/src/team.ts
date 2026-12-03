// Pure helpers for the Team section (HUD 2.0): numbers in tiles, standing orders as short chips.

export type Standing = { task: string; at: string; days: string; kind?: string } | null;
type MemberLite = { working: unknown[]; jobs_done: number };
type WorkLite = { status: string; cost_usd: number; started_at: number; verdict?: { found: boolean } | null; response: string };

export type Tile = { word: string; n: string; tone: "glow" | "warm" | "faint" };

/** On staff, working now, jobs done, and finds waiting for your answer (only when there are some). */
export function teamTiles(staff: MemberLite[] | undefined, work: WorkLite[] | undefined): Tile[] {
  const s = staff ?? [];
  const w = work ?? [];
  const working = s.filter((m) => m.working.length).length;
  const done = s.reduce((n, m) => n + (m.jobs_done || 0), 0);
  const finds = w.filter((x) => x.verdict?.found && x.response === "").length;
  return [
    { word: "On staff", n: String(s.length), tone: "faint" as const },
    { word: "Working now", n: String(working), tone: working ? "glow" as const : "faint" as const },
    { word: "Jobs done", n: String(done), tone: "faint" as const },
    ...(finds ? [{ word: finds === 1 ? "Find for you" : "Finds for you", n: String(finds), tone: "warm" as const }] : []),
  ];
}

const clock = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  if (Number.isNaN(h)) return hhmm;
  const ap = h < 12 ? "AM" : "PM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return m ? `${h12}:${String(m).padStart(2, "0")} ${ap}` : `${h12} ${ap}`;
};

/** A standing order as one short chip: "Daily 7 AM", "Nightly 2 AM", "Hunting Mon,Thu 9 AM". */
export function standingChip(s: Standing): string {
  if (!s) return "";
  const when = s.kind === "hunt" ? `Hunting ${s.days}`
    : s.kind === "watch" ? "Nightly"
    : s.days === "daily" ? "Daily" : s.days === "weekdays" ? "Weekdays" : "Weekends";
  return `${when} ${clock(s.at)}`;
}
