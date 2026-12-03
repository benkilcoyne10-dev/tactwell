import { useState } from "react";
import { post } from "../api";
import { bandRows, type SinceSleptBand } from "../sinceslept";
import { useData } from "./useData";
import { useFlags } from "./FlagSwitch";

/** "Since you slept" (BACKLOG §23): from 5 AM to noon, what moved since the 10 PM baseline. Deltas only, and
 *  nothing at all when nothing moved. */
export default function SinceSlept({ version }: { version: number }) {
  const flags = useFlags(version);
  const { data } = useData<SinceSleptBand>("/api/since-slept", version, 10 * 60000);
  const [gone, setGone] = useState(false);
  if (!flags.on("23-since-you-slept") || !data || !data.show || gone) return null;
  const rows = bandRows(data);
  return (
    <section className="deck-card p-4 sm:p-5" aria-label="Since you slept">
      <div className="flex items-center justify-between gap-3">
        <div className="deck-eyebrow">{data.basis === "overnight" ? "Since you slept" : "Since yesterday"}</div>
        <button className="text-[11.5px] text-faint hover:text-text"
          onClick={() => { setGone(true); void post("/api/since-slept/seen", {}).catch(() => undefined); }}>Got it</button>
      </div>
      <ul className="mt-2.5 space-y-1.5">
        {rows.map((r) => (
          <li key={r.key} className="flex items-baseline gap-3">
            <span className={`deck-display w-12 shrink-0 text-right text-[18px] tabular-nums ${
              r.tone === "up" ? "text-glow" : r.tone === "down" ? "text-warm" : "text-dim"}`}>{r.delta}</span>
            <span className="text-[13.5px] text-text">{r.text}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
