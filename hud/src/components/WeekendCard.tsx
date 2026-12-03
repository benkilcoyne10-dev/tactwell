import Icon from "./Icon";
import { useData } from "./useData";
import { eventTitle } from "../lib";

type Day = { date: string; label: string; events: { time: string; title: string }[];
  weather: { high: number; low: number; label: string; precip?: number | null } | null };
type Weekend = { active: boolean; days?: Day[]; monday?: string[];
  fit?: { day: string; from: string; to: string; minutes: number; step: string; step_minutes: number; best?: string } | null };

const hours = (min: number) => (min >= 60 ? `${Math.round(min / 6) / 10} h` : `${min} min`);

/** Friday 3 PM to Saturday 9 PM: the weekend at a glance, from the real calendar and forecast. */
export default function WeekendCard({ version, onPlan }: { version: number; onPlan: () => void }) {
  const { data } = useData<Weekend>("/api/weekend", version, 30 * 60000);
  if (!data?.active || !data.days?.length) return null;
  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <div className="relative deck-eyebrow flex items-center gap-1.5 text-warm"><Icon name="calendar" size={12} /> The weekend</div>
      <div className="relative mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {data.days.map((d) => (
          <div key={d.date} className="rounded-xl border border-white/[0.06] p-3">
            <div className="flex items-baseline gap-2">
              <span className="text-[14px] font-medium">{d.label}</span>
              {d.weather && (
                <span className="ml-auto text-[12px] text-dim" title={d.weather.label}>
                  {d.weather.high}° / {d.weather.low}° · {d.weather.label.toLowerCase()}
                  {d.weather.precip ? ` ${d.weather.precip}%` : ""}
                </span>
              )}
            </div>
            {d.events.length ? (
              <ul className="mt-2 space-y-1 text-[12.5px] leading-snug">
                {d.events.map((e, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="w-14 shrink-0 font-mono text-[11px] text-faint">{e.time}</span>
                    <span className="min-w-0">{eventTitle(e.title)}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="mt-2 text-[12.5px] text-faint">Nothing on the calendar.</p>}
          </div>
        ))}
      </div>
      {!!data.monday?.length && (
        <p className="relative mt-3 text-[12.5px] leading-snug text-dim">
          <span className="text-warn">Due Monday:</span> {data.monday.join(" · ")}
        </p>
      )}
      {data.fit && (
        <button className="relative mt-2 block text-left text-[12.5px] leading-snug text-dim hover:text-text" onClick={onPlan}
          title="Open the plan">
          {data.fit.best ? "Your best work hours are free" : "Your biggest free stretch is"} {data.fit.day} {data.fit.from} to {data.fit.to}: room for
          <span className="text-text"> {data.fit.step}</span> ({hours(data.fit.step_minutes)}).
        </button>
      )}
    </div>
  );
}
