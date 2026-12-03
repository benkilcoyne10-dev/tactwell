// Offline queue for chat: when the phone can't reach Basil (Tailscale off, PC asleep), what the user types waits
// here and goes out, in order, the moment the link is back. Anything older than HOLD_AFTER_MS isn't sent on
// its own ("lights off" three hours late is wrong): it's held for one tap, Send or Discard.

import { PUBLIC_NAME } from "./brand.ts";

export type Outboxed = { id: string; text: string; ts: number };

export const OUTBOX_KEY = "basil.outbox";
export const HOLD_AFTER_MS = 2 * 60 * 60 * 1000;
const MAX_ITEMS = 30;

export function enqueue(box: Outboxed[], text: string, now: number, id?: string): Outboxed[] {
  const clean = text.trim();
  if (!clean) return box;
  const item = { id: id ?? `q${now.toString(36)}${Math.random().toString(36).slice(2, 6)}`, text: clean, ts: now };
  return [...box, item].slice(-MAX_ITEMS);
}

/** What to send now (oldest first) and what to hold for the user's tap. */
export function split(box: Outboxed[], now: number): { send: Outboxed[]; held: Outboxed[] } {
  const send: Outboxed[] = [];
  const held: Outboxed[] = [];
  for (const item of [...box].sort((a, b) => a.ts - b.ts)) (now - item.ts > HOLD_AFTER_MS ? held : send).push(item);
  return { send, held };
}

/** At most once from this screen (Tactwell phone round): a message already on its way over plain HTTP isn't also
 *  written to the socket when the link comes back. The server's id check stays the backstop. */
export function notInFlight(items: Outboxed[], inflight: ReadonlySet<string>): Outboxed[] {
  return inflight.size ? items.filter((i) => !inflight.has(i.id)) : items;
}

export function without(box: Outboxed[], ids: string[]): Outboxed[] {
  const drop = new Set(ids);
  return box.filter((b) => !drop.has(b.id));
}

export function loadOutbox(): Outboxed[] {
  try {
    const raw = JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((r) => r && typeof r.text === "string" && typeof r.ts === "number" && typeof r.id === "string") : [];
  } catch {
    return [];
  }
}

export function saveOutbox(box: Outboxed[]): void {
  try {
    if (box.length) localStorage.setItem(OUTBOX_KEY, JSON.stringify(box));
    else localStorage.removeItem(OUTBOX_KEY);
  } catch {
    /* private window: the queue still lives for this tab */
  }
}

/** Why the phone can't reach Basil, as best this screen can tell: no internet here, or (most often) his laptop
 *  closed or asleep. "Is Tailscale on?" alone sent the user hunting in the wrong place. */
export function unreachableWhy(online: boolean, lastUpMs: number | null, nowMs: number): string {
  if (!online) return "This phone is offline";
  const since = lastUpMs ? new Date(lastUpMs) : null;
  const when = since
    ? ` since ${since.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}${nowMs - lastUpMs! > 20 * 3600 * 1000 ? ` ${since.toLocaleDateString([], { weekday: "short" })}` : ""}`
    : "";
  return `Can't reach the ${PUBLIC_NAME} laptop${when}: it's probably closed or asleep. If it's open and online, check that Tailscale is on in this phone`;
}

/** The banner line: what's waiting and why. */
export function outboxLine(connected: boolean, queued: number, held: number, why?: string): string {
  const parts: string[] = [];
  if (!connected) parts.push(why || `Can't reach ${PUBLIC_NAME} right now (is Tailscale on?)`);
  if (queued) parts.push(`${queued} message${queued === 1 ? "" : "s"} will send when it's back`);
  else if (!connected) parts.push("anything you send waits here");
  if (held) parts.push(`${held} older one${held === 1 ? "" : "s"} held for you`);
  return parts.join(" · ");
}
