// The phone's talk button, as plain math: when a press is a hold, when a pause ends the sentence. No React here.
export const HOLD_MS = 350; // let go sooner than this and it was a tap: it keeps listening and stops at a pause
export const CANCEL_PX = 80; // slide this far off the button while holding and nothing is sent
export const PAUSE_MS = 1400; // this quiet after speech ends a tapped talk
export const GIVE_UP_MS = 8000; // nothing said: the mic closes
export const MAX_MS = 60_000;

export type Heard = { noise: number; talking: boolean; speechMs: number; quietMs: number; totalMs: number };
export const HEARD0: Heard = { noise: 0.004, talking: false, speechMs: 0, quietMs: 0, totalMs: 0 };

/** One slice of mic sound (`level` 0..1 loudness, `ms` long) folded in. The room's own hum sets the bar. */
export function hear(h: Heard, level: number, ms: number): Heard {
  const start = Math.max(0.018, h.noise * 3), stop = Math.max(0.01, h.noise * 1.8);
  const talking = level > (h.talking ? stop : start);
  return {
    noise: talking ? h.noise : h.noise * 0.95 + Math.min(level, 0.05) * 0.05,
    talking, speechMs: h.speechMs + (talking ? ms : 0), quietMs: talking ? 0 : h.quietMs + ms, totalMs: h.totalMs + ms,
  };
}

/** A tapped (not held) talk: send at the pause, close when nobody spoke. A held one only ends at the time limit. */
export function verdict(h: Heard, held: boolean): "send" | "close" | null {
  if (h.totalMs >= MAX_MS) return h.speechMs >= 250 ? "send" : "close";
  if (held) return null;
  if (h.speechMs >= 250) return h.quietMs >= PAUSE_MS ? "send" : null;
  return h.totalMs >= GIVE_UP_MS ? "close" : null;
}

/** The finger lifts. A quick tap, or a mic that gave no sound yet (first use: the phone was asking for
 *  permission, or holds sound back until the finger is up), keeps listening instead of sending silence. */
export const onRelease = (heldMs: number, gotSound: boolean): "send" | "keep" => (heldMs >= HOLD_MS && gotSound ? "send" : "keep");

export const slidOff = (dx: number, dy: number): boolean => Math.hypot(dx, dy) > CANCEL_PX;
