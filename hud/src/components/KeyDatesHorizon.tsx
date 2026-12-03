import { md } from "../clock";
import { useState } from "react";
import { horizonTicks, type KeyDate } from "../lib";
import { useData } from "./useData";

const fmt = (iso: string) => md(`${iso}T12:00`);

/** The next 90 days as one bar: key dates as ticks, today at the left edge, tap a tick for the details. */
export default function KeyDatesHorizon({ version }: { version: number }) {
  const { data } = useData<{ today: string; days: number; items: KeyDate[] }>("/api/keydates?days=90", version, 30 * 60000);
  const [pick, setPick] = useState<number | null>(null);
  if (!data) return null;
  const ticks = horizonTicks(data.items, data.days);
  if (!ticks.length) return null;
  const sel = ticks[pick ?? 0];
  const end = new Date(`${data.today}T12:00`);
  end.setDate(end.getDate() + data.days);
  return (
    <div className="deck-card p-5 xl:col-span-2">
      <div className="flex items-baseline gap-2">
        <span className="deck-eyebrow">Next 90 days</span>
        <span className="ml-auto text-[12px] text-faint">{ticks.length} key date{ticks.length === 1 ? "" : "s"}</span>
      </div>
      <div className="relative mx-1 mt-6 h-8" role="list" aria-label="Key dates in the next 90 days">
        <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-white/10" />
        <div className="absolute left-0 top-1/2 h-3 w-0.5 -translate-y-1/2 rounded-md bg-glow" title="Today" />
        {ticks.map((t, i) => (
          <button key={t.date + t.title} role="listitem" onClick={() => setPick(i)}
            className={`absolute top-1/2 h-5 w-5 -translate-x-1/2 -translate-y-1/2 rounded-full transition-transform hover:scale-125 ${sel === t ? "scale-125" : ""}`}
            style={{ left: `${t.pos * 100}%` }} title={`${t.title} · ${fmt(t.date)} · ${t.days_left} days`}
            aria-label={`${t.title}, ${fmt(t.date)}, in ${t.days_left} days`}>
            <span className={`mx-auto block h-2.5 w-2.5 rounded-full ring-2 ring-ink ${t.near ? "bg-warn" : sel === t ? "bg-glow" : "bg-white/50"}`} />
          </button>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-faint"><span>Today</span><span>{fmt(end.toISOString().slice(0, 10))}</span></div>
      {sel && (
        <div className="mt-3 flex items-baseline gap-3">
          <span className="deck-display text-[22px] leading-none">{sel.days_left === 0 ? "Today" : `${sel.days_left} d`}</span>
          <span className="min-w-0 text-[14px] leading-snug">{sel.title}
            <span className="ml-1.5 text-[12px] text-faint">{fmt(sel.date)}{sel.time ? ` · ${sel.time}` : ""}</span></span>
        </div>
      )}
    </div>
  );
}
