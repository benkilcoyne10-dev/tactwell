/** Guest mode: which face a screen shows. Shared screens (the wall tablets, anything wider than a phone) get the
 * curtain; the user's phone keeps its pages and shows a chip. */
export const SHARED_MIN_WIDTH = 700;

export type GuestFace = "off" | "curtain" | "chip";

export function guestFace(on: boolean, station: string, width: number): GuestFace {
  if (!on) return "off";
  return station || width >= SHARED_MIN_WIDTH ? "curtain" : "chip";
}
