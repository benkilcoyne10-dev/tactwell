import { useState } from "react";
import { useData } from "./useData";

type Entry = { day: string; label: string; lines: string[]; missions: Record<string, string>; text: string; notes?: string[] };
type Log = { entries: Entry[]; today_so_far: Entry | null };

/** The captain's log: five lines a day, written at 10 PM from Basil's own stores, newest first.
 *  Search filters on the server; tap a day to open it. */
export default function CaptainsLog({ version }: { version: number }) {
  const [q, setQ] = useState("");
  const { data } = useData<Log>(`/api/captains-log?limit=60&q=${encodeURIComponent(q)}`, version, 15 * 60000);
  const [open, setOpen] = useState<string | null>(null);
  if (!data) return null;
  const days = [...(data.today_so_far && !q ? [{ ...data.today_so_far, label: `${data.today_so_far.label} · so far` }] : []), ...data.entries];
  return (
    <section className="panel" aria-label="Captain's log">
      <div className="flex items-center justify-between gap-3">
        <span className="label">Captain's log</span>
        <input className="w-40 rounded-md border border-edge bg-transparent px-2 py-1 text-xs" placeholder="Search days"
          value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search the captain's log" />
      </div>
      {!days.length && <p className="mt-2 text-xs text-dim">{q ? "No day mentions that." : "The first entry is written at 10 PM. Say \"captain's log\" to add your own."}</p>}
      <ol className="mt-2 space-y-1.5 border-l border-edge pl-3">
        {days.slice(0, 30).map((e, i) => {
          const isOpen = open === e.day || (open === null && i === 0);
          return (
            <li key={e.day + i}>
              <button className="text-left text-[13px] text-text" aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? "" : e.day)}>
                <span className="tabular-nums text-dim">{e.label}</span>
                {!isOpen && <span className="ml-2 text-dim">{e.lines[0]?.replace(/^Missions: /, "")}</span>}
              </button>
              {isOpen && (
                <ul className="mt-1 space-y-0.5 text-[12.5px] text-dim">
                  {e.notes?.map((n, k) => <li key={`n${k}`} className="text-text">“{n}”</li>)}
                  {e.lines.map((l, k) => <li key={k}>{l}</li>)}
                </ul>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
