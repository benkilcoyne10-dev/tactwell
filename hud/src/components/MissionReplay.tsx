import { useState } from "react";
import { change, geometry, inRange, RANGES, shortDay, type ReplayData } from "../replay";
import { useData } from "./useData";

const W = 320, H = 96;

/** Scrub back through a mission: the value on that day large, its change in words, one line against one dashed pace
 *  line, and the journal's decisions, wins and setbacks as marks on the date axis. Nothing moves by itself. */
export default function MissionReplay({ id, version }: { id: string; version: number }) {
  const { data, error } = useData<ReplayData>(`/api/missions/${encodeURIComponent(id)}/replay`, version);
  const [span, setSpan] = useState(0);
  const [picked, setPicked] = useState<number | null>(null); // null follows the newest day
  if (!data) return <p className="text-[12px] text-faint">{error || "Loading the history…"}</p>;
  const days = inRange(data.days, span);
  if (days.length < 2) return <p className="text-[12px] text-faint">Not enough days of readings to replay yet.</p>;
  const i = Math.min(picked ?? days.length - 1, days.length - 1);
  const day = days[i], g = geometry(days, W, H);
  const events = data.events.filter((e) => e.day >= days[0].day);
  const here = events.filter((e) => e.day === day.day);
  return (
    <div className="border-t border-edge pt-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="num text-[26px] leading-none text-text">{day.value}<span className="ml-1 text-[12px] text-faint">{data.unit}</span></span>
        <span className="text-right text-[12px] text-dim">{shortDay(day.day)} · {change(days, i)}
          {day.pace != null && <span className="block text-faint">pace line {day.pace}</span>}</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full" role="img"
        aria-label={`${data.name}, ${shortDay(days[0].day)} to ${shortDay(days[days.length - 1].day)}`}>
        <path d={g.pace} fill="none" stroke="currentColor" strokeWidth="1" strokeDasharray="4 4" className="text-faint" />
        <path d={g.line} fill="none" stroke="var(--color-glow)" strokeWidth="1.8" strokeLinejoin="round" />
        {events.map((e, n) => <rect key={n} x={g.x(e.day) - 1} y={H - 5} width="2" height="5" fill="currentColor" className="text-dim" />)}
        <circle cx={g.x(day.day)} cy={g.y(day.value)} r="3.5" fill="var(--color-glow)" />
      </svg>
      <input type="range" className="mt-1 w-full accent-[var(--color-glow)]" min={0} max={days.length - 1} value={i}
        aria-label="Scrub through the days" aria-valuetext={`${shortDay(day.day)}, ${day.value} ${data.unit}`}
        onChange={(e) => setPicked(Number(e.target.value))} />
      <div className="flex items-center justify-between text-[11px] text-faint">
        <span>{shortDay(days[0].day)}</span>
        <span className="flex gap-1">
          {RANGES.map(([label, n]) => <button key={label} type="button" aria-pressed={span === n}
            className={`chip px-2.5 py-0.5 ${span === n ? "text-text" : ""}`} onClick={() => { setSpan(n); setPicked(null); }}>{label}</button>)}
        </span>
        <span>{shortDay(days[days.length - 1].day)}</span>
      </div>
      {here.map((e, n) => <p key={n} className="mt-1.5 text-[12.5px] text-dim"><span className="text-faint capitalize">{e.kind} · </span>{e.text}</p>)}
    </div>
  );
}
