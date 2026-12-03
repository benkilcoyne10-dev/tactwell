import { NAME } from "./brand.ts";
// The doorstep signature counter: taps are kept on the phone first (a tap never waits for the network) and sent to
// the signature tracker after. Each walk session carries its running total and a revision, so sending it twice
// counts once (basil/cos/candidacy.py walk()). Pure logic here; the screen is components/WalkScreen.tsx.

export type Session = { id: string; date: string; hour: number; where: string; count: number; rev: number; synced: number; at: number; error?: string };
export type Sheet = { date: string; count: number; where: string; walk?: string };
export type Snapshot = { sheets: Sheet[]; target: number | null; required_min: number | null; required_max: number | null;
  collect_from: string; collect_by: string; due: string };
export type Walk = { sessions: Session[]; kit: Snapshot | null; where: string; undo: { id: string; delta: number }[]; light: boolean };

export const WALK_KEY = "basil.walk";
/** A pause this long (or a new day or place) starts a new sheet in the tracker. */
export const SESSION_GAP_MS = 3 * 3_600_000;
export const SHEET_MAX = 500;

export const emptyWalk = (): Walk => ({ sessions: [], kit: null, where: "", undo: [], light: true });

export function localDay(now: Date): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

function dayBefore(day: string): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
}

/** The sheet a tap would add to right now, if there is one. */
export function active(w: Walk, now: Date): Session | undefined {
  const day = localDay(now), where = w.where.trim();
  return [...w.sessions].reverse().find((s) => s.date === day && s.where === where && !s.error && now.getTime() - s.at < SESSION_GAP_MS);
}

const bump = (s: Session, delta: number, now: number): Session =>
  ({ ...s, count: s.count + delta, rev: Math.max(now, s.rev + 1), at: now });

export function tap(w: Walk, delta: number, now: Date, id: string): Walk {
  if (delta < 1) return w;
  const ms = now.getTime();
  const open = active(w, now);
  const into = open && open.count + delta <= SHEET_MAX ? open
    : { id, date: localDay(now), hour: now.getHours(), where: w.where.trim(), count: 0, rev: 0, synced: 0, at: ms };
  const next = bump(into, delta, ms);
  const sessions = into === open ? w.sessions.map((s) => (s.id === next.id ? next : s)) : [...w.sessions, next];
  return { ...w, sessions, undo: [...w.undo, { id: next.id, delta }].slice(-50) };
}

/** Take back the last tap made on this phone (a +5 comes back off whole). */
export function undo(w: Walk, now: Date): Walk {
  const rest = [...w.undo];
  while (rest.length) {
    const last = rest.pop()!;
    const s = w.sessions.find((x) => x.id === last.id);
    if (!s || s.count < last.delta) continue; // its sheet is gone from this phone: try the tap before it
    const next = { ...bump(s, -last.delta, now.getTime()), error: undefined };
    return { ...w, sessions: w.sessions.map((x) => (x.id === s.id ? next : x)), undo: rest };
  }
  return { ...w, undo: [] };
}

/** The tracker as it will read once this phone has synced: Basil's sheets, with unsent walks laid over them. */
export function merged(w: Walk): Sheet[] {
  const unsent = w.sessions.filter((s) => s.rev > s.synced || s.error);
  const ids = new Set(unsent.map((s) => s.id));
  return [...(w.kit?.sheets ?? []).filter((s) => !s.walk || !ids.has(s.walk)),
    ...unsent.filter((s) => s.count > 0).map((s) => ({ date: s.date, count: s.count, where: s.where, walk: s.id }))];
}

export function totals(w: Walk, now: Date): { total: number; today: number; here: number } {
  const day = localDay(now);
  let total = 0, today = 0;
  for (const s of merged(w)) { total += s.count; if (s.date === day) today += s.count; }
  return { total, today, here: active(w, now)?.count ?? 0 };
}

export type Pace = { phase: "unknown" | "before" | "open" | "closed"; goal: number | null; days: number; perDay: number | null };

/** How many a day from here to reach the goal (the buffer, else the required minimum) by the last collecting day. */
export function pace(kit: Snapshot | null, total: number, now: Date): Pace {
  if (!kit) return { phase: "unknown", goal: null, days: 0, perDay: null };
  const day = localDay(now);
  const phase = now.getTime() >= Date.parse(kit.due) ? "closed" : day < kit.collect_from ? "before" : "open";
  const first = day < kit.collect_from ? kit.collect_from : day;
  const days = Math.max(0, Math.round((Date.parse(kit.collect_by) - Date.parse(first)) / 86_400_000) + 1);
  const goal = kit.target ?? kit.required_min;
  const perDay = goal !== null && total < goal && days > 0 && phase !== "closed" ? Math.ceil((goal - total) / days) : null;
  return { phase, goal, days, perDay };
}

const monthDay = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });

