/** "Basil, put the floorplan on the wall": what a station does with a throw (the server's wall.show event). */
export type WallThrow = { tab: string; until: number; minutes?: number; label?: string };

/** A usable throw, or null: needs a page and an end time still in the future (seconds since the epoch). */
export function wallThrow(detail: unknown, nowMs: number): WallThrow | null {
  if (!detail || typeof detail !== "object") return null;
  const d = detail as Record<string, unknown>;
  const tab = typeof d.tab === "string" ? d.tab : "";
  const until = Number(d.until);
  if (!tab || !Number.isFinite(until) || until * 1000 <= nowMs) return null;
  return { tab, until, minutes: Number(d.minutes) || undefined, label: typeof d.label === "string" ? d.label : undefined };
}

/** "Put the wall to sleep" / "wall to 40%": the server's wall.screen state, made safe for a station. */
export type WallScreen = { asleep: boolean; brightness: number };

export function wallScreen(detail: unknown): WallScreen | null {
  if (!detail || typeof detail !== "object") return null;
  const d = detail as Record<string, unknown>;
  const b = Number(d.brightness);
  return { asleep: d.asleep === true, brightness: Number.isFinite(b) ? Math.max(10, Math.min(100, Math.round(b))) : 100 };
}

/** How long until the station goes home (ms), never negative, capped at 30 minutes. */
export function wallRemainingMs(w: WallThrow, nowMs: number): number {
  return Math.max(0, Math.min(30 * 60_000, w.until * 1000 - nowMs));
}

const DECK_RANK = ["at_risk", "behind", "on_track", "unknown"];

/** The command deck's mission row: every open mission, the ones that need the user first; five fit one row. */
export function deckMissions<T extends { status: string }>(missions: T[] | undefined): T[] {
  return (missions ?? []).filter((m) => DECK_RANK.includes(m.status))
    .sort((a, b) => DECK_RANK.indexOf(a.status) - DECK_RANK.indexOf(b.status)).slice(0, 5);
}

type HeadsUp = { key: string; urgent?: boolean; tone?: string };

/** The wall's heads-up row (HUD 2.0): urgent first, then warnings, then the rest; at most `room` chips, the
 *  others counted in one "+n more" chip. Nothing urgent is ever folded away. */
export function wallChips<T extends HeadsUp>(items: T[] | undefined, room: number): { shown: T[]; more: number } {
  const rank = (x: HeadsUp) => (x.urgent ? 0 : x.tone === "warn" ? 1 : 2);
  const sorted = [...(items ?? [])].map((x, i) => ({ x, i })).sort((a, b) => rank(a.x) - rank(b.x) || a.i - b.i).map((p) => p.x);
  const keep = Math.max(room, sorted.filter((x) => x.urgent).length);
  return { shown: sorted.slice(0, keep), more: Math.max(0, sorted.length - keep) };
}
