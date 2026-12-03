// Pure helpers for the Systems section (HUD 2.0): one verdict up top, healthy parts folded away.

export type Subsystem = { name: string; ok: boolean; detail: string; error?: string };
export type Verdict = { word: string; line: string; tone: "glow" | "warn" | "bad"; ok: number; total: number };

/** The hero: how many parts are healthy and the one line that matters (what's down, or errors today). */
export function systemsVerdict(subsystems: Subsystem[] | undefined, errorsToday = 0): Verdict {
  const list = subsystems ?? [];
  const down = list.filter((s) => !s.ok);
  const ok = list.length - down.length;
  if (down.length) {
    const names = down.slice(0, 2).map((s) => s.name).join(" and ");
    const more = down.length > 2 ? ` +${down.length - 2}` : "";
    return { word: down.length === 1 ? "1 needs a look" : `${down.length} need a look`, line: `${names}${more}`, tone: down.length > 2 ? "bad" : "warn", ok, total: list.length };
  }
  if (errorsToday) {
    return { word: "Running", line: `${errorsToday} error${errorsToday === 1 ? "" : "s"} logged today`, tone: "warn", ok, total: list.length };
  }
  return { word: "All systems normal", line: list.length ? `${ok} of ${list.length} parts healthy` : "", tone: "glow", ok, total: list.length };
}

/** Parts in trouble first (always shown), then healthy ones, which fold behind "More" unless open. */
export function subsystemRows(subsystems: Subsystem[] | undefined, open: boolean): { shown: Subsystem[]; hidden: number } {
  const list = subsystems ?? [];
  const down = list.filter((s) => !s.ok);
  const up = list.filter((s) => s.ok);
  if (open) return { shown: [...down, ...up], hidden: 0 };
  const keep = Math.max(0, 4 - down.length);
  return { shown: [...down, ...up.slice(0, keep)], hidden: Math.max(0, up.length - keep) };
}
