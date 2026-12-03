import { useEffect, useState } from "react";
import { freshness } from "../lib";

/** A card's freshness stamp: "updated 3 min ago", amber once the data is over half an hour old or the last
 * refresh failed. Ticks every 30 s. */
export default function Fresh({ at, error = "", className = "" }: { at: number | null; error?: string; className?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 30000); return () => window.clearInterval(id); }, []);
  const f = freshness(at, now);
  const warn = f.stale || !!error;
  return (
    <span className={`text-[10.5px] tabular-nums ${warn ? "text-warn" : "text-faint"} ${className}`}
      title={error ? `Last refresh failed: ${error}` : at ? new Date(at).toLocaleString() : ""}>
      {error ? `couldn't refresh · ${f.text.replace("updated ", "")}` : f.text}
    </span>
  );
}
