// Health 2.0 (hud/research/health/patterns.md): turn the readiness sentence into a verdict and chips, the training
// list into week totals, a 14-day series into min/avg/max, and the sync footer into one status chip.

export type Tone = "good" | "warn" | "neutral";
export type ReasonChip = { label: string; arrow: "▲" | "▼" | ""; value: string; tone: Tone };

/** A one-word verdict from the readiness score bands (the same bands Basil's own label uses: 80 and 60). */
export function verdict(score: number | null | undefined): string {
  if (score == null) return "No data";
  return score >= 80 ? "Primed" : score >= 60 ? "Steady" : "Take it easy";
}

/** One of Basil's readiness reasons ("short sleep (5.2 h)", "resting HR +4 vs your week") as a chip. */
export function reasonChip(reason: string): ReasonChip {
  const r = reason.trim();
  let m = r.match(/^(good|short) sleep \(([\d.]+) h\)$/i);
  if (m) {
    const good = m[1].toLowerCase() === "good";
    return { label: "Sleep", arrow: good ? "▲" : "▼", value: `${m[2]} h`, tone: good ? "good" : "warn" };
  }
  m = r.match(/^resting HR ([+-]\d+) vs your week$/i);
  if (m) {
    const d = Number(m[1]);
    return { label: "Resting HR", arrow: d > 0 ? "▲" : d < 0 ? "▼" : "", value: `${Math.abs(d)} bpm`, tone: d > 0 ? "warn" : "good" };
  }
  m = r.match(/^HRV (below|above) your baseline$/i);
  if (m) {
    const up = m[1].toLowerCase() === "above";
    return { label: "HRV", arrow: up ? "▲" : "▼", value: "vs usual", tone: up ? "good" : "warn" };
  }
  if (/^low body battery$/i.test(r)) return { label: "Body battery", arrow: "▼", value: "low", tone: "warn" };
  return { label: r.charAt(0).toUpperCase() + r.slice(1), arrow: "", value: "", tone: "neutral" };
}

/** At most three chips: the warnings first, since they're what changes the day. */
export function reasonChips(reasons: string[] | undefined, max = 3): ReasonChip[] {
  const order: Record<Tone, number> = { warn: 0, good: 1, neutral: 2 };
  return (reasons ?? []).map(reasonChip).sort((a, b) => order[a.tone] - order[b.tone]).slice(0, max);
}

type Workout = { duration_min: number | null; avg_hr: number | null };

/** The week's training as three numbers: sessions, minutes, and the average HR across sessions that have one. */
export function weekTotals(ws: Workout[] | undefined): { sessions: number; minutes: number; avgHr: number | null } {
  const list = ws ?? [];
  const minutes = Math.round(list.reduce((s, w) => s + (w.duration_min ?? 0), 0));
  const hrs = list.map((w) => w.avg_hr).filter((v): v is number => v != null && v > 0);
  return { sessions: list.length, minutes, avgHr: hrs.length ? Math.round(hrs.reduce((a, b) => a + b, 0) / hrs.length) : null };
}

/** Lowest, average and highest of a series, skipping the days with no data; null with fewer than two days. */
export function seriesStats(values: (number | null)[]): { min: number; avg: number; max: number } | null {
  const n = values.filter((v): v is number => v != null && Number.isFinite(v));
  if (n.length < 2) return null;
  return { min: Math.min(...n), avg: n.reduce((a, b) => a + b, 0) / n.length, max: Math.max(...n) };
}

type Garmin = { at: number; ok: boolean; error?: string } | null | undefined;

/** The sync footer as one chip: "Garmin · synced 2h ago", amber when the last sync failed. */
export function garminChip(g: Garmin, ago: (ts: number) => string): { text: string; tone: Tone; detail: string } {
  if (!g) return { text: "Garmin · syncs every 4 h", tone: "neutral", detail: "" };
  if (g.ok) return { text: `Garmin · synced ${ago(g.at)}`, tone: "good", detail: "" };
  return { text: `Garmin · sync failed ${ago(g.at)}`, tone: "warn", detail: g.error ?? "" };
}
