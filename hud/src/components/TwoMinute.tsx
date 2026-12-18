import { useEffect, useState } from "react";
import { api, post } from "../api";
import Icon from "./Icon";
import TimerNews from "./TimerNews";
import { toast } from "./Toasts";

type Active = { key: string; title: string; action: string; ends_at: string; seconds_left: number; over: boolean };

const EVENT = "basil:two-minute";

/** Start the 2-minute timer on one plan step's first tiny action. */
export async function startTwoMinute(key: string) {
  try {
    await post("/api/two-minute", { key });
    window.dispatchEvent(new Event(EVENT));
  } catch {
    toast("Couldn't start the timer", { icon: "close" });
  }
}

/** The running two-minute start: just the action and the clock, then "how did it go?" in one tap. */
export default function TwoMinuteTimer({ version }: { version: number }) {
  const [active, setActive] = useState<Active | null>(null);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    let live = true;
    const load = () => api<{ active: Active | null }>("/api/two-minute")
      .then((r) => { if (live) setActive(r.active); }).catch(() => { /* offline: keep what we had */ });
    void load();
    window.addEventListener(EVENT, load);
    return () => { live = false; window.removeEventListener(EVENT, load); };
  }, [version]);
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [active]);
  if (!active) return <TimerNews timers={[]} />;
  const left = Math.max(0, Math.round((new Date(active.ends_at).getTime() - now) / 1000));
  const finish = async (outcome: string) => {
    try {
      await post("/api/two-minute/finish", { outcome });
      toast(outcome === "done" ? `Done: ${active.title}` : outcome === "kept_going" ? "Nice. Keep rolling." : "Started is started.",
        { icon: "spark" });
    } finally { setActive(null); }
  };
  return (<>
    <TimerNews timers={[{ id: active.key, label: active.title, left }]} />
    <div className="fixed bottom-[calc(84px+env(safe-area-inset-bottom))] left-3 z-40 w-[min(360px,calc(100vw-1.5rem))] rounded-2xl border border-edge bg-panel/95 p-3.5 shadow-[0_18px_50px_-20px_rgba(0,0,0,0.9)] backdrop-blur animate-rise lg:bottom-4 lg:left-4"
      role="timer">
      <div className="flex items-center gap-2 text-[11px] text-faint">
        <Icon name="focus" size={13} className="text-glow" /> Two-minute start · {active.title}
        <span className="ml-auto font-mono text-[15px] text-text">{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>
      </div>
      <p className="mt-1.5 text-[14px] leading-snug">{active.action}</p>
      {left === 0 ? (
        <div className="mt-2.5 flex flex-wrap gap-2">
          <button className="chip chip-glow py-1" onClick={() => void finish("kept_going")}>Kept going</button>
          <button className="chip py-1" onClick={() => void finish("done")}>Step done</button>
          <button className="chip py-1 text-faint" onClick={() => void finish("stopped")}>Stopped there</button>
        </div>
      ) : (
        <button className="mt-2 text-[11px] text-faint hover:text-text" onClick={() => void finish("stopped")}>Cancel</button>
      )}
    </div>
  </>);
}
