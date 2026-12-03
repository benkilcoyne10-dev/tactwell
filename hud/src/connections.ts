// Pure helpers for Connections → Tools (HUD 2.0): counts in tiles, tool names one tap away.

type ServerLite = { connected: boolean; write_tools: string[]; read_tools: string[] };
type ToolLite = { name: string; category: string };

export type Tile = { word: string; n: string; tone: "glow" | "warn" | "faint" };

/** Servers connected out of configured, tools Basil can call, and how many ask first. */
export function toolTiles(servers: ServerLite[] | null | undefined, tools: ToolLite[] | null | undefined): Tile[] {
  const s = servers ?? [];
  const up = s.filter((x) => x.connected).length;
  const asks = s.reduce((n, x) => n + x.write_tools.length, 0);
  return [
    { word: "Servers up", n: s.length ? `${up}/${s.length}` : "0", tone: s.length && up < s.length ? "warn" : "glow" },
    { word: "Tools", n: String((tools ?? []).length), tone: "faint" },
    { word: "Ask first", n: String(asks), tone: asks ? "warn" : "faint" },
  ];
}

/** Tool categories, biggest first, each with its tools sorted by name. */
export function categoryRows<T extends ToolLite>(tools: T[] | null | undefined): { category: string; tools: T[] }[] {
  const by = new Map<string, T[]>();
  for (const t of tools ?? []) {
    const k = t.category || "other";
    if (!by.has(k)) by.set(k, []);
    by.get(k)!.push(t);
  }
  return [...by.entries()]
    .map(([category, list]) => ({ category, tools: [...list].sort((a, b) => a.name.localeCompare(b.name)) }))
    .sort((a, b) => b.tools.length - a.tools.length || a.category.localeCompare(b.category));
}

/** One line for a server instead of its whole chip list: "12 read · 3 ask first". */
export function serverLine(s: ServerLite & { skipped_writes?: string[]; blocked_money?: string[] }): string {
  return [
    `${s.read_tools.length} read`,
    s.write_tools.length ? `${s.write_tools.length} ask first` : "",
    s.skipped_writes?.length ? `${s.skipped_writes.length} writes off` : "",
    s.blocked_money?.length ? `${s.blocked_money.length} money tools blocked` : "",
  ].filter(Boolean).join(" · ");
}
