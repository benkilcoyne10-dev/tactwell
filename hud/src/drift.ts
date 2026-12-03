// A wall tablet drifts home: a station (or ?kiosk) left on any page other than Ambient goes back to Ambient
// after a few quiet minutes, so the wall never stays stuck on a sub-page. Quiet means no touch, no key, no
// voice (Basil listening, thinking or speaking) and no confirmation waiting for the user's yes.
// Pure and timer-injectable so it's tested with fake timers (tests/drift.test.ts).

export const DRIFT_DEFAULT_MIN = 3;

/** Minutes before this tablet drifts home, from `?drift=5` (0 turns it off), else the default. Clamped 1–60. */
export function driftMinutes(search: string): number {
  const raw = new URLSearchParams(search).get("drift");
  if (raw === null || raw.trim() === "") return DRIFT_DEFAULT_MIN;
  const n = Number(raw);
  if (!Number.isFinite(n)) return DRIFT_DEFAULT_MIN;
  if (n <= 0) return 0;
  return Math.min(60, Math.max(1, n));
}

export type DriftDeps = {
  idleMs: number;
  now: () => number;
  every: (fn: () => void, ms: number) => unknown;
  stop: (id: unknown) => void;
  /** true while something should hold the page: voice in progress or a confirmation open */
  busy: () => boolean;
  /** true when the tablet is already on Ambient (nothing to do) */
  home: () => boolean;
  goHome: () => void;
};

/** Starts watching; returns { poke, dispose }. Busy time counts as activity, so the clock restarts after it. */
export function startDrift(d: DriftDeps): { poke: () => void; dispose: () => void } {
  let last = d.now();
  const poke = () => { last = d.now(); };
  const id = d.every(() => {
    if (d.home()) { last = d.now(); return; } // the idle clock only runs while away from Ambient
    if (d.busy()) { last = d.now(); return; }
    if (d.now() - last >= d.idleMs) { d.goHome(); last = d.now(); }
  }, Math.min(5000, Math.max(250, d.idleMs / 12)));
  return { poke, dispose: () => d.stop(id) };
}
