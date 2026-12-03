/** Garlic's sweep, shaped for the Security card: findings first (worst first), then info notes, then a count of
 *  the clear checks, and how stale the sweep is. Pure, so node:test can pin it. */
export type SecCheck = { id: string; name: string; status: string; detail: string; fix?: string; key: string };
export type SecStatus = { checked_at: string | null; summary: string; checks: SecCheck[]; findings: SecCheck[];
  new: SecCheck[]; resolved: SecCheck[]; deps_checked_at?: string | null };

const LEVEL: Record<string, number> = { ok: 0, info: 1, unknown: 1, warn: 2, bad: 3 };

export function securityView(s: SecStatus, nowMs: number) {
  const fresh = new Set(s.new.map((f) => f.key));
  const findings = [...s.findings].sort((a, b) => (LEVEL[b.status] ?? 0) - (LEVEL[a.status] ?? 0))
    .map((f) => ({ ...f, isNew: fresh.has(f.key) }));
  const notes = s.checks.filter((c) => (LEVEL[c.status] ?? 0) === 1);
  const clear = s.checks.filter((c) => c.status === "ok").length;
  const ageH = s.checked_at ? (nowMs - Date.parse(s.checked_at)) / 3_600_000 : null;
  // Garlic sweeps nightly; past 36 h means a night was missed, which is itself worth seeing
  const stale = ageH !== null && ageH > 36;
  // green only when something was checked and every check ran
  const unrun = !s.checks.length || s.checks.some((c) => c.status === "unknown");
  const tone = findings.some((f) => f.status === "bad") ? "bad" : findings.length ? "warn" : unrun ? "unknown" : "ok";
  return { findings, notes, clear, total: s.checks.length, resolved: s.resolved, ageH, stale, tone };
}
