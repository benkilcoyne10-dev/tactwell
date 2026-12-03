// Pure helpers for the KPIs section (HUD 2.0): one verdict up top, trouble first, short deltas, no paragraphs.

export type KpiStatus = "good" | "watch" | "off" | "none";
type Rated = { label: string; status: KpiStatus };
export type KpiVerdict = { word: string; line: string; tone: "glow" | "warn" | "bad"; on: number; rated: number };

/** The hero over every group: how many rated KPIs are on track and which ones aren't (worst first). */
export function kpiVerdict(groups: { kpis: Rated[] }[] | undefined): KpiVerdict {
  const all = (groups ?? []).flatMap((g) => g.kpis);
  const rated = all.filter((k) => k.status !== "none");
  const off = rated.filter((k) => k.status === "off");
  const behind = [...off, ...rated.filter((k) => k.status === "watch")];
  const on = rated.length - behind.length;
  if (!behind.length) return { word: rated.length ? "All on track" : "Nothing rated yet", line: rated.length ? `${on} of ${rated.length} on track` : "", tone: "glow", on, rated: rated.length };
  const names = behind.slice(0, 2).map((k) => k.label).join(" and ");
  const more = behind.length > 2 ? ` +${behind.length - 2}` : "";
  const word = off.length ? `${off.length} off track` : `${behind.length} worth a look`;
  return { word, line: names + more, tone: off.length > 2 ? "bad" : "warn", on, rated: rated.length };
}

const RANK: Record<KpiStatus, number> = { off: 0, watch: 1, good: 2, none: 3 };

/** Trouble first, then on track, then the ones with no rating; the original order within each. */
export function kpiOrder<T extends Rated>(kpis: T[]): T[] {
  return kpis.map((k, i) => [k, i] as const).sort((a, b) => RANK[a[0].status] - RANK[b[0].status] || a[1] - b[1]).map(([k]) => k);
}

/** "+2.0 h vs the week before" → "+2.0 h": the tile already says it's weekly. */
export const shortDelta = (text: string) => text.replace(/\s+vs\.? (the week before|last week|the previous week)$/i, "").trim();

/** A group's count for its heading: "3/5" of its rated KPIs on track, or "" when none are rated. */
export function groupCount(kpis: Rated[]): string {
  const rated = kpis.filter((k) => k.status !== "none");
  return rated.length ? `${rated.filter((k) => k.status === "good").length}/${rated.length}` : "";
}
