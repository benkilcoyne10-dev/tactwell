import { useEffect, useState } from "react";
import { countdown } from "../lib";

/** A shrinking ring for a focus block (time blindness: the time left is something you can see). It updates once
 * a second; there's no animation, so reduced motion needs nothing special. */
export default function FocusRing({ start, until, size = 22, stroke = 3, label = false, onDone }: {
  start: string; until: string; size?: number; stroke?: number; label?: boolean; onDone?: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  const c = countdown(start, until, now);
  useEffect(() => { if (c.done) onDone?.(); }, [c.done, onDone]);
  const r = (size - stroke) / 2;
  const len = 2 * Math.PI * r;
  const low = c.left < 0.1;
  return (
    <span className="inline-flex items-center gap-1.5" role="timer" aria-label={`${c.label} left`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90 shrink-0">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth={stroke} />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} strokeLinecap="round"
          stroke={low ? "var(--color-warn)" : "var(--color-glow)"} strokeDasharray={len} strokeDashoffset={len * (1 - c.left)} />
      </svg>
      {label && <span className="font-mono tabular-nums">{c.label}</span>}
    </span>
  );
}
