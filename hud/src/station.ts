/** The tablet station's plain rules (no React, no imports), pinned by tests/station.test.ts. */

type CalEvent = { title: string; start: string; end: string; all_day?: boolean };

/** The one thing the station's home shows from the calendar: `when` is the big time, `chip` the countdown. */
export type UpNext = { title: string; when: string; chip: string; live: boolean };

const fmt = (d: Date) => d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

/** The event on now, else the next timed one in the coming 36 hours, else today's first all-day one, else null.
 *  The title is raw: the screen runs it through eventTitle() so no street address reaches the wall. */
export function upNext(events: CalEvent[], nowMs: number): UpNext | null {
  const now = new Date(nowMs);
  const timed = events
    .filter((e) => !e.all_day && Date.parse(e.end) > nowMs && Date.parse(e.start) - nowMs < 36 * 3600_000)
    .sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  const e = timed[0];
  if (e) {
    const s = new Date(e.start);
    if (s.getTime() <= nowMs) return { title: e.title, when: "Now", chip: `until ${fmt(new Date(e.end))}`, live: true };
    const mins = Math.max(1, Math.round((s.getTime() - nowMs) / 60000));
    const tomorrow = new Date(nowMs + 86400_000);
    let chip: string;
    if (mins < 60) chip = `in ${mins} min`;
    else if (dayKey(s) === dayKey(now)) chip = `in ${Math.floor(mins / 60)} h${mins % 60 ? ` ${mins % 60} m` : ""}`;
    else if (dayKey(s) === dayKey(tomorrow)) chip = "Tomorrow";
    else chip = s.toLocaleDateString([], { weekday: "long" });
    return { title: e.title, when: fmt(s), chip, live: false };
  }
  // an all-day event covering now (the server sends local midnight with its offset, so no slack: that showed tomorrow's)
  const allDay = events.find((x) => x.all_day && Date.parse(x.start) <= nowMs && Date.parse(x.end) > nowMs);
  return allDay ? { title: allDay.title, when: "All day", chip: "Today", live: true } : null;
}

/** Inside the Basil Android app the page runs in a WebView ("; wv)"), and the app owns the microphone
 *  ("Hey Basil"), so the station never asks the page for it there. */
export function inAppStation(ua: string): boolean {
  return /Android/i.test(ua) && /;\s*wv\)/.test(ua);
}

/** Inside the phone app from mobile/android: a page like any browser's, plus listening with the screen off. */
export const inPhoneApp = (ua: string): boolean => /\bTactwellApp\//.test(ua);

/** The caption band: the sentence Basil is saying, else his last reply for a short while after, else nothing. */
export function captionLine(caption: string, last: { text: string; ts: number } | undefined, nowMs: number,
  holdMs = 45_000): string {
  if (caption) return caption;
  if (last && nowMs - last.ts * 1000 < holdMs) return last.text;
  return "";
}

/** A station panel closes itself after this long with nobody touching it, so the wall always drifts home. */
export const PANEL_IDLE_MS = 90_000;

/** The Basil app's bridge on its station page (app 1.4 and later): ask the app to listen now (the page's Talk),
 *  and read what it's doing ("Listening…", "Thinking…", "Speaking…"). Null in a browser or an older app. */
export type AppBridge = { talk(): void; status(): string };
export function appBridge(): AppBridge | null {
  const b = (globalThis as { BasilApp?: Partial<AppBridge> }).BasilApp;
  return b && typeof b.talk === "function" && typeof b.status === "function" ? (b as AppBridge) : null;
}
