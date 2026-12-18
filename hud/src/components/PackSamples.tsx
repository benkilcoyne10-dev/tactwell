import { useEffect, useState } from "react";
import { post } from "../api";
import { type Pack, type SampleCard, mmss } from "../packs";
import { toast } from "./Toasts";

/** The rest timer of the sample lift: counts down on screen, makes no sound and saves nothing. */
function RestTimer({ seconds }: { seconds: number }) {
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!left) return;
    const t = window.setTimeout(() => setLeft(left - 1), 1000);
    return () => window.clearTimeout(t);
  }, [left]);
  return (
    <div className="mt-2 flex flex-wrap items-center gap-3">
      <span className="text-[12px] text-dim">Rest</span>
      <span className="text-[15px] font-medium tabular-nums text-text" role="timer">{mmss(left ?? seconds)}</span>
      <button className="btn btn-ghost text-[12.5px]" onClick={() => setLeft(left ? null : seconds)}>
        {left ? "Stop" : left === 0 ? "Again" : "Start rest"}
      </button>
      {left === 0 && <span className="text-[12px] text-good">Rest is over.</span>}
    </div>
  );
}

/** One pack's try-it card (basil/pack_samples.py): runs on made-up data, on this PC, and says so. */
export function PackSample({ pack }: { pack: Pack }) {
  const [card, setCard] = useState<SampleCard | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      setCard(await post<SampleCard>("/api/packs/sample", { pack: pack.id }));
    } catch (e) {
      toast((e as Error).message || "The sample didn't run", { tone: "warn" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="py-3" data-sample={pack.id}>
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="min-w-0 flex-1 basis-40 text-[14px] font-medium text-text">{card?.title ?? pack.title}</span>
        <span className="chip py-0.5 text-[11px]">Sample data</span>
        <button className={`btn shrink-0 text-[13px] ${card ? "btn-ghost" : "btn-primary"}`} disabled={busy} onClick={() => void run()}>
          {card ? "Run again" : "Try it"}
        </button>
      </div>
      {card && (
        <div className="mt-2" role="status">
          <p className="text-[11.5px] text-faint">{card.said_label}</p>
          <p className="whitespace-pre-line text-[13px] text-text">{card.said}</p>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12.5px]">
            {card.rows.map((r) => (
              <div key={r.label} className="contents">
                <dt className="text-dim">{r.label}</dt>
                <dd className="min-w-0 text-text">{r.value}</dd>
              </div>
            ))}
          </dl>
          {card.draft && (
            <p className="mt-2 flex flex-wrap items-center gap-2 text-[12.5px]">
              <span className="chip chip-glow shrink-0 py-0.5 text-[11px]">Draft task</span>
              <span className="min-w-0 text-text">{card.draft}</span>
            </p>
          )}
          {!!card.rest_s && <RestTimer seconds={card.rest_s} />}
          <p className="mt-2 text-[11.5px] leading-snug text-faint">{card.note}</p>
        </div>
      )}
    </li>
  );
}

/** First run, after the pick: one try-it card for each pack that was picked. */
export default function PackSamples({ packs }: { packs: readonly Pack[] }) {
  return <ul className="divide-y divide-white/[0.06]">{packs.map((p) => <PackSample key={p.id} pack={p} />)}</ul>;
}
