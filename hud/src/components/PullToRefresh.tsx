import { useEffect, useRef, useState } from "react";
import { pullState } from "../lib";
import Icon from "./Icon";
import { REFRESH_EVENT } from "./useData";

/** Pull down at the top of a page on the phone to refresh every card on screen. Only starts when nothing under
 * the finger is scrolled down, so it never fights a list. */
export default function PullToRefresh({ onRefresh }: { onRefresh: () => void }) {
  const start = useRef<number | null>(null);
  const [dist, setDist] = useState(0);
  const [spin, setSpin] = useState(false);
  useEffect(() => {
    const atTop = (el: EventTarget | null) => {
      for (let n = el as HTMLElement | null; n; n = n.parentElement) if (n.scrollTop > 0) return false;
      return (document.scrollingElement?.scrollTop ?? 0) <= 0;
    };
    const down = (e: TouchEvent) => { start.current = e.touches.length === 1 && atTop(e.target) ? e.touches[0].clientY : null; };
    const move = (e: TouchEvent) => { if (start.current !== null) setDist(pullState(start.current, e.touches[0].clientY).dist); };
    const up = (e: TouchEvent) => {
      const s = pullState(start.current, e.changedTouches[0]?.clientY ?? 0);
      start.current = null;
      setDist(0);
      if (s.ready) {
        setSpin(true);
        window.dispatchEvent(new Event(REFRESH_EVENT));
        onRefresh();
        window.setTimeout(() => setSpin(false), 900);
      }
    };
    window.addEventListener("touchstart", down, { passive: true });
    window.addEventListener("touchmove", move, { passive: true });
    window.addEventListener("touchend", up, { passive: true });
    return () => { window.removeEventListener("touchstart", down); window.removeEventListener("touchmove", move); window.removeEventListener("touchend", up); };
  }, [onRefresh]);
  if (!dist && !spin) return null;
  const ready = pullState(0, dist * 2).ready;
  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-[55] flex justify-center" style={{ transform: `translateY(${spin ? 48 : dist}px)` }} aria-hidden>
      <span className={`mt-2 flex h-9 w-9 items-center justify-center rounded-full border border-edge bg-panel shadow-lg ${ready || spin ? "text-glow" : "text-faint"}`}>
        <span className={spin ? "animate-spin" : ""} style={spin ? undefined : { transform: `rotate(${dist * 3}deg)` }}><Icon name="activity" size={16} /></span>
      </span>
    </div>
  );
}
