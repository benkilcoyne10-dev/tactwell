/** Presence from the station tablet's front camera, worked out on the tablet itself.
 *
 * Each sample is a tiny grayscale frame (32x24, one byte per pixel). Motion is the share of pixels that changed
 * by more than a noise threshold since the last frame; the room's light level is the frame's mean brightness.
 * Only the previous frame is kept, in memory, to compare against: nothing is stored, drawn to an image or sent. */

export const FRAME_W = 32;
export const FRAME_H = 24;
export const EMPTY_AFTER_MS = 3 * 60_000; // no motion this long: the room is empty and the screen dims

/** RGBA pixels (from a canvas) to one gray byte per pixel. */
export function toGray(rgba: ArrayLike<number>): Uint8Array {
  const out = new Uint8Array(Math.floor(rgba.length / 4));
  for (let i = 0; i < out.length; i++) {
    out[i] = (rgba[i * 4] * 77 + rgba[i * 4 + 1] * 150 + rgba[i * 4 + 2] * 29) >> 8;
  }
  return out;
}

/** Share of pixels (0..1) that changed by more than `noise` between two gray frames; whole-frame brightness
 *  shifts (auto exposure, a lamp switched on) are subtracted first so they don't count as someone walking up. */
export function motionShare(prev: ArrayLike<number>, next: ArrayLike<number>, noise = 24): number {
  const n = Math.min(prev.length, next.length);
  if (!n) return 0;
  let shift = 0;
  for (let i = 0; i < n; i++) shift += next[i] - prev[i];
  shift /= n;
  let moved = 0;
  for (let i = 0; i < n; i++) if (Math.abs(next[i] - prev[i] - shift) > noise) moved++;
  return moved / n;
}

/** Mean brightness of a gray frame, 0 (dark) to 1 (bright). */
export function lightLevel(gray: ArrayLike<number>): number {
  if (!gray.length) return 0;
  let sum = 0;
  for (let i = 0; i < gray.length; i++) sum += gray[i];
  return sum / gray.length / 255;
}

/** Screen brightness for the room's light: dim in a dark room so it doesn't light it up, full in daylight. */
export function screenBrightness(light: number): number {
  const b = 0.35 + Math.max(0, Math.min(1, (light - 0.05) / 0.45)) * 0.65;
  return Math.round(b * 100) / 100;
}

export type Presence = { present: boolean; arrived: boolean };

/** Whether someone's in the room, and whether they just walked up (motion after the room was empty). */
export function presence(o: { moved: boolean; nowMs: number; lastMotionMs: number; emptyAfterMs?: number }): Presence {
  const wasEmpty = o.lastMotionMs <= 0 || o.nowMs - o.lastMotionMs > (o.emptyAfterMs ?? EMPTY_AFTER_MS);
  if (o.moved) return { present: true, arrived: wasEmpty };
  return { present: !wasEmpty, arrived: false };
}

/** The greeting when someone walks up: by the time of day, with the user's name. */
export function greeting(hour: number, name = "friend"): string {
  const part = hour < 5 ? "Evening" : hour < 12 ? "Morning" : hour < 17 ? "Afternoon" : "Evening";
  return `${part}, ${name}.`;
}
