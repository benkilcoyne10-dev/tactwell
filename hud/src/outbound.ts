// Systems → "Where Basil connects": the outbound map (basil/outbound.py, GET /api/outbound) as short rows.

export type Host = { host: string; first: number; last: number; count: number; modules: string[]; local: boolean };

/** The parts of Basil that called a host, in their short names ("basil.integrations.google" → "google"). */
export function callers(modules: string[]): string {
  const names = [...new Set(modules.map((m) => m.split(".").pop() || m))];
  return names.slice(0, 3).join(", ") + (names.length > 3 ? ` +${names.length - 3}` : "");
}

export function ago(seconds: number, now: number): string {
  const s = Math.max(0, now / 1000 - seconds);
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129_600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86_400)} days ago`;
}

/** Hosts for one side of the map; one first contacted in the last day is marked new. */
export function hostRows(hosts: Host[], local: boolean, now: number) {
  return hosts.filter((h) => h.local === local).sort((a, b) => b.last - a.last)
    .map((h) => ({ host: h.host, who: callers(h.modules ?? []), when: ago(h.last, now), count: h.count,
      fresh: now / 1000 - h.first < 86_400 }));
}
