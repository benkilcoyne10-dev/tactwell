/** Mission Control's pure logic: the ring's geometry, the pace-against-plan reading and the focal mission.
 *  The numbers all come from /api/missions (computed server-side from real data); this only shapes them. */

export type MissionStatus = "on_track" | "behind" | "at_risk" | "done" | "unknown";
export type Pace = {
  per_day?: number | null; need_per_day?: number | null; projected?: number | null; reach?: string | null;
  basis_days?: number; per_week?: number; line?: string;
} | null;
export type Move = { move: string; why: string; source: string } | null;
export type Mission = {
  id: string; name: string; outcome: string; why: string; unit: string; kind: "total" | "rate";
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

/** What the council card's corner says: "Sun Nov 29 · one model call, about $0.012". */
export function councilStamp(c: Pick<Council, "sunday" | "cost_line">): string {
  const [y, m, d] = c.sunday.split("-").map(Number);
  const day = new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }).replace(",", "");
  return `${day} · ${c.cost_line}`;
}

/** Status is never colour alone: each carries a word and a glyph, and the tone names a token class. */
export const STATUS_TONE: Record<MissionStatus, { word: string; glyph: string; tone: "glow" | "warn" | "bad" | "faint" }> = {
  on_track: { word: "On track", glyph: "✓", tone: "glow" },
  behind: { word: "Behind", glyph: "!", tone: "warn" },
  at_risk: { word: "At risk", glyph: "✕", tone: "bad" },
  done: { word: "Done", glyph: "✓", tone: "glow" },
  unknown: { word: "No data yet", glyph: "·", tone: "faint" },
};

/** The ring's stroke-dasharray for a progress share on a circle of radius r: [drawn, gap]. Clamped to 0..1, and a
 *  sliver stays visible above zero so 1 of 150 doesn't read as nothing. */
export function ringDash(progress: number | null, r: number): [number, number] {
  const c = 2 * Math.PI * r;
  if (progress == null || !(progress > 0)) return [0, c];
  const p = Math.min(1, progress);
  const drawn = Math.max(p * c, c * 0.015);
  return [round2(drawn), round2(c - drawn)];
}

function round2(n: number): number { return Math.round(n * 100) / 100; }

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

/** Pace against plan as two numbers: what the deadline needs and what's happening, plus whether it's enough.
 *  null when there's no real forecast yet (too early, or no target). */
export function paceVsPlan(m: Pick<Mission, "kind" | "pace" | "target" | "unit">):
  { need: string; actual: string; enough: boolean } | null {
  const p = m.pace;
  if (!p || !m.target) return null;
  if (m.kind === "rate") {
    if (p.per_week == null) return null;
    return { need: `${fmt(m.target)} a week`, actual: `${fmt(p.per_week)} a week lately`, enough: p.per_week >= m.target };
  }
  if (p.need_per_day == null) return null;
  const perDay = (n: number) => (n >= 1 || n === 0 ? `${fmt(Math.round(n * 10) / 10)} a day` : `${fmt(Math.round(n * 70) / 10)} a week`);
  if (p.per_day == null) return { need: perDay(p.need_per_day), actual: "too early to say", enough: false };
  return { need: perDay(p.need_per_day), actual: `${perDay(Math.max(0, p.per_day))} lately`, enough: p.per_day >= p.need_per_day };
}

const RANK: Record<MissionStatus, number> = { at_risk: 0, behind: 1, on_track: 2, unknown: 3, done: 4 };

/** The one mission that leads the deck: the worst rated one with a move, soonest deadline first; failing that,
 *  any mission with a move. Done missions never lead. */
export function focalMission(ms: Mission[]): Mission | null {
  const open = ms.filter((m) => m.status !== "done" && m.next_move);
  if (!open.length) return null;
  return [...open].sort((a, b) => RANK[a.status] - RANK[b.status] || (a.days_left ?? 9999) - (b.days_left ?? 9999))[0];
}

/** The tally as number tiles (HUD 2.0): one per status that has missions, worst first. */
export function tallyTiles(counts: Partial<Record<MissionStatus, number>>): { status: MissionStatus; n: number; word: string; tone: string }[] {
  const order: MissionStatus[] = ["at_risk", "behind", "on_track", "done", "unknown"];
  return order.filter((s) => counts[s]).map((s) => ({ status: s, n: counts[s] as number, word: STATUS_TONE[s].word, tone: STATUS_TONE[s].tone }));
}

/** Blockers the user hasn't already read on the card: one whose words already sit in the detail or the move's "why"
 *  (the school board's "the clerk's required range…" said three times) is left out. */
export function freshBlockers(m: Pick<Mission, "blockers" | "detail" | "next_move">): string[] {
  const seen = `${m.detail ?? ""} ${m.next_move?.why ?? ""}`.toLowerCase();
  return m.blockers.filter((b) => {
    const core = b.toLowerCase().replace(/\s*\([^)]*\)\s*/g, " ").trim();
    const paren = (b.match(/\(([^)]+)\)/)?.[1] ?? "").toLowerCase();
    return !(core && seen.includes(core)) && !(paren && seen.includes(paren));
  });
}

/** The deck's one-line headline: the tally in words, worst first, e.g. "1 at risk · 2 on track · 1 no data yet". */
export function tally(counts: Partial<Record<MissionStatus, number>>): string {
  const order: MissionStatus[] = ["at_risk", "behind", "on_track", "done", "unknown"];
  return order.filter((s) => counts[s]).map((s) => `${counts[s]} ${STATUS_TONE[s].word.toLowerCase()}`).join(" · ");
}
