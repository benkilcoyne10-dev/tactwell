// The assistant guide's rules, kept free of React so tests can check every limit (tests/guide.test.ts).

/** on: the character and its tips. tips: the character stays, no tips. off: no character. */
export type Mode = "on" | "tips" | "off";
export type GuideState = { mode: Mode; shown: number[]; streak: number; quiet: number };
export type Ctx = { now: number; opened: number; typed: number; busy: boolean; touring: boolean };

const MIN = 60_000, DAY = 86_400_000;
export const KEY = "tactwell.guide", TOUR_KEY = "tactwell.tour", TIP_MS = 12_000;

export function load(raw: string | null): GuideState {
  try { return { mode: "on", shown: [], streak: 0, quiet: 0, ...JSON.parse(raw ?? "{}") }; }
  catch { return { mode: "on", shown: [], streak: 0, quiet: 0 }; }
}

/** A tip may show: never in the first 2 minutes, only after a minute without typing, never while the chat box
 *  has focus or text or the mic listens, at most 1 a day and 3 a week, and not while quiet after 3 dismissals. */
export function canTip(s: GuideState, c: Ctx): boolean {
  const ago = (t: number) => c.now - t;
  return s.mode === "on" && !c.touring && !c.busy && c.now >= s.quiet && ago(c.opened) >= 2 * MIN && ago(c.typed) >= MIN
    && !s.shown.some((t) => ago(t) < DAY) && s.shown.filter((t) => ago(t) < 7 * DAY).length < 3;
}

export const showed = (s: GuideState, now: number): GuideState =>
  ({ ...s, shown: [...s.shown.filter((t) => now - t < 7 * DAY), now] });

/** byX: closed with the X (or Esc). 3 in a row: quiet for 14 days. A tip left to fade breaks the run. */
export function closed(s: GuideState, now: number, byX: boolean): GuideState {
  const streak = byX ? s.streak + 1 : 0;
  return streak >= 3 ? { ...s, streak: 0, quiet: now + 14 * DAY } : { ...s, streak };
}

/** The tour after the first run: each step opens its page ("Basil" is the Assistant page, which holds Settings). */
export const TOUR: { tab: string; say: string }[] = [
  { tab: "Today", say: "Hi, I'm {name}. Here's a quick look around, in six short steps." },
  { tab: "Today", say: "Today is your day at a glance: what's due and the week ahead." },
  { tab: "Fresh start", say: "Plan takes the day one step at a time." },
  { tab: "Home", say: "Home is your house. The demo house lets you try lights and locks. Unlocking always asks you first." },
  { tab: "Today", say: "Chat with me in the box below, or say “Hey {name}”." },
  { tab: "Basil", say: "To rename me or turn me off, open Settings here on the Assistant page." },
];

export const TIPS = [
  "Press Ctrl K to jump anywhere or run a command.",
  "Hold Space to talk instead of typing.",
  "On the Home page, Goodnight locks up and sets the house for the night in one press.",
  "Rewind on Today looks back at any day.",
];
