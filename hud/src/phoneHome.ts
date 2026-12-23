// The phone's home screen picks ONE next step from what Today already knows. Pure, so node's tests can load it.
import type { TodayFeed } from "./components/Today";
import { eventTitle } from "./lib.ts";

const MIN = 60_000, HOUR = 60 * MIN;
export const SNOOZE_KEY = "basil.notnow";

export type Step = {
  key: string; icon: string; hue: string; label: string; title: string; detail: string;
  /** one tap finishes it: a call to the PC, or (no `post`) only put away on this phone */
  done?: { label: string; post?: string; body?: Record<string, unknown> };
  open?: { label: string; tab?: string; href?: string };
  /** how long "Not now" puts it away; none: nothing to put away */
  later?: number;
};
export type Snoozed = Record<string, number>;

const clock = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const inMin = (ms: number) => { const m = Math.round(ms / MIN); return m <= 0 ? "now" : `in ${m} min`; };

/** What could be next, most pressing first: an event about to start, an answer someone waits for, a reminder within
 *  the hour, a one-tap move, the plan's step, then the next event as plain news. */
export function steps(feed: TodayFeed, now: number): Step[] {
  const out: Step[] = [];
  const events = feed.calendar.provider === "fixture" ? [] : feed.calendar.events
    .filter((e) => !e.all_day).map((e) => ({ ...e, at: Date.parse(e.start), key: `ev:${e.id}:${e.start}` }))
    .filter((e) => e.at > now - 5 * MIN).sort((a, b) => a.at - b.at);
  const soon = events.find((e) => e.at - now <= 45 * MIN);
  if (soon) out.push({ key: soon.key, icon: "calendar", hue: "sky", label: soon.at <= now ? "Starting now" : `Starts ${inMin(soon.at - now)}`,
    title: eventTitle(soon.title), detail: [clock(soon.at), soon.location].filter(Boolean).join(" · "), done: { label: "Got it" } });
  const ask = feed.tasks_waiting?.[0];
  if (ask) out.push({ key: `ask:${ask.id}`, icon: "tasks", hue: "amber", label: "Waiting on you", title: ask.question || ask.title,
    detail: ask.question && ask.title !== ask.question ? ask.title : "", open: { label: "Answer", tab: "Tasks" }, later: HOUR });
  const due = (feed.reminders ?? []).map((r) => ({ ...r, at: Date.parse(r.due) }))
    .filter((r) => r.at - now <= HOUR && r.at > now - 6 * HOUR).sort((a, b) => a.at - b.at)[0];
  if (due) out.push({ key: `rem:${due.id}:${due.due}`, icon: "bell", hue: "violet", label: due.at <= now ? `Reminder from ${clock(due.at)}` : `Reminder ${inMin(due.at - now)}`,
    title: due.text, detail: "", done: { label: "Got it" } });
  const tap = feed.suggest?.find((s) => s.action);
  if (tap?.action) out.push({ key: `tap:${tap.key}`, icon: tap.icon, hue: "basil", label: "One tap", title: tap.text, detail: tap.detail,
    done: { label: "Log it", ...tap.action }, later: HOUR });
  const move = feed.fresh?.next;
  if (move) out.push({ key: `plan:${move.key}`, icon: "walk", hue: "basil", label: `Next on your plan${move.minutes ? ` · about ${move.minutes} min` : ""}`,
    title: move.title, detail: move.first_action, done: { label: "Done", post: `/api/fresh-start/${move.key}`, body: { status: "done" } },
    open: move.link ? { label: "Open link", href: move.link } : undefined, later: 4 * HOUR });
  const next = events.find((e) => e.at - now > 45 * MIN && new Date(e.at).toDateString() === new Date(now).toDateString());
  if (next) out.push({ key: next.key, icon: "calendar", hue: "sky", label: "Next today", title: eventTitle(next.title),
    detail: [clock(next.at), next.location].filter(Boolean).join(" · ") });
  return out;
}

export function nextStep(feed: TodayFeed | null, now: number, snoozed: Snoozed): Step | null {
  return feed ? steps(feed, now).find((s) => !(snoozed[s.key] > now)) ?? null : null;
}

/** Put one away until `until`; whatever has run out is dropped, so the list never grows. */
export function snooze(all: Snoozed, key: string, until: number, now: number): Snoozed {
  return { ...Object.fromEntries(Object.entries(all).filter(([, t]) => t > now)), [key]: until };
}
export function loadSnoozed(): Snoozed {
  try { const v = JSON.parse(localStorage.getItem(SNOOZE_KEY) ?? "{}"); return v && typeof v === "object" ? v : {}; } catch { return {}; }
}
export function saveSnoozed(s: Snoozed): void {
  try { localStorage.setItem(SNOOZE_KEY, JSON.stringify(s)); } catch { /* private window: it comes back on the next open */ }
}
