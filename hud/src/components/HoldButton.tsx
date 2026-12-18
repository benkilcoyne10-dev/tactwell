import { useRef, useState } from "react";

/** A button that only fires after being held (pointer or Enter/Space) for `ms`. For unlock / open.
 *  A screen reader can't hold: its activation arrives as a bare click (detail 0), so there it takes two presses. */
export default function HoldButton({ onConfirm, children, ms = 1200, disabled, className = "" }: {
  onConfirm: () => void; children: React.ReactNode; ms?: number; disabled?: boolean; className?: string;
}) {
  const [progress, setProgress] = useState(0);
  const timer = useRef<number | null>(null);
  const startAt = useRef(0);
  const [armed, setArmed] = useState(false);
  const disarm = useRef<number | undefined>(undefined);

  const start = () => {
    if (disabled || timer.current !== null) return;
    startAt.current = performance.now();
    const tick = () => {
      const p = Math.min(1, (performance.now() - startAt.current) / ms);
      setProgress(p);
      if (p >= 1) {
        timer.current = null;
        setProgress(0);
        onConfirm();
        return;
      }
      timer.current = requestAnimationFrame(tick);
    };
    timer.current = requestAnimationFrame(tick);
  };
  const cancel = () => {
    if (timer.current !== null) cancelAnimationFrame(timer.current);
    timer.current = null;
    setProgress(0);
  };
  const stand_down = () => { window.clearTimeout(disarm.current); setArmed(false); };
  const bareClick = (e: React.MouseEvent) => {
    if (disabled || e.detail !== 0) return; // a pointer click: only holding counts
    if (armed) { stand_down(); onConfirm(); return; }
    setArmed(true);
    disarm.current = window.setTimeout(() => setArmed(false), 6000);
  };

  return (
    <button type="button" disabled={disabled} title="Press and hold to confirm"
      onPointerDown={start} onPointerUp={cancel} onPointerLeave={cancel} onPointerCancel={cancel}
      onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) { e.preventDefault(); start(); } }}
      onKeyUp={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); cancel(); } }}
      onClick={bareClick} onBlur={() => { cancel(); stand_down(); }}
      onContextMenu={(e) => e.preventDefault()}
      className={`relative select-none overflow-hidden ${className}`}>
      <span className="absolute inset-y-0 left-0 bg-white/30" style={{ width: `${progress * 100}%` }} aria-hidden="true" />
      <span className="relative" aria-live="polite">{progress > 0 ? "Keep holding…" : armed ? "Press again to confirm" : children}</span>
    </button>
  );
}
