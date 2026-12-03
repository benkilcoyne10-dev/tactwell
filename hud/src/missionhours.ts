// "Hours into missions" (BACKLOG §23): the card's numbers, apart from the component so tests can run them.

export type HoursSource = { kind: "calendar" | "focus"; title: string; minutes: number; date: string };
export type HoursRow = { id: string; name: string; minutes: number; planned_min: number; share: number | null;
  line: string; sources: HoursSource[] };
export type MissionHoursWeek = { week_of: string; calendar: boolean; missions: HoursRow[]; total_min: number;
  unassigned_min: number; say: string };

export function hm(min: number): string {
  const h = Math.floor(min / 60), m = Math.round(min % 60);
  if (!h) return `${m}m`;
  return m ? `${h}h ${String(m).padStart(2, "0")}` : `${h}h`;
}

/** Bar geometry: the plan is the track; invested fills it (capped at 100%); with no plan, the week's biggest
 *  mission sets the scale. */
export function bars(rows: HoursRow[]): { id: string; fill: number; over: boolean; label: string }[] {
  const scale = Math.max(1, ...rows.map((r) => Math.max(r.minutes, r.planned_min)));
  return rows.map((r) => {
    const base = r.planned_min || scale;
    return { id: r.id, fill: Math.min(1, r.minutes / base), over: !!r.planned_min && r.minutes > r.planned_min,
      label: r.planned_min ? `${hm(r.minutes)} of ${hm(r.planned_min)}` : hm(r.minutes) };
  });
}
