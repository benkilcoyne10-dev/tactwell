// The design tokens for code that needs a color as a value (SVG strokes, alpha tints, inline styles).
// Mirrors the @theme block in index.css; tests/tokens.test.ts fails if the two drift apart.
// Components import from here instead of writing hex: this file and index.css are the only places a color is spelled.

export const T = {
  ink: "#101d1b",
  panel: "#191e27",
  raised: "#222936",
  edge: "#2a3140",
  text: "#eef1f2",
  dim: "#a8b2b8",
  faint: "#8e989f",
  glow: "#7e9fd9",
  warn: "#e8bd6a",
  bad: "#ef7d70",
  warm: "#f0d39a",
  sky: "#96c8ff",
  sleep: "#b9a6ff",
  rose: "#f59bb0",
  // Tactwell (Dec 2): the chat column, the selected fill, the ring's amber and the mark's sage vine
  chat: "#152522",
  selected: "#3d557f",
  amber: "#d7a769",
  sage: "#9db59a",
} as const;

/** A token with an alpha channel, for tints ("#7e9fd9" + 0.1 → "#7e9fd91a"). */
export function withAlpha(hex: string, alpha: number): string {
  const a = Math.round(Math.max(0, Math.min(1, alpha)) * 255);
  return hex.slice(0, 7) + a.toString(16).padStart(2, "0");
}

// Data series: one color per reading, from the palette (DESIGN.md: data colors belong to a reading, never chrome).
export const SERIES = {
  sleep: T.sleep,
  readiness: T.glow,
  hrv: T.glow,
  resting_hr: T.bad,
  body_battery: T.warm,
  steps: T.sky,
  stress: T.sky,
} as const;

/** A 0–100 score as a status color: good, middling, low, or quiet when there's no reading. */
export function scoreColor(score: number | null | undefined): string {
  if (score == null) return T.faint;
  return score >= 70 ? T.glow : score >= 45 ? T.warm : T.bad;
}

// Basil's mood colors (the Us page). Mood is data about Basil, so it may color his mood badge and timeline, and
// it stays on the palette: no extra oranges or pinks.
export const MOOD: Record<string, string> = {
  proud: T.glow, content: T.glow, calm: T.sky, focused: T.sky,
  excited: T.warm, warm: T.warm, "glad you're back": T.warm,
  concerned: T.warn, gentle: T.sleep, curious: T.sleep,
};

// Real bulb colors (the house map): what a light is actually set to, so these are readings, not decoration.
export const LIGHT: { key: string; css: string }[] = [
  { key: "warm", css: "#ffcf80" }, { key: "white", css: "#fff4e0" }, { key: "daylight", css: "#e8f2ff" },
  { key: "orange", css: "#ff9a4d" }, { key: "red", css: "#ff6b6b" }, { key: "green", css: T.glow },
  { key: "blue", css: "#7fb2ff" }, { key: "purple", css: "#c08bff" },
];

// The Mind map's topic colors: a categorical palette so the user can tell branches apart. Used as a tint and a
// hairline on a node, never a glow. Desaturated to sit on graphite.
export const TOPIC = ["#7dd3c0", "#e8c26a", "#a99bf0", "#7fb0ec", "#e59ac0", "#8fd49a", "#eba36f", "#6fc7d9", "#d79be6", "#9aa4b2"];
export const TOPIC_NEUTRAL = "#9aa4b2";

// The leaf in Basil's logo: the brand mark, the one place a gradient of greens is the point. `tile` is the top of the
// app icon's deep tile (HUD 2.0 "The mark"; scripts/make_icons.py draws the same icon for the phone).
export const LEAF = { deep: "#165c30", mid: "#34a052", light: "#8ad987", stem: "#4f8c4f", tile: "#12221b" } as const;

// The corner-radius scale (DESIGN.md "Radius"). The Tailwind classes on it; anything else is off-scale.
export const RADIUS_SCALE = ["rounded-xs", "rounded-md", "rounded-lg", "rounded-xl", "rounded-2xl", "rounded-3xl", "rounded-full", "rounded-none"] as const;