export function paceLine(p: Pace, kit: Snapshot | null, total: number): string {
  if (!kit) return `Connect to ${NAME} once to see the target and pace.`;
  if (p.phase === "closed") return "The filing deadline has passed.";
  if (p.goal === null) return "The target shows once the clerk's required number is logged.";
  if (total >= p.goal) {
    return kit.required_max !== null && total > kit.required_max
      ? `Over the maximum of ${kit.required_max}: file no more than that.`
      : `Past ${p.goal}: ready to check and file.`;
  }
  if (p.perDay === null) return `${p.goal - total} short of ${p.goal}. Jan 5, 5 PM is the deadline.`;
  const from = p.phase === "before" ? ` from ${monthDay(kit.collect_from)}` : "";
  return `${p.perDay} a day${from} reaches ${p.goal} by ${monthDay(kit.collect_by)}.`;
}

export const toSend = (w: Walk) => w.sessions.filter((s) => s.rev > s.synced && !s.error)
  .slice(0, 100).map(({ id, date, hour, where, count, rev }) => ({ id, date, hour, where, count, rev }));

/** Basil answered: what he saved is sent, what he refused keeps its reason, and his tracker replaces the cache.
 *  Taps made while the request was in the air stay unsent. */
export function applySync(w: Walk, sent: { id: string; rev: number }[], res: { saved: string[]; rejected: { id: string; error: string }[]; kit: Snapshot }, now: Date): Walk {
  const revs = new Map(sent.map((s) => [s.id, s.rev]));
  const saved = new Set(res.saved);
  const refused = new Map(res.rejected.map((r) => [r.id, r.error]));
  const sessions = w.sessions.map((s) => {
    const rev = revs.get(s.id);
    if (rev === undefined) return s;
    if (saved.has(s.id)) return { ...s, synced: Math.max(s.synced, rev) };
    return refused.has(s.id) && s.rev === rev ? { ...s, error: refused.get(s.id) } : s;
  });
  return prune({ ...w, sessions, kit: snapshot(res.kit) }, now);
}

/** Keep only what the tracker needs from Basil's kit. */
export function snapshot(k: Snapshot): Snapshot {
  return { sheets: (k.sheets ?? []).map(({ date, count, where, walk }) => ({ date, count, where, ...(walk ? { walk } : {}) })),
    target: k.target, required_min: k.required_min, required_max: k.required_max, collect_from: k.collect_from,
    collect_by: k.collect_by, due: k.due };
}

/** Sent sheets older than yesterday leave the phone: Basil has them. */
export function prune(w: Walk, now: Date): Walk {
  const keepFrom = dayBefore(localDay(now));
  const sessions = w.sessions.filter((s) => s.date >= keepFrom || s.rev > s.synced || s.error);
  if (sessions.length === w.sessions.length) return w;
  const ids = new Set(sessions.map((s) => s.id));
  return { ...w, sessions, undo: w.undo.filter((u) => ids.has(u.id)) };
}

/** Places used lately, newest first (the walks on this phone, then the tracker's sheets). */
export function places(w: Walk, limit = 4): string[] {
  const seen: string[] = [];
  const all = [...[...w.sessions].reverse(), ...[...(w.kit?.sheets ?? [])].sort((a, b) => b.date.localeCompare(a.date))];
  for (const s of all) if (s.where && !seen.includes(s.where)) seen.push(s.where);
  return seen.slice(0, limit);
}

export function parseWalk(raw: string | null): Walk {
  try {
    const v = JSON.parse(raw ?? "null") as Partial<Walk> | null;
    if (!v || typeof v !== "object") return emptyWalk();
    const sessions = Array.isArray(v.sessions) ? v.sessions.filter((s) => s && typeof s.id === "string" && Number.isFinite(s.count) && Number.isFinite(s.rev)) : [];
    return { sessions, kit: v.kit && Array.isArray(v.kit.sheets) ? v.kit : null, where: typeof v.where === "string" ? v.where : "",
      undo: Array.isArray(v.undo) ? v.undo : [], light: v.light !== false };
  } catch { return emptyWalk(); }
}

export function syncLine(unsent: number, online: boolean, failure: string): string {
  if (/401|unauthor|token/i.test(failure)) return `This phone isn't signed in to ${NAME}: open ${NAME} once, then come back.`;
  if (!unsent) return online && !failure ? `Saved to ${NAME}` : "No connection · counts are kept on this phone";
  const what = `${unsent} to sync`;
  return !online ? `${what} · no signal, kept on this phone` : failure ? `${what} · can't reach ${NAME}, kept on this phone` : `${what}…`;
}

/** How many signatures are waiting: the change on each unsent sheet against what Basil already has. */
export function unsentCount(w: Walk): number {
  const known = new Map((w.kit?.sheets ?? []).filter((s) => s.walk).map((s) => [s.walk!, s.count]));
  return w.sessions.filter((s) => s.rev > s.synced && !s.error).reduce((n, s) => n + Math.abs(s.count - (known.get(s.id) ?? 0)), 0);
}

/** What the offline copy needs: the start page Basil serves now, if it's the build that's running. */
export function shellAssets(html: string, entry: string, loaded: string[]): string[] | null {
  const named = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]);
  if (!named.includes(entry)) return null; // a newer build is out: keep the older, complete copy
  return [...new Set([...named, ...loaded.filter((p) => p.startsWith("/assets/"))])];
}
