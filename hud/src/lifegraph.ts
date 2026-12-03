// Basil → Links: the life graph (basil/cos/lifegraph.py, GET /api/lifegraph) as one tree, a branch per kind.

export type Node = { id: string; kind: string; label: string; why?: string; via?: string };
export type View = { subject: string; center: Node | null; linked: { kind: string; count: number; items: Node[] }[];
  second: Node[]; second_count?: number; found: number; which?: { label: string; kind: string }[] };
export type Overview = { nodes: number; links: number; starts: { label: string; kind: string; links: number }[] };

// Identity colors (data marks only): sky for people, violet for missions, lamplight for what's open, rose for decisions.
const KIND: Record<string, [string, string]> = {
  person: ["People", "sky"], client: ["Clients", "sky"], contact: ["Contacts", "sky"],
  mission: ["Missions", "sleep"], project: ["Projects", "sleep"], place: ["Rooms", "warm"], loop: ["Open loops", "warm"], decision: ["Decisions", "rose"],
};

export const kindName = (kind: string) => KIND[kind]?.[0] ?? kind;
export const kindColor = (kind: string) => `var(--color-${KIND[kind]?.[1] ?? "faint"})`;

/** One branch per kind, with how many the graph holds beyond the ones sent. */
export function branches(view: View) {
  return view.linked.map((g) => ({ kind: g.kind, name: kindName(g.kind), color: kindColor(g.kind), count: g.count,
    items: g.items, more: Math.max(0, g.count - g.items.length) }));
}
