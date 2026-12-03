import { useEffect, useState } from "react";
import { api, post } from "../api";

type Step = { text: string; minutes: number; base?: number; why?: string };
type Split = { steps: Step[]; total_min: number; cached?: boolean };
type Running = { step: string; estimate: number; elapsed: number } | null;
type Timing = { running: Running; finished?: { step: string; estimate: number; actual: number } | null };

/** "Make it smaller": one tap splits a plan step into 3-6 physical steps with times (saved, so the next
 * tap is instant). "Again" asks for a fresh split. Start and Done on a step record how long it really took;
 * later estimates lean on that. */
export default function SmallerSteps({ title, context, itemKey }: { title: string; context: string; itemKey: string }) {
  const [split, setSplit] = useState<Split | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [running, setRunning] = useState<Running>(null);
  const [took, setTook] = useState<Record<string, string>>({});
  const run = async (force = false) => {
    setBusy(true);
    setError("");
    try {
      setSplit(await post<Split>("/api/smaller", { title, context, key: itemKey, force }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const timing = async (action: "start" | "done" | "cancel", s?: Step) => {
    setError("");
    try {
      const out = await post<Timing>("/api/steptimes", { action, step: s?.text, minutes: s?.base ?? s?.minutes });
      setRunning(out.running);
      const f = out.finished;
      if (f) setTook((t) => ({ ...t, [f.step]: `est ${f.estimate} · took ${f.actual}` }));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const shown = split !== null;
  useEffect(() => {
    if (!shown) return;
    const load = () => void api<Timing>("/api/steptimes").then((o) => setRunning(o.running)).catch(() => {});
    load();
    const id = window.setInterval(load, 30000);
    return () => window.clearInterval(id);
  }, [shown]);
  if (!split) {
    return (
      <div>
        <button className="text-glow underline-offset-2 hover:underline disabled:opacity-60" disabled={busy} onClick={() => void run()}>
          {busy ? "Making it smaller…" : "Make it smaller"}
        </button>
        {error && <p className="text-warn">{error}</p>}
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-edge bg-raised p-2.5">
      <ol className="space-y-1.5">
        {split.steps.map((s, i) => {
          const live = running?.step === s.text ? running : null;
          return (
            <li key={i} className="flex gap-2">
              <span className="w-4 shrink-0 text-right text-faint">{i + 1}.</span>
              <span className="min-w-0 flex-1">
                <span className="text-text">{s.text}</span>
                {s.why && !took[s.text] && <span className="block text-[11px] text-faint">{s.why}</span>}
              </span>
              <span className="shrink-0 text-right text-faint">
                {live ? `est ${live.estimate} · ${live.elapsed} min so far` : took[s.text] ?? `${s.minutes} min`}
                <span className="flex justify-end gap-3">
                  {live ? (
                    <>
                      <button className="py-1 text-glow" onClick={() => void timing("done")}>Done</button>
                      <button className="py-1 hover:text-text" onClick={() => void timing("cancel")}>Cancel</button>
                    </>
                  ) : (
                    <button className="py-1 hover:text-text" aria-label={`Start step ${i + 1}`} onClick={() => void timing("start", s)}>Start</button>
                  )}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
      <div className="mt-1.5 flex gap-3 text-faint">
        <span>about {split.total_min} min in all</span>
        <button className="hover:text-text" disabled={busy} onClick={() => void run(true)}>{busy ? "…" : "Again"}</button>
      </div>
      {error && <p className="text-warn">{error}</p>}
    </div>
  );
}
