/** Pure helpers for the HUD's ambient touches: the mood-tinted orb, the daylight tint and the UI sounds' schedule.
 *  No imports, so the node tests load this file as it is. */
export type RGB = [number, number, number];
export type MoodLike = { feeling?: string; intensity?: number; color?: string } | null | undefined;

/** Basil's feelings as orb tints: proud green, excited amber, focused blue, concerned grey, gentle violet. */
export const ORB_MOOD: Record<string, RGB> = {
  proud: [134, 214, 176], content: [134, 214, 176],
  excited: [255, 205, 120], warm: [255, 179, 138], "glad you're back": [255, 179, 138],
  focused: [130, 185, 255], calm: [150, 200, 255],
  concerned: [160, 168, 176],
  gentle: [185, 166, 255], curious: [185, 166, 255],
};

export function hexRgb(hex?: string): RGB | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? "");
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export const ACCENT: RGB = [126, 159, 217]; // cobalt, the HUD's own accent (Tactwell, Dec 2; was basil green)
export const COOL: RGB = [118, 212, 216]; // morning
export const WARM: RGB = [200, 212, 138]; // evening lamplight
export const NIGHT_RED: RGB = [232, 104, 88]; // after 11 PM: easy on eyes that have adjusted to the dark

const minuteOf = (d: Date) => d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;

/** The accent for this moment: cool after sunrise, Basil's own green through the middle of the day, warming from
 *  90 minutes before sunset, deep red from 11 PM until an hour before sunrise, with gentle ramps between.
 *  Sunrise and sunset come from the weather feed; without them, 7:00 and 16:30. */
export function daylightTint(now: Date, sunrise?: Date | null, sunset?: Date | null): RGB {
  const sr = sunrise && !isNaN(+sunrise) ? minuteOf(sunrise) : 420;
  const ss = sunset && !isNaN(+sunset) ? minuteOf(sunset) : 990;
  const raw: [number, RGB][] = [[0, NIGHT_RED], [sr - 60, NIGHT_RED], [sr, COOL], [sr + 150, COOL], [sr + 240, ACCENT],
    [ss - 90, ACCENT], [ss, WARM], [21 * 60 + 30, WARM], [23 * 60, NIGHT_RED], [24 * 60, NIGHT_RED]];
  const frames: [number, RGB][] = []; // kept in order whatever the season does to sunrise and sunset
  for (const [m, c] of raw) frames.push([Math.min(24 * 60, Math.max(m, frames.length ? frames[frames.length - 1][0] : 0)), c]);
  const t = minuteOf(now);
  for (let i = 1; i < frames.length; i++) {
    const [m0, c0] = frames[i - 1];
    const [m1, c1] = frames[i];
    if (t <= m1) {
      const k = m1 === m0 ? 1 : (t - m0) / (m1 - m0);
      return c0.map((v, n) => Math.round(v + (c1[n] - v) * k)) as RGB;
    }
  }
  return NIGHT_RED;
}

export type Sky = "dawn" | "day" | "dusk" | "night";

/** Where the real sun is, for the wash at the top of the page: dawn from an hour before sunrise to 90 minutes after,
 *  day until an hour before sunset, dusk until an hour after it, night otherwise. Without sunrise and sunset from the
 *  weather feed, 7:00 and 16:30. */
export function skyPhase(now: Date, sunrise?: Date | null, sunset?: Date | null): Sky {
  const sr = sunrise && !isNaN(+sunrise) ? minuteOf(sunrise) : 420;
  const ss = sunset && !isNaN(+sunset) ? minuteOf(sunset) : 990;
  const t = minuteOf(now);
  if (t >= sr - 60 && t < sr + 90) return "dawn";
  if (t >= sr + 90 && t < ss - 60) return "day";
  if (t >= ss - 60 && t < ss + 60) return "dusk";
  return "night";
}

/** The deep companion colour (buttons, gradients), in the same proportion as basil green to its deep green. */
export function deepOf(c: RGB): RGB {
  return [Math.round(c[0] * 0.37), Math.round(c[1] * 0.545), Math.round(c[2] * 0.494)];
}

export const rgbHex = (c: RGB): string => "#" + c.map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("");

/** May a UI sound play right now? Never when this screen turned them off, never in quiet hours, and never on a
 *  wall display at night (9 PM to 7 AM), where a chime would carry through the house. */
export function soundAllowed(o: { on: boolean; quiet: boolean; wall: boolean; hour: number }): boolean {
  if (!o.on || o.quiet) return false;
  if (o.wall && (o.hour >= 21 || o.hour < 7)) return false;
  return true;
}

/** Which sound a batch of new toasts makes: one at most, the most important first. */
export function soundFor(tones: string[], local: boolean): "confirm" | "headsup" | "error" | null {
  if (local) { // The user's own taps: a chime when it worked, a low note when it didn't
    if (tones.some((t) => t === "warn" || t === "alert")) return "error";
    return tones.includes("done") ? "confirm" : null;
  }
  if (tones.some((t) => t === "alert" || t === "warn" || t === "info")) return "headsup";
  return tones.includes("done") ? "confirm" : null;
}

/** The idle halo, faintly tinted by how Basil feels: 20 to 45% of the way to the mood's colour, by its intensity.
 *  No mood, or one with no known colour, leaves the plain halo. */
export function moodTint(base: RGB, mood: MoodLike): RGB {
  if (!mood) return base;
  const target = (mood.feeling ? ORB_MOOD[mood.feeling] : undefined) ?? hexRgb(mood.color);
  if (!target) return base;
  const i = Math.max(0, Math.min(1, mood.intensity ?? 0.5));
  const k = 0.2 + 0.25 * i;
  return base.map((v, n) => Math.round(v + (target[n] - v) * k)) as RGB;
}
