import { useState } from "react";
import type { Basil } from "../useBasil";
import { useData } from "./useData";
import { hoursLabel } from "../lib";

type Day = {
  date: string; label: string; day: number; today: boolean; waking_min: number; booked_min: number; free_min: number;
  blocks: { start: string; end: string; minutes: number }[]; deadlines: { title: string; kind: string }[];
};
type Week = { available: boolean; reason?: string; days: Day[]; window?: string; roomiest?: string };

/** This week at a glance: seven bars of booked (filled) against free waking hours from the real calendar, a dot
 *  on days with a deadline, and a tap on a day for its free blocks. */
export default function WeekCapacity({ basil }: { basil: Basil }) {
  const { data } = useData<Week>("/api/week/capacity", basil.version, 15 * 60000);
  const [open, setOpen] = useState<string | null>(null);
  if (!data?.available || !data.days.length) return null; // the demo calendar never passes for his week
  const sel = data.days.find((d) => d.date === open) ?? null;
  return (
    <div className="deck-card p-5">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">This week's room</span>
        <span className="ml-auto text-[11px] text-faint">{data.window} · filled is booked</span>
      </div>
      <div className="mt-4 grid grid-cols-7 gap-1.5 sm:gap-3" role="list">
        {data.days.map((d) => {
          const booked = d.waking_min ? d.booked_min / d.waking_min : 0;
          const roomy = d.date === data.roomiest;
          return (
            <button key={d.date} role="listitem" onClick={() => setOpen(open === d.date ? null : d.date)}
              aria-pressed={open === d.date}
              aria-label={`${d.label} ${d.day}: ${hoursLabel(d.booked_min)} booked, ${hoursLabel(d.free_min)} free${d.deadlines.length ? `, ${d.deadlines.length} due` : ""}`}
              className={`group flex flex-col items-center gap-1.5 rounded-lg px-0.5 py-1 transition-colors ${open === d.date ? "bg-white/[0.05]" : "hover:bg-white/[0.03]"}`}>
              <span className={`h-1.5 w-1.5 rounded-full ${d.deadlines.length ? "bg-warn" : "bg-transparent"}`} />
              <span className="relative flex h-20 w-full max-w-[28px] flex-col justify-end overflow-hidden rounded-md border border-white/[0.08] bg-white/[0.03]">
                <span className={`w-full rounded-b-md ${booked > 0.75 ? "bg-warn/70" : "bg-glow/60"} transition-all duration-700`}
                  style={{ height: `${Math.round(booked * 100)}%` }} />
              </span>
              <span className={`text-[11px] ${d.today ? "text-glow" : "text-dim"}`}>{d.today ? "Today" : d.label}</span>
              <span className={`font-mono text-[10.5px] ${roomy ? "text-glow" : "text-faint"}`}>{hoursLabel(d.free_min, true)}</span>
            </button>
          );
        })}
      </div>
      {sel && (
        <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 text-[12.5px] animate-rise">
          <p className="text-dim">
            {sel.today ? "Today" : `${sel.label} ${sel.day}`}: {hoursLabel(sel.booked_min)} booked, {hoursLabel(sel.free_min)} free
          </p>
          {sel.deadlines.length > 0 && (
            <ul className="mt-1.5 space-y-0.5">
              {sel.deadlines.map((x, i) => <li key={i} className="text-warn">Due: {x.title}</li>)}
            </ul>
          )}
          {sel.blocks.length
            ? <p className="mt-1.5">Free {sel.blocks.map((b) => `${b.start}–${b.end}`).join(" · ")}</p>
            : <p className="mt-1.5 text-faint">No free stretch of 30 minutes{sel.today ? " left today" : ""}.</p>}
        </div>
      )}
    </div>
  );
}
