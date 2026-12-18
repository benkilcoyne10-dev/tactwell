import { useEffect, useRef, useState } from "react";
import { STATION, type Basil } from "../useBasil";
import { api } from "../api";
import { isMorning, mayShowMoment, MOMENT_MS, takeMoment } from "../moment";
import { greeting } from "../presence";
import Avatar from "./Avatar";

const mayShow = () => mayShowMoment(STATION, (path) => api<{ alone?: unknown }>(path));

/** Coming back to the app left open overnight says good morning (a fresh load already greets on the start-up
 *  screen, so it counts as the day's greeting).
 *  A milestone completes (a phase, the LLC filed, move-in day, a lift PR): the day's first one takes the whole
 *  screen for under three seconds (a tap skips it), later ones get a brief banner across the top.
 *  Then it's in Moments on Us. A wall tablet shows either only when he is alone in that room. No confetti, no sound. */
export default function MilestoneMoment({ basil }: { basil: Basil }) {
  const [shown, setShown] = useState<{ label: string; text: string; full: boolean } | null>(null);
  const seen = useRef<Set<string>>(new Set());
  const started = useRef(Date.now() / 1000);
  useEffect(() => {
    const hello = async (quiet = false) => {
      const now = new Date();
      if (document.visibilityState !== "visible" || !isMorning(now.getHours())) return;
      if (!quiet && !(await mayShow())) return; // company in the room: the day's greeting stays unspent
      if (!takeMoment(now.toDateString(), localStorage, "morning") || quiet) return;
      const day = now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
      setShown({ label: day, text: greeting(now.getHours()), full: true });
    };
    hello(true);
    const back = () => hello();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  useEffect(() => {
    for (const ev of basil.events) {
      if (ev.topic !== "milestone") continue;
      const key = `${ev.id ?? ev.ts}`;
      if (seen.current.has(key)) break; // newest first: stop at the first one already handled
      seen.current.add(key);
      if ((ev.ts ?? 0) < started.current - 2) continue; // never replay history on page load
      void mayShow().then((ok) => {
        if (ok) setShown({ label: "Milestone logged", text: String(ev.data?.text ?? "Milestone"), full: takeMoment(new Date().toDateString(), localStorage) });
      });
      break;
    }
  }, [basil.events]);
  useEffect(() => {
    if (!shown) return;
    const t = window.setTimeout(() => setShown(null), shown.full ? MOMENT_MS : 6000);
    return () => window.clearTimeout(t);
  }, [shown]);
  if (!shown) return null;
  if (shown.full) return (
    <div role="status" aria-live="polite" onClick={() => setShown(null)}
      className="fixed inset-0 z-[70] flex flex-col items-center justify-center gap-4 bg-ink px-8 text-center motion-safe:animate-rise">
      <Avatar size={96} />
      <div className="deck-eyebrow text-glow">{shown.label}</div>
      <div className="max-w-xl text-[24px] leading-snug">{shown.text}</div>
    </div>
  );
  return (
    <div role="status" aria-live="polite" onClick={() => setShown(null)}
      className="fixed inset-x-0 top-0 z-[70] flex justify-center px-3 pt-[max(12px,env(safe-area-inset-top))] motion-safe:animate-rise">
      <div className="flex w-full max-w-2xl items-center gap-3 rounded-2xl border border-glow/30 bg-panel/95 px-4 py-3 shadow-2xl backdrop-blur">
        <Avatar size={26} />
        <div className="min-w-0">
          <div className="deck-eyebrow text-glow">{shown.label}</div>
          <div className="mt-0.5 text-[14.5px] leading-snug">{shown.text}</div>
        </div>
      </div>
    </div>
  );
}
