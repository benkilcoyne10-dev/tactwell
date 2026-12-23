import { outboxLine, unreachableWhy } from "../outbox";
import type { Basil } from "../useBasil";
import { useReach } from "../useReach";
import Icon from "./Icon";

/** A slim line when the phone can't reach Basil (after a few seconds, so a blip doesn't flash it), saying why as
 * best it can tell and what's queued; and, once he's back, the older messages held for a tap. `quiet`: the phone's
 * home screen says it itself. */
export default function OfflineBanner({ basil, quiet = false }: { basil: Basil; quiet?: boolean }) {
  const { down, lastUp } = useReach(basil.connected);
  const why = unreachableWhy(typeof navigator === "undefined" || navigator.onLine !== false, lastUp, Date.now());
  const heldN = basil.held.length;
  const queued = basil.outbox.length - heldN;
  if (!down && !heldN) return null;
  return (
    <div role="status" className={`${quiet && !heldN ? "hidden lg:flex" : "flex"} flex-wrap items-center gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] px-3 py-2 text-[12.5px] text-warn animate-rise`}>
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
