import { wmd } from "../clock";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useData } from "./useData";
import { EMPTY } from "../empty";
import Fresh from "./Fresh";
import { weeksGrid } from "../habitgrid";
import { hueFor } from "../lib";

type Habit = { key: string; name: string; icon: string; private: number; done_today: boolean; streak: number;
  last30: number; grid_start: string; days: string[] };
type Snap = { today: string; habits: Habit[] };

/** One habit as a GitHub-contributions grid: columns are weeks (Mon at top), newest at the right. A narrow card
 *  wraps the oldest weeks onto a hidden second line, so only whole weeks ever show. */
function Heatmap({ h, today, onToggle }: { h: Habit; today: string; onToggle: (day: string, done: boolean) => void }) {
  const done = new Set(h.days);
  return (
    <div className="flex h-[114px] flex-row-reverse flex-wrap content-start gap-x-[3px] gap-y-6 overflow-hidden p-[2px]"
      role="group" aria-label={`${h.name} history`}>
      {weeksGrid(h.grid_start, today).map((week, w) => (
        <div key={week.days[0]} className="flex w-[11px] flex-col gap-[3px]">
          <span className="relative h-3">
            <span className={`absolute whitespace-nowrap text-[9px] leading-3 text-faint ${w < 2 ? "right-0" : ""}`}>{week.month}</span>
          </span>
          {week.days.map((day, d) => {
            if (!day) return <span key={d} className="h-[11px]" />;
            const on = done.has(day);
            return (
              // shortcut: only the last 4 weeks are tab stops (a year is 365 per habit); arrow-key roving if asked
              <button key={d} title={`${wmd(day + "T12:00")}${on ? " ✓" : ""}`} tabIndex={w < 4 ? 0 : -1}
                aria-label={`${day} ${on ? "done" : "not done"}`} onClick={() => onToggle(day, !on)}
                style={{ background: on ? "var(--hue)" : "color-mix(in srgb,var(--hue) 12%,transparent)" }}
                className={`h-[11px] rounded-xs ${day === today ? "ring-1 ring-glow/70" : ""}`} />
            );
          })}
        </div>
      ))}
    </div>
  );
}

/** Habit streaks, GitHub-heatmap style. Soft streaks: one missed day per week doesn't break them. */
export default function Streaks({ basil }: { basil: Basil }) {
  const { data, reload, updatedAt, error } = useData<Snap>("/api/habits", basil.version);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [priv, setPriv] = useState(false);
  if (!data) return null;
  const toggle = async (key: string, day: string, done: boolean) => {
    await post(`/api/habits/${key}`, { day, done }); await reload();
  };
  return (
    <div className="deck-card hud-corners p-5">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Streaks</span>
        <span className="hidden text-[11px] text-faint sm:inline">one missed day a week is forgiven</span>
        <Fresh at={updatedAt} error={error} />
        <button className="btn-ghost ml-auto px-2 py-1 text-xs" onClick={() => setAdding((a) => !a)}>
          {adding ? "Cancel" : "+ Habit"}
        </button>
      </div>
      {adding && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input aria-label="Stretch traps 5 min" className="input max-w-xs py-1.5" placeholder="e.g. Stretch traps 5 min" value={name} onChange={(e) => setName(e.target.value)} />
          <label className="flex items-center gap-1.5 text-xs text-dim"><input type="checkbox" checked={priv} onChange={(e) => setPriv(e.target.checked)} /> private</label>
          <button className="btn-primary px-3 py-1.5 text-xs" disabled={name.trim().length < 2}
            onClick={async () => { await post("/api/habits", { name, private: priv }); setName(""); setPriv(false); setAdding(false); await reload(); }}>Add</button>
        </div>
      )}
      <div className="mt-4 flex flex-col gap-3">
        {data.habits.length === 0 && <p className="text-sm text-dim">{EMPTY.habits()}</p>}
        {data.habits.map((h) => (
          <div key={h.key} className={`hue-${hueFor(h.icon)} flex min-w-0 flex-col gap-2.5 rounded-2xl bg-raised p-3`}>
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="icon-tile icon-tile-sm shrink-0"><Icon name={h.icon} size={14} /></span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13.5px] font-medium">{h.name}{h.private ? <span className="ml-1 text-[10px] text-faint">private</span> : null}</span>
                <span className="text-[11.5px] text-dim">{h.last30} of the last 30 days</span>
              </span>
              {h.streak > 0 && <span className="chip chip-warm shrink-0 tabular-nums">{h.streak}-day streak</span>}
              <button onClick={() => toggle(h.key, data.today, !h.done_today)} aria-pressed={!!h.done_today}
                aria-label={`${h.name}: done today`} title={h.done_today ? "Done today (tap to undo)" : "Tap to check off today"}
                className={`press flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition-colors ${h.done_today ? "bg-glow text-ink" : "bg-white/[0.06] text-faint hover:text-glow"}`}>
                ✓
              </button>
            </div>
            <Heatmap h={h} today={data.today} onToggle={(day, done) => toggle(h.key, day, done)} />
          </div>
        ))}
      </div>
    </div>
  );
}
