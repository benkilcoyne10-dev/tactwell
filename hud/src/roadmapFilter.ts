/** Roadmap search and filters (pure, no imports: the node tests load it as is). */
export type RoadmapFilter = {
  q: string; status: "open" | "done" | "all"; starred: boolean; needsYou: boolean; section: number; when: string;
};
export type FilterItem = {
  name: string; desc: string; done: boolean; dropped: boolean; starred: boolean; when: string; needs_you?: boolean;
};

export const DEFAULT_FILTER: RoadmapFilter = { q: "", status: "all", starred: false, needsYou: false, section: 0, when: "" };

/** Is any filter on (so the page shows one flat list of matches instead of the sections)? */
export function filtering(f: RoadmapFilter): boolean {
  return !!f.q.trim() || f.status !== "all" || f.starred || f.needsYou || f.section !== 0 || !!f.when;
}

/** Does an item (in section `section`) pass the filter? Every search word must appear in its name or details. */
export function matches(item: FilterItem, section: number, f: RoadmapFilter): boolean {
  if (item.dropped && f.status !== "all") return false;
  if (f.status === "open" && item.done) return false;
  if (f.status === "done" && !item.done) return false;
  if (f.starred && !item.starred) return false;
  if (f.needsYou && !item.needs_you) return false;
  if (f.section && section !== f.section) return false;
  if (f.when && item.when !== f.when) return false;
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  const text = `${item.name} ${item.desc}`.toLowerCase();
  return words.every((w) => text.includes(w));
}

/** A saved filter, defensively: anything unreadable falls back to the default. */
export function readFilter(raw: string | null): RoadmapFilter {
  try {
    const v = JSON.parse(raw ?? "") as Partial<RoadmapFilter>;
    return {
      q: typeof v.q === "string" ? v.q.slice(0, 80) : "",
      status: v.status === "open" || v.status === "done" ? v.status : "all",
      // "needs you" lost its chip to the Waiting on you card, so a saved one never filters with nothing to turn it off
      starred: v.starred === true, needsYou: false,
      section: typeof v.section === "number" && v.section > 0 ? Math.floor(v.section) : 0,
      when: typeof v.when === "string" ? v.when.slice(0, 8) : "",
    };
  } catch {
    return { ...DEFAULT_FILTER };
  }
}
