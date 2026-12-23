import { useRef, type CSSProperties, type TouchEvent } from "react";
import { swipeEnd, swipeX } from "../motion";

/** A card that follows the finger sideways: far or fast enough and it flies off (`onAway`), else it springs back.
 *  Written straight to the element, so a drag never re-renders. With no `onAway` it stays put. */
export function useSwipeAway(onAway?: () => void) {
  const el = useRef<HTMLElement | null>(null);
  const from = useRef<{ x: number; y: number; at: number; mine: boolean } | null>(null);
  if (!onAway) return {};
  const put = (x: number, how: string) => {
    if (!el.current) return;
    el.current.style.transition = how;
    el.current.style.transform = x ? `translateX(${x}px)` : "";
    el.current.style.opacity = x ? String(Math.max(0.2, 1 - Math.abs(x) / 420)) : "";
  };
  return {
    style: { willChange: "transform" } as CSSProperties,
    onTouchStart: (e: TouchEvent<HTMLElement>) => {
      const t = e.touches[0];
      el.current = e.currentTarget;
      from.current = e.touches.length === 1 ? { x: t.clientX, y: t.clientY, at: Date.now(), mine: false } : null;
    },
    onTouchMove: (e: TouchEvent<HTMLElement>) => {
      const f = from.current, t = e.touches[0];
      if (!f) return;
      const dx = t.clientX - f.x, dy = t.clientY - f.y;
      if (!f.mine) {
        if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) { from.current = null; return; } // it's a scroll
        if (Math.abs(dx) < 10) return;
        f.mine = true;
      }
      put(swipeX(dx), "none");
    },
    onTouchEnd: (e: TouchEvent<HTMLElement>) => {
      const f = from.current;
      from.current = null;
      if (!f?.mine) return;
      const dx = e.changedTouches[0].clientX - f.x;
      if (!swipeEnd(dx, Date.now() - f.at)) { put(0, "transform var(--dur-move) var(--ease-spring), opacity var(--dur-move) var(--ease-out)"); return; }
      navigator.vibrate?.(10);
      put(Math.sign(dx) * window.innerWidth, "transform var(--dur-exit) var(--ease-in), opacity var(--dur-exit) var(--ease-in)");
      window.setTimeout(onAway, 160);
    },
    onTouchCancel: () => { from.current = null; put(0, "transform var(--dur-move) var(--ease-out)"); },
  };
}
