import { type ReactNode, Suspense, useEffect, useRef, useState } from "react";
import { NEAR_MARGIN, shouldMountNow } from "../nearview";

/** Mounts its card only once the card's spot scrolls within a screen or so of view, then keeps it mounted.
 *  Today's first screen paints without fetching or rendering the cards below it (the user's phone, Nov 28).
 *  A placeholder holds the spot so the page doesn't jump; no IntersectionObserver means mount right away. */
export default function NearView({ children, minHeight = 96, eager = false }:
  { children: ReactNode; minHeight?: number; eager?: boolean }) {
  const [near, setShown] = useState(() => shouldMountNow(typeof window === "undefined" ? undefined : window));
  const shown = near || eager;  // eager: the "Lazy Today" flag is switched off
  const spot = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (shown || !spot.current) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) { setShown(true); io.disconnect(); }
    }, { rootMargin: NEAR_MARGIN });
    io.observe(spot.current);
    return () => io.disconnect();
  }, [shown]);
  if (!shown) return <div ref={spot} aria-hidden style={{ minHeight }} />;
  return <Suspense fallback={<div aria-hidden style={{ minHeight }} />}>{children}</Suspense>;
}
