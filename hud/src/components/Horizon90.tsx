import { wmd } from "../clock";
import { useState } from "react";
import { horizonMonths, staggerRows } from "../lib";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import { TileHead } from "./Tile";
import { useData } from "./useData";

type Item = { date: string; title: string; days_left: number; lane: string; tone: string; mission?: string };
type Lane = { key: string; label: string; items: Item[]; unread?: boolean };
type H = { today: string; days: number; count: number; lanes: Lane[] };

// one identity per lane: missions are Basil's own (yours to act on), key dates warm, trips the calendar's sky
const LOOK: Record<string, { icon: string; hue: string; dot: string }> = {
  missions: { icon: "flag", hue: "hue-basil", dot: "bg-glow" },
  dates: { icon: "calendar", hue: "hue-amber", dot: "bg-warm" },
  trips: { icon: "plane", hue: "hue-sky", dot: "bg-sky" },
};
const fmt = (iso: string) => wmd(`${iso}T12:00`);
const keyOf = (i: Item) => `${i.lane}:${i.date}:${i.title}`;

/** The next 90 days on one timeline (BACKLOG "Ninety-day horizon"): mission milestones, key dates and trips as
 *  lanes, month lines, today glowing at the left edge; tap a dot for the details. Scrolls sideways on a phone. */
export default function Horizon90({ version }: { version: number }) {
  const { data, error, reload } = useData<H>("/api/horizon?days=90", version, 30 * 60000);
  const [pick, setPick] = useState<string | null>(null);
  if (!data) return error ? <CouldntLoad what="the next 90 days" retry={() => void reload()} /> : null;
  const unread = data.lanes.some((l) => l.unread);
  if (!data.count && !unread) return null;
  const months = horizonMonths(data.today, data.days);
  const all = data.lanes.flatMap((l) => l.items).sort((a, b) => a.days_left - b.days_left);
  const sel = all.find((i) => keyOf(i) === pick) ?? all[0];
  return (
    <section className="panel" aria-label="The next 90 days">
      <TileHead icon="target" hue="basil" title="Next 90 days">
        <span className="text-[12px] text-faint">{data.count} on the horizon</span>
      </TileHead>
      {unread && <p className="mt-1 text-[12.5px] text-warn">Couldn't read the calendar, so trips aren't shown.</p>}
      <div className="scroller -mx-1 mt-2 overflow-x-auto px-1 pb-1">
        <div className="min-w-[620px]">
          <div className="relative ml-10 h-5" aria-hidden>
            {months.map((m) => (
              <span key={m.label} className="absolute -translate-x-1/2 text-[11px] font-semibold uppercase tracking-[0.12em] text-faint"
                style={{ left: `${m.pos * 100}%` }}>{m.label}</span>
            ))}
          </div>
          <div className="relative">
            <div className="pointer-events-none absolute inset-y-0 left-10 right-0" aria-hidden>
              {months.map((m) => <span key={m.label} className="absolute inset-y-0 w-px bg-white/[0.06]" style={{ left: `${m.pos * 100}%` }} />)}
              <span className="absolute inset-y-1 left-0 w-[2px] rounded-full bg-glow" title="Today" />
            </div>
            {data.lanes.map((lane) => (
              <LaneRow key={lane.key} lane={lane} days={data.days} sel={sel} onPick={(i) => setPick(keyOf(i))} />
            ))}
          </div>
        </div>
      </div>
      {sel && (
        <div className="mt-3 flex items-baseline gap-3 border-t border-white/[0.06] pt-3" aria-live="polite">
          <span className={`num shrink-0 text-[22px] font-semibold leading-none ${sel.tone === "warn" ? "text-warn" : ""}`}>
            {sel.days_left === 0 ? "Today" : `${sel.days_left} d`}
          </span>
          <span className="min-w-0 text-[14px] leading-snug">{sel.title}
            <span className="ml-1.5 text-[12px] text-faint">{fmt(sel.date)}{sel.mission ? ` · ${sel.mission}` : ""}</span>
          </span>
        </div>
      )}
    </section>
  );
}

function LaneRow({ lane, days, sel, onPick }: { lane: Lane; days: number; sel?: Item; onPick: (i: Item) => void }) {
  const look = LOOK[lane.key] ?? LOOK.dates;
  const rows = staggerRows(lane.items.map((i) => i.days_left / days));
  return (
    <div className="relative flex h-[60px] items-center" role="list" aria-label={lane.label}>
      <span className={`icon-tile ${look.hue} z-10 h-8 w-8 shrink-0 rounded-lg`} title={lane.label}><Icon name={look.icon} size={15} /></span>
      <div className="relative ml-2 h-full flex-1">
        <span className="absolute inset-x-0 top-1/2 h-px bg-white/10" aria-hidden />
        {lane.items.length === 0 && (
          <span className="absolute left-3 top-1/2 -translate-y-1/2 bg-panel pr-2 text-[11.5px] text-faint">No {lane.label.toLowerCase()} in the next {days} days</span>
        )}
        {lane.items.map((it, i) => {
          const pos = it.days_left / days;
          const on = !!sel && keyOf(sel) === keyOf(it);
          const edge = pos < 0.08 ? "left-0" : pos > 0.92 ? "right-0" : "left-1/2 -translate-x-1/2";
          return (
            <button key={keyOf(it)} role="listitem" onClick={() => onPick(it)}
              className="absolute top-1/2 grid h-8 w-8 -translate-x-1/2 -translate-y-1/2 place-items-center"
              style={{ left: `${pos * 100}%` }} aria-label={`${it.title}, ${fmt(it.date)}, in ${it.days_left} days`}>
              <span className={`block h-2.5 w-2.5 rounded-full ring-2 ring-panel transition-transform duration-150 ${it.tone === "warn" ? "bg-warn" : look.dot} ${on ? "scale-150" : ""}`} />
              <span className={`pointer-events-none absolute ${edge} ${rows[i] ? "bottom-7" : "top-7"} max-w-[128px] truncate whitespace-nowrap text-[11px] ${on ? "text-text" : "text-dim"}`}>
                {it.title}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
