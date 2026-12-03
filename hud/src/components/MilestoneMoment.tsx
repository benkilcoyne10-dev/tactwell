import { useEffect, useRef, useState } from "react";
import type { Basil } from "../useBasil";
import { LeafMark } from "./Orb";

/** A milestone completes (a phase, the LLC filed, move-in day, a lift PR): a brief full-width moment across the
 *  top of the HUD, once, then it's in Moments on Us. No confetti. */
export default function MilestoneMoment({ basil }: { basil: Basil }) {
  const [shown, setShown] = useState<string | null>(null);
  const seen = useRef<Set<string>>(new Set());
  const started = useRef(Date.now() / 1000);
  useEffect(() => {
    for (const ev of basil.events) {
      if (ev.topic !== "milestone") continue;
      const key = `${ev.id ?? ev.ts}`;
      if (seen.current.has(key)) break; // newest first: stop at the first one already handled
      seen.current.add(key);
      if ((ev.ts ?? 0) < started.current - 2) continue; // never replay history on page load
      setShown(String(ev.data?.text ?? "Milestone"));
      break;
    }
  }, [basil.events]);
  useEffect(() => {
    if (!shown) return;
    const t = window.setTimeout(() => setShown(null), 6000);
    return () => window.clearTimeout(t);
  }, [shown]);
  if (!shown) return null;
  return (
    <div role="status" aria-live="polite" onClick={() => setShown(null)}
      className="fixed inset-x-0 top-0 z-[70] flex justify-center px-3 pt-[max(12px,env(safe-area-inset-top))] motion-safe:animate-rise">
      <div className="flex w-full max-w-2xl items-center gap-3 rounded-2xl border border-glow/30 bg-panel/95 px-4 py-3 shadow-2xl backdrop-blur">
        <LeafMark size={26} />
        <div className="min-w-0">
          <div className="deck-eyebrow text-glow">Milestone logged</div>
          <div className="mt-0.5 text-[14.5px] leading-snug">{shown}</div>
        </div>
      </div>
    </div>
  );
}
