import { useEffect, useState } from "react";

const LAST_UP_KEY = "basil.lastUp";

/** Whether the PC has been out of reach for a few seconds (so a blip doesn't flash it), and when it last answered. */
export function useReach(connected: boolean): { down: boolean; lastUp: number | null } {
  const [down, setDown] = useState(false);
  const [lastUp, setLastUp] = useState<number | null>(() => {
    try { return Number(localStorage.getItem(LAST_UP_KEY)) || null; } catch { return null; }
  });
  useEffect(() => {
    if (!connected) {
      const id = window.setTimeout(() => setDown(true), 4000);
      return () => window.clearTimeout(id);
    }
    setDown(false);
    const up = () => {
      const now = Date.now();
      setLastUp(now);
      try { localStorage.setItem(LAST_UP_KEY, String(now)); } catch { /* private mode */ }
    };
    up();
    const id = window.setInterval(up, 60_000); // a long evening connected still says when the PC really went away
    return () => window.clearInterval(id);
  }, [connected]);
  return { down, lastUp };
}
