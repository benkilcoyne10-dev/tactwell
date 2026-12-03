import { useState } from "react";
import type { Basil } from "../useBasil";
import { serviceLayout, timeAgo } from "../lib";
import { LeafMark } from "./Orb";
import { useData } from "./useData";

type Node = { key: string; label: string; status: "green" | "amber" | "red"; detail: string; last_ok: number | null; error: string };
type Missed = { key: string; checks: string; why: string; error: string };
type MapFeed = { now: number; nodes: Node[]; counts: Record<"green" | "amber" | "red", number>; not_checked?: Missed[] };

const COLOR = { green: "var(--color-glow)", amber: "var(--color-warn)", red: "var(--color-bad)" } as const;
const W = 360, H = 250;

/** The live service map: Basil in the middle, each service around him in green (working), amber (idle,
 * stale, demo or not set up) or red (its last try failed), with when it last worked. Tap one for the detail. */
export default function ServiceMap({ basil }: { basil: Basil }) {
  const { data } = useData<MapFeed>("/api/servicemap", basil.version, 30000);
  const [sel, setSel] = useState<string | null>(null);
  if (!data?.nodes?.length) return null;
  const pts = serviceLayout(data.nodes.length, W, H);
  const picked = data.nodes.find((n) => n.key === sel);
  const age = (n: Node) => (n.last_ok ? timeAgo(n.last_ok, data.now) : "never");
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Service map</span>
        <span className="ml-auto flex gap-2 text-[11px]">
          {(["green", "amber", "red"] as const).map((s) => data.counts[s] > 0 && (
            <span key={s} className="flex items-center gap-1 text-dim">
              <span className="dot" style={{ background: COLOR[s] }} />{data.counts[s]}
            </span>
          ))}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto mt-2 w-full max-w-[460px]" role="img"
        aria-label={data.nodes.map((n) => `${n.label} ${n.status}, last worked ${age(n)}`).join("; ")}>
        {data.nodes.map((n, i) => (
          <line key={`l-${n.key}`} x1={W / 2} y1={H / 2} x2={pts[i].x} y2={pts[i].y} stroke={COLOR[n.status]}
            strokeOpacity={n.status === "green" ? 0.45 : 0.3} strokeWidth={1.2}
            strokeDasharray={n.status === "green" ? undefined : "3 4"} />
        ))}
        <circle cx={W / 2} cy={H / 2} r={20} fill="rgba(134,214,176,0.08)" stroke="rgba(134,214,176,0.35)" />
        <foreignObject x={W / 2 - 11} y={H / 2 - 11} width={22} height={22}><LeafMark size={22} /></foreignObject>
        {data.nodes.map((n, i) => (
          <g key={n.key} role="button" tabIndex={0} className="cursor-pointer outline-none"
            onClick={() => setSel(sel === n.key ? null : n.key)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") setSel(sel === n.key ? null : n.key); }}>
            <circle cx={pts[i].x} cy={pts[i].y} r={16} fill="transparent" />
            {n.status === "red" && (
              <circle cx={pts[i].x} cy={pts[i].y} r={9} fill={COLOR.red} opacity={0.25} className="motion-safe:animate-ping"
                style={{ transformOrigin: `${pts[i].x}px ${pts[i].y}px` }} />
            )}
            <circle cx={pts[i].x} cy={pts[i].y} r={sel === n.key ? 7 : 5.5} fill={COLOR[n.status]}
               />
            <text x={pts[i].x} y={pts[i].y + 18} textAnchor="middle" className="fill-current text-[10.5px]">{n.label}</text>
            <text x={pts[i].x} y={pts[i].y + 30} textAnchor="middle" className="fill-faint font-mono text-[9px]">
              {age(n)}
            </text>
          </g>
        ))}
      </svg>
      {!!data.not_checked?.length && (
        <div className="mt-2 rounded-xl border border-warn/30 bg-warn/[0.04] px-3 py-2 text-[12px]">
          <span className="font-semibold text-warn">Not checked</span>
          <ul className="mt-0.5 space-y-0.5">
            {data.not_checked.map((m) => (
              <li key={m.key} className="text-dim" title={m.error || undefined}>
                {m.checks} <span className="text-faint">· {m.why}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {picked && (
        <div className="mt-1 rounded-xl border border-edge bg-white/[0.02] px-3 py-2 text-[12px]">
          <span className="font-semibold" style={{ color: COLOR[picked.status] }}>{picked.label}</span>
          <span className="text-dim"> · {picked.detail}</span>
          <span className="text-faint"> · last worked {age(picked)}</span>
          {picked.error && <span className="mt-0.5 block truncate text-[11px] text-bad/90" title={picked.error}>{picked.error}</span>}
        </div>
      )}
    </div>
  );
}
