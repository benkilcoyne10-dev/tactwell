// Signature moments (DESIGN.md "Motion 3.0"): the few events that earn the whole screen.
export const MOMENT_MS = 2800;
const KEY = "basil.moment.day";

/** May this screen show a moment at all? His phone and PC always; a room's wall only on a real yes that he is
 *  alone there, so a failed or unclear answer keeps it off. */
export function mayShowMoment(station: string, ask: (path: string) => Promise<{ alone?: unknown }>): Promise<boolean> {
  if (!station) return Promise.resolve(true);
  return ask(`/api/station/alone?room=${encodeURIComponent(station)}`).then((r) => r.alone === true, () => false);
}

/** True once a day for each kind: that moment gets the whole screen.
 * With storage blocked, it stays the small banner rather than repeat all day. */
export function takeMoment(today: string, store: Pick<Storage, "getItem" | "setItem">, kind = "milestone"): boolean {
  try {
    const key = kind === "milestone" ? KEY : `${KEY}.${kind}`;
    if (store.getItem(key) === today) return false;
    store.setItem(key, today);
    return true;
  } catch {
    return false;
  }
}

/** The hours a first look at the screen counts as the morning. */
export const isMorning = (hour: number): boolean => hour >= 5 && hour < 12;
