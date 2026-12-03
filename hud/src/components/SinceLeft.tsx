import { useEffect, useState } from "react";
import { post } from "../api";
import Icon from "./Icon";

const BEAT_MS = 5 * 60000;

/** This browser's id, so the phone and the laptop each count their own time away. */
function deviceId(): string {
  try {
    let id = localStorage.getItem("basil.device");
    if (!id) {
      id = `d${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem("basil.device", id);
    }
    return id;
  } catch {
    return "hud";
  }
}

/** "Since you left 6 h ago: Dana replied · Green shipped": one line after 4+ hours away, not a briefing.
 *  Reports this device as looking on load, when the tab comes back, and every 5 minutes while visible. */
export default function SinceLeft({ onMore }: { onMore: () => void }) {
  const [line, setLine] = useState("");
  useEffect(() => {
    const device = deviceId();
    const report = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const r = await post<{ line: string }>("/api/since-left", { device });
        if (r.line) setLine(r.line);
      } catch { /* offline: try again on the next beat */ }
    };
    void report();
    const onVis = () => { void report(); };
    document.addEventListener("visibilitychange", onVis);
    const beat = window.setInterval(() => { void report(); }, BEAT_MS);
    return () => { document.removeEventListener("visibilitychange", onVis); window.clearInterval(beat); };
  }, []);
  if (!line) return null;
  return (
    <div className="deck-card mb-3 flex items-center gap-3 px-4 py-2.5 text-sm animate-rise" role="status">
      <Icon name="away" size={15} className="shrink-0 text-glow" />
      <button className="min-w-0 flex-1 text-left hover:brightness-125" onClick={() => { setLine(""); onMore(); }}
        title="Open Today for the full digest">
        {line}
      </button>
      <button className="shrink-0 text-dim hover:text-white" aria-label="Dismiss" onClick={() => setLine("")}>
        <Icon name="close" size={14} />
      </button>
    </div>
  );
}
