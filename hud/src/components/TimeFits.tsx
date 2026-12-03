import { useState } from "react";
import { api, post } from "../api";
import { toast } from "./Toasts";

type Fit = { minutes: number; pick: { title: string; mode: string } | null; label?: string; line: string };

const SPANS: [number, string][] = [[5, "5 min"], [20, "20 min"], [60, "1 h"]];

/** "Got 20 minutes?": the one thing that fits (plan, coursework, loops he owes, questions waiting on him),
 *  and Start begins a focus block exactly that long with the pick as its label. */
export default function TimeFits({ onStarted }: { onStarted?: () => void }) {
  const [fit, setFit] = useState<Fit | null>(null);
  const [busy, setBusy] = useState(0);
  const ask = async (minutes: number) => {
    if (fit?.minutes === minutes) { setFit(null); return; }
    setBusy(minutes);
    try { setFit(await api<Fit>(`/api/fits?minutes=${minutes}`)); }
    catch { toast("Couldn't check what fits", { tone: "warn" }); }
    finally { setBusy(0); }
  };
  const start = async () => {
    if (!fit?.pick) return;
    try {
      await post("/api/focus", { minutes: fit.minutes, label: fit.label ?? "" });
      toast(`Focus: ${fit.label} · ${fit.minutes} min`, { icon: "focus", tone: "done" });
      setFit(null);
      onStarted?.();
    } catch { toast("Couldn't start focus", { tone: "warn" }); }
  };
  return (
    <div className="mt-4 border-t border-white/5 pt-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-dim">
        <span>Got time?</span>
        {SPANS.map(([m, label]) => (
          <button key={m} className={`chip ${fit?.minutes === m ? "chip-glow" : ""}`} disabled={busy !== 0}
            aria-pressed={fit?.minutes === m} onClick={() => void ask(m)}>
            {busy === m ? "…" : label}
          </button>
        ))}
      </div>
      {fit && (
        <div className="mt-2.5 flex items-start gap-3 animate-rise">
          <p className="min-w-0 flex-1 text-[13px] leading-snug">{fit.line}</p>
          {fit.pick && (
            <button className="btn-primary shrink-0 px-3 py-1.5 text-[12px]" onClick={() => void start()}
              title={`Hold everything that isn't urgent for ${fit.minutes} minutes`}>
              Start
            </button>
          )}
        </div>
      )}
    </div>
  );
}
