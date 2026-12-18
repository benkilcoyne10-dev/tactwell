import { useState } from "react";
import { api } from "../api";
import { branches, kindColor, type Node, type Overview, type View } from "../lifegraph";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import CountUp from "./CountUp";
import { useData } from "./useData";

/** "Everything about X": one connected view from the life graph, a branch per kind, each link with why. */
export default function Links({ basil }: { basil: Basil }) {
  const { data } = useData<Overview>("/api/lifegraph", basil.version);
  const [q, setQ] = useState("");
  const [view, setView] = useState<View | null>(null);
  const [open, setOpen] = useState("");
  const show = async (subject: string) => {
    if (!subject.trim()) return;
    try {
      const out = await api<View>(`/api/lifegraph?q=${encodeURIComponent(subject.slice(0, 60))}`);
      setView(out);
      setOpen(out.linked[0]?.kind ?? "");
    } catch (e) { toast((e as Error).message || "Couldn't open that", { tone: "warn" }); }
  };
  const dot = (kind: string) => <span aria-hidden className="size-2 shrink-0 self-center rounded-full" style={{ background: kindColor(kind) }} />;
  const row = (n: Node, note: string) => (
    <li key={n.id}>
      <button className="flex w-full gap-2 py-1 text-left hover:text-glow" onClick={() => void show(n.label)}>
        {dot(n.kind)}
        <span className="min-w-0 flex-1 text-[13.5px] leading-snug">{n.label}<span className="block text-[11.5px] text-faint">{note}</span></span>
      </button>
    </li>
  );
  return (
    <div className="panel">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void show(q); }}>
        <input className="input min-w-0 flex-1" aria-label="Everything about" placeholder="Everything about… a person or mission"
          maxLength={60} value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn" type="submit" disabled={!q.trim()}>Show</button>
      </form>
      {data && (
        <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
          {data.starts.map((s) => (
            <button key={`${s.kind}:${s.label}`} className="chip hover:text-text" onClick={() => void show(s.label)}>
              {dot(s.kind)}&nbsp;{s.label} <span className="font-mono text-faint">{s.links}</span>
            </button>
          ))}
        </div>
      )}
      {view && !view.center && !view.which && <p className="mt-3 text-[13px] text-faint">"{view.subject}" isn't in your life graph yet.</p>}
      {view?.which && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[13px]">
          <span className="text-faint">Which {view.subject}?</span>
          {view.which.map((n) => <button key={n.label} className="chip hover:text-text" onClick={() => void show(n.label)}>{dot(n.kind)}&nbsp;{n.label}</button>)}
        </div>
      )}
      {view?.center && (
        <div className="mt-3 animate-rise" aria-live="polite">
          <div className="flex items-baseline gap-2">
            {dot(view.center.kind)}
            <span className="min-w-0 flex-1 text-[17px] leading-tight">{view.center.label}</span>
            <span className="font-mono text-[24px] leading-none text-glow">{view.found}</span>
            <span className="text-[12px] text-faint">linked</span>
          </div>
          <div className="ml-1 mt-2 border-l border-white/[0.08] pl-3">
            {branches(view).map((b) => (
              <div key={b.kind} className="py-1">
                <button className="flex w-full items-center gap-2 text-[13px]" aria-expanded={open === b.kind} onClick={() => setOpen(open === b.kind ? "" : b.kind)}>
                  <span aria-hidden className="h-0.5 w-4" style={{ background: b.color }} />
                  <span className="flex-1 text-left">{b.name}</span>
                  <span className="chip font-mono"><CountUp value={b.count} /></span>
                </button>
                {open === b.kind && (
                  <ul className="ml-6 mt-1">
                    {b.items.map((n) => row(n, n.why ?? ""))}
                    {b.more > 0 && <li className="text-[11.5px] text-faint">+{b.more} more</li>}
                  </ul>
                )}
              </div>
            ))}
          </div>
          {view.second.length > 0 && (
            <>
              <span className="label mt-3 block">One step further</span>
              <ul className="mt-1">{view.second.slice(0, 6).map((n) => row(n, `through ${n.via}`))}</ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}
