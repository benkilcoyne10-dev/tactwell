import { useEffect, useState, type ReactNode } from "react";
import { reelSlide } from "../reel";
import { useData } from "./useData";

const SECONDS = 3;

/** Today in 15 seconds: a greeting, then up to four real facts, one story slide each. It plays once and rests on
 *  the last slide; a tap pauses, goes on, or starts it over. Never any sound. With reduced motion the facts sit
 *  still, all at once. `manual` waits for a tap (Rewind); the wall plays it on its own. */
export default function Reel({ version, manual = false, fallback = null }: { version: number; manual?: boolean; fallback?: ReactNode }) {
  const { data } = useData<{ slides: { kind: string; text: string }[] }>("/api/rewind/highlights", version, 600000);
  const [at, setAt] = useState(0);
  const [paused, setPaused] = useState(manual);
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const facts = data?.slides ?? [];
  const last = facts.length;
  const playing = !still && !paused && at < last;
  useEffect(() => {
    if (!playing) return;
    const id = window.setTimeout(() => setAt(at + 1), SECONDS * 1000);
    return () => window.clearTimeout(id);
  }, [at, playing]);
  if (!last) return <>{fallback}</>;
  if (still) {
    return (
      <div className="deck-card deck-card-glow grid grid-cols-2 gap-4 p-5" aria-label="Today's highlights">
        {facts.map((f) => <p key={f.kind} className="deck-display text-[20px] leading-snug">{f.text}</p>)}
      </div>
    );
  }
  const slide = at ? reelSlide(facts[at - 1].text) : { big: "Today", label: `in ${(last + 1) * SECONDS} seconds`, foot: paused ? "Tap to play" : "" };
  const tap = () => {
    if (at >= last) { setAt(0); setPaused(false); } else setPaused(!paused);
  };
  return (
    <button className="deck-card deck-card-glow press w-full p-5 text-left" onClick={tap} aria-label="Today's highlights">
      <span className="flex gap-1.5" aria-hidden="true">
        {Array.from({ length: last + 1 }, (_, i) => (
          <span key={i} className="h-1 flex-1 overflow-hidden rounded-full bg-white/[0.1]">
            {i <= at && <span key={`${at}${playing}`} className={`block h-full bg-glow ${i === at && playing ? "reel-fill" : ""} ${i === at && paused ? "opacity-40" : ""}`} />}
          </span>
        ))}
      </span>
      <span key={at} className="mt-4 flex min-h-[132px] flex-col justify-center animate-rise motion-reduce:animate-none" aria-live="polite">
        <span className="num text-[56px] leading-none">{slide.big}</span>
        <span className="deck-display mt-2 text-[22px] leading-snug">{slide.label}</span>
        <span className="mt-1 text-[15px] text-dim">{slide.foot}</span>
      </span>
    </button>
  );
}
