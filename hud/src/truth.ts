import { NAME } from "./brand.ts";
/** What a screen may claim: only what Basil actually reported. Pure, so it is tested without React. */
export type Said = { text: string; warn: boolean };

/** The toast after a protocol (lock up and friends): the server's own report, a warning when any step failed. */
export function protocolSaid(r: { text?: string; failed?: string[] } | null | undefined): Said {
  const failed = r?.failed ?? [];
  const text = r?.text || (failed.length ? `Couldn't do: ${failed.join(", ")}` : `${NAME} sent no report. Check the doors.`);
  return { text, warn: failed.length > 0 || !r?.text };
}

/** Said wherever the calendar read failed: an unread day is never shown as a free or empty one. */
export const CALENDAR_UNREAD = "Calendar didn't answer";

/** A temperature Basil really read, or a dash: a missing thermostat sends null or nothing at all. */
export const hasReading = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
export const degrees = (v: unknown): string => (hasReading(v) ? `${v.toFixed(0)}°` : "—");

/** The house a screen may offer controls for: none while it isn't connected. */
export const controllable = <H extends { connected?: boolean }>(house: H | null | undefined): H | null =>
  house && house.connected !== false ? house : null;

/** The one-degree steps offered from the thermostat's set point; none without a real set point. */
export const thermostatSteps = (target: unknown): { id: "warmer" | "cooler"; word: "up" | "down"; to: number }[] =>
  hasReading(target) ? [{ id: "warmer", word: "up", to: target + 1 }, { id: "cooler", word: "down", to: target - 1 }] : [];

type Turn = { ts: number; session: string; surface: string; role: "you" | "basil"; text: string };
type Shown = { role: "you" | "basil"; text: string; ts: number; session?: string; streaming?: boolean; qid?: string;
  where?: string; past?: boolean };

/** After a dropped link: add the turns this screen missed and replace half-written replies that finished while it
 * was away. An unfinished reply the thread doesn't have yet is left alone: it may still be arriving. */
export function catchUpThread<M extends Shown>(turns: Turn[], existing: M[], here = "chat"): (M | Shown)[] {
  const bare = (s: string) => s.replace(/ · by voice.*$/, "").trim();
  const settled = existing.filter((m) => !m.streaming && !m.qid);
  const since = (settled.length ? Math.max(...settled.map((m) => m.ts))
    : existing.length ? Math.min(...existing.map((m) => m.ts)) : -Infinity) - 60;
  // a message typed offline is stored by Basil when it gets there, so its words match whatever the time
  const seen = (t: Turn) => existing.some((m) => !m.streaming && m.role === t.role && bare(m.text) === t.text.trim()
    && (m.qid !== undefined || Math.abs(m.ts - t.ts) < 120));
  const missed: Shown[] = turns.filter((t) => t.ts >= since && t.text.trim() && !seen(t))
    .map((t) => ({ role: t.role, text: t.text, ts: t.ts, session: t.session,
      ...(t.surface && t.surface !== here ? { where: t.surface } : {}) }));
  const finished = (m: M) => !!m.streaming && missed.some((t) => t.role === m.role && t.ts >= m.ts - 60
    && (t.session ?? "console") === (m.session ?? "console") && t.text.trim().startsWith(m.text.trim()));
  if (!missed.length) return existing;
  return [...existing.filter((m) => !finished(m)), ...missed].sort((a, b) => a.ts - b.ts);
}

/** The change against his 7-day average, or nothing to say: no average, or today's still-growing total. */
export function weekChange(value: number | null, base: number | null | undefined, partial = false): number | null {
  return partial || value == null || base == null || base === 0 ? null : (value - base) / base;
}

/** Locks and the garage as read: null is a device that's offline or didn't answer, never locked or closed.
 * `available: false` is a garage that isn't set up. */
type Doors = { locks: Record<string, { name?: string; locked: boolean | null }>;
  garage: { open: boolean | null; available?: boolean } };

/** The doors Basil read as unlocked: an unread one is not among them. */
export const unlockedDoors = (house: Doors): Doors["locks"][string][] =>
  Object.values(house.locks).filter((l) => l.locked === false);

/** What's set up but couldn't be read. */
export function unreadDoors(house: Doors): string[] {
  const unread = Object.entries(house.locks).filter(([, l]) => l.locked !== true && l.locked !== false)
    .map(([k, l]) => l.name ?? k);
  const g = house.garage;
  if (g.available !== false && g.open !== true && g.open !== false) unread.push("garage");
  return unread;
}

/** "Secure" needs every lock and the garage to have said so: a house with none mapped has nothing to be secure
 * about, and a garage that isn't set up can't be called closed. */
export function houseSecure(house: Doors): boolean {
  const locks = Object.values(house.locks);
  return locks.length > 0 && locks.every((l) => l.locked === true) && house.garage.open === false
    && house.garage.available !== false;
}

/** The house's doors in a few words: what's open first, then what can't be read, then what's known to be shut. */
export function houseHeadline(house: Doors): Said {
  const open = unlockedDoors(house).length;
  if (open) return { text: `${open} door${open > 1 ? "s" : ""} unlocked`, warn: true };
  if (house.garage.open === true) return { text: "Garage open", warn: true };
  if (!Object.keys(house.locks).length) return { text: "No locks connected", warn: true };
  const unread = unreadDoors(house);
  if (unread.length) return { text: `Can't read ${unread.join(", ")}`, warn: true };
  return { text: houseSecure(house) ? "All secure" : "Doors locked", warn: false };
}

type Lights = { connected?: boolean; rooms?: Record<string, { light: { on: boolean } }> };

/** Which rooms are lit, or why that can't be known: an unread house is never "lights already off". */
export function litRooms(house: Lights | null | undefined): { rooms: string[]; unread: boolean } {
  const rooms = Object.entries(house?.rooms ?? {});
  if (house?.connected === false || !rooms.length) return { rooms: [], unread: true };
  return { rooms: rooms.filter(([, r]) => r.light.on).map(([k]) => k), unread: false };
}
