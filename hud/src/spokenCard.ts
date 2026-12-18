import type { Action, AnswerCard } from "./useBasil";

const WALL: AnswerCard["kind"][] = ["weather", "calendar", "packages", "house"];
const ROWS = 3; // the band above the dock is short

/** Weather has nothing personal in it; every other card waits until Basil knows the user is alone. */
export const isPersonal = (card: AnswerCard | undefined) => !!card && card.kind !== "weather";

/** The card behind the answer Basil is saying now, for the wall. ``alone`` must be a real yes for a personal card:
 *  unknown shows the caption only. Lists are cut short and forecast days left off so it never crowds the dock. */
export function spokenCard(speaking: boolean, last: { actions?: Action[]; ts: number } | undefined,
  nowMs: number, alone = false): Action[] {
  if (!speaking || !last || nowMs - last.ts * 1000 >= 45_000) return [];
  const a = [...(last.actions ?? [])].reverse().find((x) => x.card && WALL.includes(x.card.kind) && (alone || !isPersonal(x.card)));
  const c = a?.card;
  if (!a || !c) return [];
  if (c.kind === "weather") return [{ ...a, card: { ...c, days: [] } }];
  if (c.kind === "calendar")
    return [{ ...a, card: { ...c, events: c.events.slice(0, ROWS), more: c.more + Math.max(0, c.events.length - ROWS) } }];
  if (c.kind === "packages")
    return [{ ...a, card: { ...c, packages: c.packages.slice(0, ROWS), more: c.more + Math.max(0, c.packages.length - ROWS) } }];
  return [a];
}
