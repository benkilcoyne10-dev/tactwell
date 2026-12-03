import { useEffect, useState } from "react";
import { outboxLine, unreachableWhy } from "../outbox";
import type { Basil } from "../useBasil";
import Icon from "./Icon";

const LAST_UP_KEY = "basil.lastUp";

/** A slim line when the phone can't reach Basil (after a few seconds, so a blip doesn't flash it), saying why as
 * best it can tell and what's queued; and, once he's back, the older messages held for a tap. */
export default function OfflineBanner({ basil }: { basil: Basil }) {
  const [down, setDown] = useState(false);
  const [lastUp, setLastUp] = useState<number | null>(() => {
    try { return Number(localStorage.getItem(LAST_UP_KEY)) || null; } catch { return null; }
  });
  useEffect(() => {
    if (basil.connected) {
      setDown(false);
      const now = Date.now();
      setLastUp(now);
      try { localStorage.setItem(LAST_UP_KEY, String(now)); } catch { /* private mode */ }
      return;
    }
    const id = window.setTimeout(() => setDown(true), 4000);
    return () => window.clearTimeout(id);
  }, [basil.connected]);
  const why = unreachableWhy(typeof navigator === "undefined" || navigator.onLine !== false, lastUp, Date.now());
  const heldN = basil.held.length;
  const queued = basil.outbox.length - heldN;
  if (!down && !heldN) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] px-3 py-2 text-[12.5px] text-warn animate-rise">
      <Icon name="activity" size={14} />
      <span className="min-w-0 flex-1">{outboxLine(!down ? true : basil.connected, queued, heldN, why)}</span>
      {heldN > 0 && basil.connected && (
        <>
          <button className="chip py-0.5 text-[11px]" title={basil.held.map((h) => h.text).join("\n")} onClick={basil.sendHeld}>Send {heldN === 1 ? "it" : "them"}</button>
          <button className="text-[11px] text-faint hover:text-text" onClick={basil.discardHeld}>Discard</button>
        </>
      )}
    </div>
  );
}
