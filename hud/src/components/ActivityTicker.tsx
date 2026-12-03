import { useEffect, useState } from "react";
import { toolActivity } from "../lib";
import type { Basil } from "../useBasil";

/** A thin line under the orb with what Basil is doing ("checking your calendar · reading your mail"),
 * fading out a few seconds after the work is done: the Steps panel made ambient. */
export default function ActivityTicker({ basil, className = "" }: { basil: Basil; className?: string }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const act = toolActivity(basil.events, now);
  const live = act.text !== "" && (act.active || basil.busy || now - act.lastTs < 4);
  useEffect(() => {
    if (!act.text) return;
    const id = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(id);
  }, [act.text]);
  useEffect(() => setNow(Date.now() / 1000), [basil.events]);
  return (
    <div aria-live="polite" className={`h-4 truncate text-[11.5px] leading-4 text-faint transition-opacity duration-700 motion-reduce:transition-none ${live ? "opacity-100" : "opacity-0"} ${className}`}>
      {act.text ? <><span className={`mr-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle ${act.active ? "animate-pulse bg-glow" : "bg-faint"}`} />{act.text}</> : null}
    </div>
  );
}
