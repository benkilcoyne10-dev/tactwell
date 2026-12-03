import { useEffect, useState } from "react";
import Sparkline from "./Sparkline";
import { T } from "../tokens";

const STATE_COLOR: Record<string, string> = {
  idle: "126,159,217", thinking: "150,200,255", speaking: "240,211,154", offline: "110,120,115", listening: "242,134,122",
};

export type Vital = { key: string; label: string; value: number | null; max: number; color: string; text: string;
  trend?: (number | null)[] };

/** Activity-ring style instrument around Basil's leaf: each ring is one of today's real numbers
 *  (readiness, sleep, body battery), drawn in on load. The outer tick ring still shows Basil's state. */
export default function VitalRings({ state, vitals, size = 160, children }: {
  state: string; vitals: Vital[]; size?: number; children: React.ReactNode;
}) {
  const c = STATE_COLOR[state] ?? STATE_COLOR.idle;
  const [drawn, setDrawn] = useState(false);
  useEffect(() => { const id = requestAnimationFrame(() => setDrawn(true)); return () => cancelAnimationFrame(id); }, []);
  // small badges (phones) drop the ticks and use fat rings so each one still reads at ~50 px
  const compact = size < 100;
  const ticks = compact ? [] : Array.from({ length: 60 }, (_, i) => i);
  const radii = compact ? [126, 94, 62] : [126, 106, 86];
  const stroke = compact ? 26 : 13;
  return (
    <div className="relative flex shrink-0 items-center justify-center" style={{ width: size, height: size }}>
      <svg viewBox="0 0 300 300" className="pointer-events-none absolute inset-0" aria-hidden="true">
        <g className="ring-cw">
          {ticks.map((i) => {
            const a = (i / ticks.length) * Math.PI * 2;
            const long = i % 5 === 0;
            return <line key={i} x1={150 + Math.cos(a) * (long ? 139 : 142)} y1={150 + Math.sin(a) * (long ? 139 : 142)}
              x2={150 + Math.cos(a) * 146} y2={150 + Math.sin(a) * 146}
              stroke={`rgba(${c},${long ? 0.6 : 0.25})`} strokeWidth={long ? 1.6 : 1} />;
          })}
        </g>
        {vitals.slice(0, 3).map((v, i) => {
          const r = radii[i];
          const len = 2 * Math.PI * r;
          const pct = v.value == null ? 0 : Math.max(0, Math.min(1, v.value / v.max));
          return (
            <g key={v.key} transform="rotate(-90 150 150)">
              <circle cx="150" cy="150" r={r} fill="none" stroke={v.color} strokeOpacity={compact ? 0.18 : 0.12} strokeWidth={stroke} />
              <circle cx="150" cy="150" r={r} fill="none" stroke={v.color} strokeWidth={stroke} strokeLinecap="round"
                strokeDasharray={len} strokeDashoffset={drawn ? len * (1 - pct) : len}
                style={{ transition: `stroke-dashoffset 1.1s var(--ease-out) ${i * 120}ms` }} />
              {/* Tactwell (Dec 2): one amber dot where the outer ring's real number ends; none without a reading */}
              {i === 0 && pct > 0 && (
                <circle cx={150 + r * Math.cos(pct * 2 * Math.PI)} cy={150 + r * Math.sin(pct * 2 * Math.PI)} r={stroke * 0.42}
                  fill={T.amber} opacity={drawn ? 1 : 0} style={{ transition: "opacity 200ms ease-out 1.1s" }} />
              )}
            </g>
          );
        })}
      </svg>
      {children}
    </div>
  );
}

/** The rings' legend: one line, each number in its ring's color. */
export function VitalLegend({ vitals, onClick, className = "mt-2.5" }: { vitals: Vital[]; onClick?: () => void; className?: string }) {
  return (
    <button onClick={onClick} className={`flex flex-wrap items-center gap-x-4 gap-y-1 text-left text-[13px] text-dim hover:text-text ${className}`}
      title="Open Health">
      {vitals.map((v) => (
        <span key={v.key} className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full" style={{ background: v.color }} />
          <span className="text-faint">{v.label}</span>
          <span className="font-medium text-text">{v.text}</span>
          {v.trend && <Sparkline values={v.trend} color={v.color} label={v.label} w={36} h={12} />}
        </span>
      ))}
    </button>
  );
}
