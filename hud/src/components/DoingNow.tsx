import { NAME } from "../brand";
import { useState } from "react";
import { useData } from "./useData";

type Row = { kind: string; live: boolean; icon: string; title: string; why: string; cost: string };
type Doing = { rows: Row[]; live: number; line: string; head: string; month: string | null; top_jobs: { purpose: string; cost: number }[] };

/** What Basil is doing now: everything working for the user (staff jobs, standing duties, mail watches, the overnight
 *  builder, the local brain, Garlic), live first, each with why it exists and what it costs. */
export default function DoingNow({ version }: { version: number }) {
  const { data } = useData<Doing>("/api/doingnow", version, 20000);
  const [all, setAll] = useState(false);
  if (!data) return null;
  const rows = all ? data.rows : data.rows.slice(0, 4);
  return (
    <div className="deck-card p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5">
          {data.live > 0 && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-glow" aria-hidden="true" />}
          What {NAME} is doing now
        </span>
        {data.month && <span className="ml-auto text-[12px] text-faint">{data.month}</span>}
      </div>
      <p className="mt-1.5 text-[13.5px] leading-snug">{data.head}.</p>
      {rows.length > 0 && (
        <ul className="mt-2">
          {rows.map((r, i) => (
            <li key={`${r.kind}-${i}`} className="flex items-start gap-2 border-t border-white/[0.06] py-2 first:border-t-0">
              <span className="w-5 shrink-0 text-center" aria-hidden="true">{r.icon || "•"}</span>
              <div className="min-w-0 flex-1">
                <p className={`text-[13px] leading-snug ${r.live ? "" : "text-dim"}`}>{r.title}</p>
                <p className="text-[11.5px] leading-snug text-faint">{r.why}</p>
              </div>
              <span className="chip shrink-0 text-[11px]">{r.cost}</span>
            </li>
          ))}
        </ul>
      )}
      {data.rows.length > 4 && (
        <button className="chip mt-1 hover:text-text" onClick={() => setAll((a) => !a)}>
          {all ? "Show less" : `All ${data.rows.length}`}
        </button>
      )}
    </div>
  );
}
