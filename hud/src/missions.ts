/** Mission Control's pure logic: what the ring and the one line say, and the focal mission.
 *  The numbers all come from /api/missions (computed server-side from real data); this only shapes them. */

export type MissionStatus = "on_track" | "behind" | "at_risk" | "done" | "unknown";
export type Pace = {
  per_day?: number | null; need_per_day?: number | null; projected?: number | null; reach?: string | null;
  basis_days?: number; per_week?: number; line?: string;
} | null;
export type Move = { move: string; why: string; source: string } | null;
export type Mission = {
  id: string; name: string; outcome: string; why: string; unit: string; metric?: string; kind: "total" | "rate";
  value: number | null; target: number | null; progress: number | null; status: MissionStatus; status_label: string;
  days_left: number | null; deadline: string | null; source: string | null; detail: string; line: string;
  proposed: boolean; pace: Pace; trend: number[]; next_move: Move; blockers: string[]; target_by?: string;
  target_note?: string; team_line?: string; lift_targets?: LiftTarget[]; momentum?: Momentum | null;
  replay?: boolean;
};
/** The 7-day trend arrow (against the 7 days before); null when there's nothing to compare. */
export type Momentum = { dir: "up" | "down" | "flat"; chip: string; line: string };
/** A strength target on the Strength card (its short form already rides in `detail`). */
export type LiftTarget = {
  exercise: string; current: number | null; target: number; by: string;
  status: "on_track" | "behind" | "done" | "unknown"; per_week: number | null; need_per_week: number | null;
  projected: number | null; text: string; short: string;
};
export type MissionBoard = { missions: Mission[]; counts: Record<MissionStatus, number>; proposed: number; rated: number; today: string };

export type CouncilBlock = { id: string; mission: string; title: string; start: string; end: string; label: string; state: "proposed" | "accepted" | "declined" };
export type Council = {
  sunday: string; held_at: string; summary: string; by: "model" | "code"; cost_usd: number; cost_line: string;
  bets: { mission: string; name: string; move: string; why: string; state?: "accepted" | "skipped"; by?: "owner" }[];
  blocks: CouncilBlock[];
};

/** A bet's answer from the voice council, as a chip word ("taken", "yours", "skipped"); "" while undecided. */
export function betChip(b: Council["bets"][number]): string {
  if (b.state === "skipped") return "skipped";
  if (b.state === "accepted") return b.by ? "yours" : "taken";
  return "";
}

/** Status is never colour alone: each carries a word and a glyph, and the tone names a token class. */
export const STATUS_TONE: Record<MissionStatus, { word: string; glyph: string; tone: "glow" | "warn" | "bad" | "faint" }> = {
  on_track: { word: "On track", glyph: "✓", tone: "glow" },
  behind: { word: "Behind", glyph: "!", tone: "warn" },
  at_risk: { word: "At risk", glyph: "✕", tone: "bad" },
  done: { word: "Done", glyph: "✓", tone: "glow" },
  unknown: { word: "No data yet", glyph: "·", tone: "faint" },
};

/** "64%" in the ring, or the bare count when there's no target to be a share of. */
export function ringLabel(m: Pick<Mission, "progress" | "value">): string {
  if (m.progress != null) return `${Math.round(m.progress * 100)}%`;
  return m.value != null ? fmt(m.value) : "–";
}

export function fmt(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, "");
}

/** Days left, as the card's corner says it. */
export function daysLeftLabel(days: number | null): string {
  if (days == null) return "ongoing";
  if (days < 0) return `${-days} day${days === -1 ? "" : "s"} over`;
  if (days === 0) return "due today";
  return `${days} day${days === 1 ? "" : "s"} left`;
}

const RANK: Record<MissionStatus, number> = { at_risk: 0, behind: 1, on_track: 2, unknown: 3, done: 4 };

/** The one mission that leads the deck: the worst rated one with a move, soonest deadline first; failing that,
 *  any mission with a move. Done missions never lead. */
export function focalMission(ms: Mission[]): Mission | null {
  const open = ms.filter((m) => m.status !== "done" && m.next_move);
  if (!open.length) return null;
  return [...open].sort((a, b) => RANK[a.status] - RANK[b.status] || (a.days_left ?? 9999) - (b.days_left ?? 9999))[0];
}

/** Where a mission stands, in one line that can't argue with its own status: the count, then where the pace lands. */
export function missionLine(m: Pick<Mission, "kind" | "value" | "target" | "unit" | "pace" | "deadline">): string {
  if (m.value == null) return "nothing to measure yet";
  const count = `${fmt(m.value)}${m.target ? ` of ${fmt(m.target)}` : ""} ${m.unit}`;
  if (m.kind === "rate") return `${count.replace(/ a week$/, " this week")}${m.pace?.per_week != null ? `, ${fmt(m.pace.per_week)} a week over the last four` : ""}`;
  const heading = m.pace?.projected;
  if (heading == null || !m.target || heading >= m.target || !m.deadline) return count;
  const by = new Date(`${m.deadline}T12:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  return `${count}, heading for ${fmt(heading)} by ${by}`;
}
