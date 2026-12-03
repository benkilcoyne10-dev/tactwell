import { useEffect, useRef, useState } from "react";
import { hearsNothing, levelToBar, pushLevel } from "../lib";

const N = 7;
const SAMPLE_MS = 70;

/** Live input-level bars in the chat bar while the mic is open, so the user can see Basil hears him. Reads the shared
 * mic level every animation frame and moves the bars directly (no React render per frame); after ~2 s of
 * silence it says "can't hear you". */
export default function MicMeter({ level, warnQuiet = true }: { level: { current: number }; warnQuiet?: boolean }) {
  const bars = useRef<(HTMLSpanElement | null)[]>([]);
  const [quiet, setQuiet] = useState(false);
  useEffect(() => {
    let hist: number[] = [];
    let raf = 0, last = 0, quietSince = performance.now();
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const tick = (t: number) => {
      raf = requestAnimationFrame(tick);
      if (t - last < (reduce ? SAMPLE_MS * 3 : SAMPLE_MS)) return;
      last = t;
      const v = levelToBar(level.current);
      hist = pushLevel(hist, v, N);
      hist.forEach((h, i) => {
        const el = bars.current[i];
        if (el) el.style.transform = `scaleY(${Math.max(0.12, h)})`;
      });
      if (!hearsNothing(hist)) quietSince = t;
      setQuiet(t - quietSince > 2000);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [level]);
  return (
    <span className="flex shrink-0 items-center gap-2" role="status" aria-live="polite">
      <span className="flex h-6 items-center gap-[3px]" aria-hidden>
        {Array.from({ length: N }, (_, i) => (
          <span key={i} ref={(el) => { bars.current[i] = el; }}
            className={`block h-6 w-[3px] origin-center rounded-full transition-transform duration-75 ${quiet ? "bg-faint" : "bg-bad"}`}
            style={{ transform: "scaleY(0.12)" }} />
        ))}
      </span>
      {quiet && warnQuiet && <span className="text-[11px] text-faint">can't hear you</span>}
    </span>
  );
}
