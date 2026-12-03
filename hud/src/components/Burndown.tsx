import { md } from "../clock";
import { useState } from "react";
import { burndown, type BurnItem } from "../lib";

const W = 320, H = 120, PAD = { l: 22, r: 8, t: 14, b: 18 };
const short = (iso: string) => md(`${iso}T12:00`);

/** Plan burndown: steps left by day (solid, up to today) against the due-date line (dashed, the pace the due
 * dates set), with today and move-in day marked. Hover or tap a day for its numbers. */
export default function Burndown({ items, movedIn }: { items: BurnItem[]; movedIn: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const b = burndown(items, new Date(), movedIn);
  if (b.total < 2 || b.days.length < 2) return null;
  const n = b.days.length;
  const x = (i: number) => PAD.l + (i / (n - 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - v / b.total) * (H - PAD.t - PAD.b);
  const path = (vals: (number | null)[]) => vals.reduce<string>((d, v, i) => (v == null ? d : `${d}${d ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`), "");
  const actual = path(b.days.map((d) => d.left));
  const due = path(b.days.map((d) => d.dueLeft));
  const h = hover != null ? b.days[hover] : null;
  const ti = b.todayIndex;
  return (
    <div className="panel">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="label">Burndown</span>
        <span className="text-xs text-dim">{b.left} of {b.total} left{b.behind ? ` · ${b.behind} behind the due dates` : " · on pace"}</span>
        <span className="ml-auto flex items-center gap-3 text-[11px] text-faint" aria-hidden>
          <span className="flex items-center gap-1"><svg width="14" height="4"><line x1="0" y1="2" x2="14" y2="2" stroke="currentColor" strokeWidth="2" className="text-glow" /></svg>left</span>
          <span className="flex items-center gap-1"><svg width="14" height="4"><line x1="0" y1="2" x2="14" y2="2" stroke="currentColor" strokeWidth="2" strokeDasharray="3 2" className="text-dim" /></svg>due pace</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full" role="img"
        aria-label={`Plan burndown: ${b.left} of ${b.total} steps left today${b.behind ? `, ${b.behind} behind the due dates` : ""}`}
        onMouseLeave={() => setHover(null)}>
        {[0, b.total].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="currentColor" strokeWidth="1" className="text-edge" />
            <text x={PAD.l - 4} y={y(v) + 3} textAnchor="end" className="fill-current text-[8px] text-faint">{v}</text>
          </g>
        ))}
        {b.movedIndex != null && (
          <g className="text-warm">
            <line x1={x(b.movedIndex)} x2={x(b.movedIndex)} y1={PAD.t - 4} y2={H - PAD.b} stroke="currentColor" strokeWidth="1" strokeDasharray="2 2" />
            <text x={x(b.movedIndex) + 3} y={PAD.t - 5} className="fill-current text-[8px]">move-in</text>
          </g>
        )}
        {ti >= 0 && <line x1={x(ti)} x2={x(ti)} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeWidth="1" className="text-edge-strong" />}
        <path d={due} fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="4 3" className="text-dim" strokeLinejoin="round" />
        <path d={actual} fill="none" stroke="currentColor" strokeWidth="2" className="text-glow" strokeLinejoin="round" strokeLinecap="round" />
        {ti >= 0 && b.days[ti].left != null && (
          <>
            <circle cx={x(ti)} cy={y(b.days[ti].left!)} r="4" className="fill-current text-glow" stroke="var(--color-ink)" strokeWidth="2" />
            <text x={x(ti)} y={y(b.days[ti].left!) - 7} textAnchor="middle" className="fill-current text-[8px] text-text">{b.days[ti].left} left</text>
          </>
        )}
        <text x={PAD.l} y={H - 5} className="fill-current text-[8px] text-faint">{short(b.days[0].day)}</text>
        <text x={W - PAD.r} y={H - 5} textAnchor="end" className="fill-current text-[8px] text-faint">{short(b.days[n - 1].day)}</text>
        {h && hover != null && (
          <g pointerEvents="none">
            <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeWidth="1" className="text-dim" />
            <rect x={Math.min(Math.max(x(hover) - 52, 0), W - 104)} y={PAD.t} width="104" height="30" rx="5" className="fill-current text-raised" />
            <text x={Math.min(Math.max(x(hover) - 52, 0), W - 104) + 6} y={PAD.t + 12} className="fill-current text-[8.5px] text-text">{short(h.day)}{h.resolved ? ` · ${h.resolved} done` : ""}</text>
            <text x={Math.min(Math.max(x(hover) - 52, 0), W - 104) + 6} y={PAD.t + 24} className="fill-current text-[8.5px] text-dim">
              {h.left != null ? `${h.left} left · ` : ""}due pace {h.dueLeft}
            </text>
          </g>
        )}
        {b.days.map((d, i) => (
          <rect key={d.day} x={x(i) - (W - PAD.l - PAD.r) / (n - 1) / 2} y={0} width={(W - PAD.l - PAD.r) / (n - 1)} height={H}
            fill="transparent" onMouseEnter={() => setHover(i)} onClick={() => setHover(i)} />
        ))}
      </svg>
      {/* sr-only on the wrapper, never on the table: a table ignores width: 1px and overflow, so it kept its full width,
          pushed the page past a phone's screen, and the fixed tab bar slid out of sight (the user, 2026-11-28) */}
      <div className="sr-only">
        <table>
          <caption>Steps left by day</caption>
          <thead><tr><th>Day</th><th>Left</th><th>Due pace</th></tr></thead>
          <tbody>{b.days.filter((d) => d.left != null).map((d) => <tr key={d.day}><td>{d.day}</td><td>{d.left}</td><td>{d.dueLeft}</td></tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}
