/** The Hybrid look (DESIGN.md): when the spoken-to layer is up over the calm screen. */
import type { OrbMode } from "./lib";

/** How long he has to be quiet before the layer leaves, so the gap between two sentences doesn't blink it. */
export const SPOKEN_HOLD_MS = 900;

/** Up while he's heard or speaking. A voice turn in this room holds it up until its speaker is done (the desk
 *  mic never reaches the browser otherwise). "Thinking" alone only keeps it up once raised, so a typed message never raises it. Never over a waiting confirmation, and never in quiet hours (it would light the room). */
export function spokenOn(s: { state: OrbMode; was: boolean; voice?: boolean; quiet: boolean; pending: number }): boolean {
  if (s.quiet || s.pending > 0) return false;
  return s.state === "listening" || s.state === "speaking" || (s.state === "thinking" && s.was)
    || (!!s.voice && s.state !== "offline");
}

/** The rest layer has no rings: they show while he's doing something, or inside the spoken-to layer (`core`). */
export function ringsShown(state: string, core = false): boolean {
  return core || (state !== "idle" && state !== "offline");
}

/** The rest layer's one line (Today at rest is the clock and this): the first of these that exists. A door left
 *  unlocked, then the one thing in overwhelm mode, then the next event, then the lead fact of Basil's read. */
export function restLine(s: { alert?: string; one?: string; fact?: string;
  next?: { title: string; when: string; chip: string; live: boolean } | null }): { text: string; sub: string; warn: boolean } | null {
  if (s.alert) return { text: s.alert, sub: "", warn: true };
  if (s.one) return { text: s.one, sub: "The one thing", warn: false };
  if (s.next) return { text: s.next.title, sub: s.next.live ? `Now · ${s.next.chip}` : `${s.next.when} · ${s.next.chip}`, warn: false };
  return s.fact ? { text: s.fact.charAt(0).toUpperCase() + s.fact.slice(1), sub: "", warn: false } : null;
}

const CHARS_PER_S = 15; // about the speed of speech; the desk speaker doesn't report where it is

/** The sentence reached `elapsedS` seconds into a reply that plays outside this browser (the desk
 *  speaker sends no captions). Stays on the last one until the reply is over. */
export function sentenceAt(text: string, elapsedS: number): string {
  const parts = text.match(/[^.!?…]+(?:[.!?…]+(?=\s|$)["”’)]*|[.!?…](?=\S)|$)/g)?.reduce<string[]>((out, p) => {
    // "41.5" and "a.m." aren't ends: a piece that doesn't start after a space belongs to the one before
    if (out.length && !/^\s/.test(p)) out[out.length - 1] += p; else out.push(p);
    return out;
  }, []).map((p) => p.trim()).filter(Boolean) ?? [];
  let left = elapsedS * CHARS_PER_S;
  for (const p of parts) { if (left < p.length) return p; left -= p.length; }
  return parts.at(-1) ?? "";
}
