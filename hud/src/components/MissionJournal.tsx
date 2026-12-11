import { dateBlock, type Journal } from "../journal";
import { useData } from "./useData";

const TONE: Record<string, string> = { win: "text-glow", setback: "text-warn", decision: "text-warm", lesson: "text-warm" };

/** One mission's running journal, newest first: a date block, what kind of entry, and what happened. Read only. */
export default function MissionJournal({ id, version }: { id: string; version: number }) {
  const { data, error } = useData<Journal>(`/api/missions/${encodeURIComponent(id)}/journal`, version);
  if (!data) return <p className="text-[12px] text-faint">{error ? "Couldn't read the journal." : "Reading…"}</p>;
  if (!data.entries.length) return <p className="text-[12px] text-faint">{data.note}</p>;
  return (
    <ol className="space-y-2.5 border-t border-edge pt-3">
      {data.entries.map((e, i) => {
        const d = dateBlock(e.day);
        return (
          <li key={i} className="flex gap-3">
            <div className="w-9 shrink-0 text-center leading-none" aria-label={`${d.dow} ${d.month} ${d.num}`}>
              <div className="text-[12px] font-semibold text-faint">{d.dow}</div>
              <div className="num mt-1 text-[17px] text-text">{d.num}</div>
            </div>
            <div className="min-w-0">
              <div className={`text-[12px] font-semibold ${TONE[e.kind] ?? "text-faint"}`}>
                {e.kind} <span className="normal-case text-faint">· {d.month} · {e.source}</span>
              </div>
              <p className="text-[13px] leading-snug text-dim">{e.text}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
