import { useState } from "react";
import { useData } from "./useData";

type View = { letter: { month: string; title: string; text: string; by: string } | null; months: string[] };

/** The monthly letter: last month across every mission, newest first; older months by chip. */
export default function LetterCard({ version }: { version: number }) {
  const [month, setMonth] = useState("");
  const [all, setAll] = useState(false);
  const { data } = useData<View>(`/api/letter?month=${month}`, version, 3600000);
  const l = data?.letter;
  if (!l) return null;
  const parts = l.text.split(/\n\n+/);
  return (
    <section className="panel" aria-label="Monthly letter">
      <div className="flex items-center justify-between gap-3">
        <span className="label">Letter · {l.title}</span>
        <span className="text-xs text-dim">{l.by == "local" ? "in his words" : "from your readings"}</span>
      </div>
      <div className="mt-2 space-y-2 text-[13px] leading-relaxed">
        {(all ? parts : parts.slice(0, 3)).map((p, i) => <p key={i}>{p}</p>)}
      </div>
      {parts.length > 3 && <button className="btn-ghost mt-1 text-xs" onClick={() => setAll(!all)}>{all ? "Less" : "Read it all"}</button>}
      {data.months.length > 1 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {data.months.map((m) => (
            <button key={m} aria-pressed={m == l.month} className={`chip ${m == l.month ? "chip-glow" : ""}`} onClick={() => setMonth(m)}>{m}</button>
          ))}
        </div>
      )}
    </section>
  );
}
