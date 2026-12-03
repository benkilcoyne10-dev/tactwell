/** Basil's voice in the HUD: every greeting, status line and empty state in one place, so the
 * character reads the same as he talks (dry, brief, warm, never naggy). `wit` is the user's setting
 * from Basil → Us: "off" is plain, "light" (default) allows a small aside, "full" lets him be himself. */
import { useData } from "./components/useData";

import type { Wit } from "./empty";
export type { Wit } from "./empty";

/** The user's wit setting (shared fetch, refreshed when bus events arrive). */
export function useWit(version: number): Wit {
  const { data } = useData<{ wit: Wit }>("/api/persona", version);
  return data?.wit ?? "light";
}
export type OrbStatus = "idle" | "listening" | "thinking" | "speaking" | "offline";

const pick = <T,>(wit: Wit, plain: T, light: T, full: T): T => (wit === "off" ? plain : wit === "full" ? full : light);

export function greeting(hour: number, wit: Wit = "light"): string {
  if (hour < 5) return pick(wit, "Good evening", "Still up", "Still up. Bold");
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function status(state: OrbStatus, wit: Wit = "light"): string {
  switch (state) {
    case "idle": return pick(wit, "Ready", "Ready", "At your service");
    case "listening": return "Listening…";
    case "thinking": return pick(wit, "Thinking…", "Working on it…", "Doing the legwork…");
    case "speaking": return "Speaking";
    case "offline": return pick(wit, "Reconnecting…", "Reconnecting…", "Reconnecting. Don't go anywhere.");
  }
}

// Empty states live in empty.ts (pure, so the node tests can import it); re-exported here.
export { EMPTY } from "./empty";

export const WIT_HELP: Record<Wit, string> = {
  off: "Plain and warm. No jokes.",
  light: "A dry aside now and then. Never when something's wrong.",
  full: "Dry humor and the running jokes, still once per conversation.",
};
