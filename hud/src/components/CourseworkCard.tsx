import { useState } from "react";
import type { Basil } from "../useBasil";
import { post } from "../api";
import Icon from "./Icon";
import SmallerSteps from "./SmallerSteps";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Item = { uid: string; key: string; course: string; title: string; due: string; text: string; days_left: number;
  minutes: number; size_text: string; basis: string; start_by: string; status: string; tone: string; block_min: number; done: boolean };
type Plan = { enabled: boolean; items: Item[]; line: string; load: { day: string; minutes: number }[]; total_open_min?: number;
  quiet?: boolean };  // quiet: The user muted school talk for now, so the card stays hidden

const DAY = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { weekday: "short" });
const TONE: Record<string, string> = { warn: "text-warn", bad: "text-bad", "": "text-faint" };

/** Assignment breakdown: each Brightspace assignment sized, with the last comfortable day to start, its own
 * "make it smaller" steps and a one-tap focus block. Hidden until the course feed is connected. */
export default function CourseworkCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Plan>("/api/coursework", basil.version);
  const [open, setOpen] = useState<string | null>(null);
  const [showDone, setShowDone] = useState(false);
  if (!data?.enabled || data.quiet || data.items.length === 0) return null;
  const items = data.items.filter((i) => showDone || !i.done);
  const doneCount = data.items.filter((i) => i.done).length;
  const peak = Math.max(60, ...data.load.map((l) => l.minutes));
  const mark = async (i: Item) => {
    try { await post("/api/coursework/mark", { uid: i.uid, done: !i.done }); await reload();
      if (!i.done) toast(`${i.title} marked submitted`, { tone: "done", icon: "tasks" }); }
    catch { toast("Couldn't save that", { tone: "warn" }); }
  };
  const focus = async (i: Item) => {
    try { await post("/api/focus", { minutes: i.block_min, label: `${i.course ? i.course + ": " : ""}${i.title}` });
      toast(`Focus ${i.block_min} min on ${i.title}`, { tone: "done", icon: "focus" }); }
    catch { toast("Couldn't start focus", { tone: "warn" }); }
  };
  return (
    <div className="panel">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="tasks" size={12} /> Coursework</span>
        {data.total_open_min ? <span className="ml-auto text-[12px] text-faint">about {Math.round(data.total_open_min / 60)} h open</span> : null}
      </div>
      {data.line && <div className="mt-1.5 text-[14px] leading-snug">{data.line}</div>}
      <div className="mt-2 flex items-end gap-1" aria-label="Coursework minutes planned per day, next 7 days">
        {data.load.map((l) => (
          <div key={l.day} className="flex flex-1 flex-col items-center gap-0.5" title={`${l.minutes} min`}>
            <div className="flex h-8 w-full items-end overflow-hidden rounded-md bg-white/[0.04]">
              <div className={`w-full ${l.minutes > 90 ? "bg-warn" : "bg-glow/70"}`} style={{ height: `${Math.round((l.minutes / peak) * 100)}%` }} />
            </div>
            <span className="text-[10px] text-faint">{DAY(l.day)}</span>
          </div>
        ))}
      </div>
      <ul className="mt-3 space-y-2">
        {items.map((i) => (
          <li key={i.uid} className={`text-[13px] ${i.done ? "opacity-50" : ""}`}>
            <div className="flex items-baseline gap-2">
              <button className="min-w-0 flex-1 truncate text-left hover:text-glow" aria-expanded={open === i.uid}
                onClick={() => setOpen((o) => (o === i.uid ? null : i.uid))} title={i.text}>
                {i.course && <span className="text-faint">{i.course} · </span>}{i.title}
              </button>
              <span className="chip shrink-0 py-0.5 text-[11px]" title={i.basis === "steps" ? "From your steps" : `Estimate for ${i.basis}`}>{i.size_text}</span>
              <span className={`w-24 shrink-0 text-right text-[11.5px] ${TONE[i.tone] ?? "text-faint"}`}>
                {i.done ? "submitted" : i.status === "on track" ? `start ${DAY(i.start_by)}` : i.status}
              </span>
            </div>
            <div className="text-[11.5px] text-faint">{i.text}</div>
            {open === i.uid && (
              <div className="mt-1.5 space-y-1.5 text-[12.5px]">
                <SmallerSteps title={i.title} itemKey={i.key} context={`${i.course} assignment for your college (online), ${i.text}`} />
                <div className="flex gap-2">
                  {!i.done && <button className="chip hover:text-text" onClick={() => void focus(i)}>focus {i.block_min} min</button>}
                  <button className="chip hover:text-text" onClick={() => void mark(i)}>{i.done ? "not submitted" : "submitted"}</button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
      {doneCount > 0 && (
        <button className="mt-2 text-[11.5px] text-faint hover:text-text" onClick={() => setShowDone((s) => !s)}>
          {showDone ? "hide submitted" : `${doneCount} submitted`}
        </button>
      )}
    </div>
  );
}
