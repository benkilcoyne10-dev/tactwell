import { useState } from "react";
import { bars, hm, type MissionHoursWeek } from "../missionhours";
import { useData } from "./useData";

/** Hours into missions: this week's focus blocks and past events credited to each mission, against
 *  the week's plan. Tap a mission for what counted. Computed in code from the real calendar and focus log. */
export default function MissionHours({ version }: { version: number }) {
  const { data } = useData<MissionHoursWeek>("/api/mission-hours", version, 10 * 60000);
  const [open, setOpen] = useState<string | null>(null);
  if (!data || !data.missions.length) return null;
  const geo = Object.fromEntries(bars(data.missions).map((b) => [b.id, b]));
  return (
    <section className="deck-card p-5" aria-label="Hours into missions this week">
      <div className="flex items-baseline justify-between gap-3">
        <div className="deck-eyebrow">Hours this week</div>
        <span className="text-[12px] text-faint">
          {hm(data.total_min)} into missions{data.unassigned_min ? ` · ${hm(data.unassigned_min)} elsewhere` : ""}
        </span>
      </div>
      <ul className="mt-3 space-y-2.5">
        {data.missions.map((r) => {
          const g = geo[r.id];
          return (
            <li key={r.id}>
              <button className="w-full text-left" aria-expanded={open === r.id}
                onClick={() => setOpen(open === r.id ? null : r.id)}>
                <div className="flex items-baseline justify-between gap-3 text-[13px]">
                  <span className="text-text">{r.name}</span>
                  <span className={`tabular-nums ${g.over ? "text-glow" : "text-dim"}`}>{g.label}</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                  <div className="h-full rounded-full bg-glow transition-transform duration-700 ease-out motion-reduce:transition-none"
                    style={{ transform: `translateX(${Math.round(g.fill * 100) - 100}%)`, opacity: r.minutes ? 0.85 : 0 }} />
                </div>
              </button>
              {open === r.id && (
                <ul className="mt-1.5 space-y-0.5 pl-1 text-[12px] text-dim">
                  {r.sources.length ? r.sources.map((s, i) => (
                    <li key={i}>{s.date.slice(5)} · {s.kind === "focus" ? "focus" : "calendar"} · {s.title} · {hm(s.minutes)}</li>
                  )) : <li>Nothing credited yet.</li>}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {!data.calendar && <p className="mt-3 text-[11.5px] text-faint">The calendar wasn't readable, so only focus blocks count.</p>}
    </section>
  );
}
