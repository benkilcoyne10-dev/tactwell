import { useEffect, useRef, useState } from "react";
import { sparkPath } from "../lib";
import { useData } from "./useData";
import { SERIES } from "../tokens";

type Series = (number | null)[];
export type SpendCap = { current: number; suggested: number; busiest: number; average: number; days: number;
  would_pause_days: number; note: string };
export type Trends = { days: string[]; sleep: Series; steps: Series; spend: Series; inbox: Series; spend_cap?: SpendCap | null;
  vitals?: { fresh: boolean; as_of: string | null; resting_hr: Series; body_battery: Series; stress: Series;
    latest: { resting_hr: number | null; body_battery: number | null; stress: number | null } | null } };

const VITALS = [
  { key: "resting_hr", label: "Resting HR", unit: "bpm", color: SERIES.resting_hr },
  { key: "body_battery", label: "Body battery", unit: "", color: SERIES.body_battery },
  { key: "stress", label: "Stress", unit: "", color: SERIES.stress },
] as const;

/** Garmin's resting heart rate, body battery and stress with a 7-day sparkline each. Only while the data is
 * fresh (a Garmin day from today or yesterday); otherwise it isn't drawn at all. */
export function VitalsStrip({ trends, big = false, onClick }: { trends?: Trends | null; big?: boolean; onClick?: () => void }) {
  const v = trends?.vitals;
  if (!v?.fresh || !v.latest) return null;
  const cells = VITALS.filter((c) => v.latest![c.key] != null);
  if (!cells.length) return null;
  const today = new Date().toLocaleDateString("sv"); // the local date, as YYYY-MM-DD (toISOString is UTC's)
  const old = v.as_of !== today;
  return (
    <button onClick={onClick} className={`flex w-full min-w-0 flex-wrap items-center gap-x-5 gap-y-2 text-left ${big ? "text-[18px]" : "deck-card px-4 py-3 text-[13px]"}`}
      title={`From Garmin, ${old ? "yesterday" : "today"}`}>
      {cells.map((c) => (
        <span key={c.key} className="inline-flex items-center gap-2">
          <span className={big ? "text-[14px] text-dim" : "text-faint"}>{c.label}</span>
          <span className="font-mono font-medium text-text">{Math.round(v.latest![c.key] as number)}{c.unit && <span className="ml-0.5 text-[0.75em] text-faint">{c.unit}</span>}</span>
          <Sparkline values={v[c.key]} color={c.color} label={c.label} w={big ? 64 : 40} h={big ? 20 : 13} />
        </span>
      ))}
      {old && <span className={`${big ? "text-[13px]" : "text-[11px]"} text-faint`}>yesterday</span>}
    </button>
  );
}

/** Seven days of sleep, steps, spend and actionable mail, shared by every sparkline (one fetch per path). */
export function useTrends(version = 0) {
  return useData<Trends>("/api/trends", version, 30 * 60000).data;
}

/** A tiny 7-day (or `days`-day) sparkline to sit next to a number. Draws nothing until there are two real days. */
export default function Sparkline({ values, color = "var(--color-glow)", label, w = 44, h = 14, days = 7 }: {
  values?: (number | null)[]; color?: string; label: string; w?: number; h?: number; days?: number;
}) {
  const d = sparkPath(values ?? [], w, h);
  const [changes, setChanges] = useState(0); // the line redraws once per real change, never on first paint
  const drawn = useRef(d);
  useEffect(() => {
    if (drawn.current && d && drawn.current !== d) setChanges((n) => n + 1);
    drawn.current = d;
  }, [d]);
  if (!d) return null;
  const last = [...(values ?? [])].reverse().findIndex((v) => typeof v === "number");
  const n = values!.length;
  const lastX = 1.5 + ((n - 1 - last) * (w - 3)) / Math.max(1, n - 1);
  const endY = Number(d.split(/[ML]/).filter(Boolean).pop()?.split(" ")[1] ?? h / 2);
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="inline-block shrink-0 align-middle" role="img"
      aria-label={`${label}, last ${days} days`}>
      <title>{`${label}, last ${days} days`}</title>
      <path key={changes} className={changes ? "draw" : undefined} pathLength={1} d={d} fill="none" stroke={color} strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" opacity="0.85" />
      <circle cx={lastX} cy={endY} r="1.6" fill={color} />
    </svg>
  );
}
