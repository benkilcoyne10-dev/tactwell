/** Android Back on the phone (Tactwell phone round, Dec 2 2026): each view the user opens (a page, or the Assistant
 *  chat) becomes one history entry, so Back returns to the view and selection before it instead of leaving the app.
 *  Pure, so it is tested without React; App.tsx does the pushState and popstate wiring. */
export type View = { tab: string; chat: boolean };

/** The key the view rides under in history.state, beside whatever else the entry already carries. */
export const NAV_KEY = "tactwellView";

/** The view stored in a history entry, or null for an entry this app didn't write (Back then does what it always did). */
export function viewIn(state: unknown): View | null {
  if (!state || typeof state !== "object") return null;
  const v = (state as Record<string, unknown>)[NAV_KEY];
  if (!v || typeof v !== "object") return null;
  const { tab, chat } = v as Record<string, unknown>;
  return typeof tab === "string" && tab && typeof chat === "boolean" ? { tab, chat } : null;
}

export const sameView = (a: View | null | undefined, b: View | null | undefined): boolean =>
  !!a && !!b && a.tab === b.tab && a.chat === b.chat;

/** The entry's state with the view added, keeping anything else already on it. */
export function withView(state: unknown, view: View): Record<string, unknown> {
  const base = state && typeof state === "object" ? (state as Record<string, unknown>) : {};
  return { ...base, [NAV_KEY]: { tab: view.tab, chat: view.chat } };
}

/** What to do when the view changes: push a new entry, unless nothing changed or the change is Back arriving
 *  (`popped` is the view Back is restoring; reaching it consumes it). A wall station never pushes. */
export function navStep(prev: View, next: View, popped: View | null, station: boolean): "push" | "popped" | "none" {
  if (sameView(prev, next)) return "none";
  if (popped && sameView(popped, next)) return "popped";
  return station ? "none" : "push";
}
