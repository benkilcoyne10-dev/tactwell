import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Step = { key: string; title: string; status: "done" | "current" | "waiting"; first_action: string; waiting_on?: string[]; hint?: string };
type Chain = { key: string; title: string; steps: Step[]; done: boolean };

/** Chains where each step waits on the last (a state license): where you are, and what it's waiting on.
 * Hidden once a chain is finished. */
export default function ChainCard({ version }: { version: number }) {
  const { data, reload } = useData<{ chains: Chain[] }>("/api/chains", version, 10 * 60000);
  const open = (data?.chains ?? []).filter((c) => !c.done);
  if (!open.length) return null;
  return (
    <>
      {open.map((c) => {
        const cur = c.steps.find((s) => s.status === "current");
        return (
          <div key={c.key} className="deck-card p-4">
            <div className="deck-eyebrow mb-2">{c.title}</div>
            <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]" aria-label={`${c.title} steps`}>
              {c.steps.map((s, i) => (
                <li key={s.key} className="flex items-center gap-2">
                  {i > 0 && <span className="text-faint" aria-hidden="true">→</span>}
                  <span className={s.status === "done" ? "text-faint line-through decoration-white/20" : s.status === "current" ? "text-glow" : "text-dim"}>
                    {s.status === "done" ? "✓ " : s.status === "current" ? "● " : "○ "}{s.title}
                  </span>
                </li>
              ))}
            </ol>
            {cur && (
              <div className="mt-2.5 space-y-1 text-[12.5px]">
                <p className="text-dim">{cur.first_action}</p>
                {cur.waiting_on?.map((w) => <p key={w} className="text-faint">Waiting: {w}</p>)}
                {cur.hint && <p className="text-warn">{cur.hint}</p>}
                {/* an action, not a status: "<step>: done" read as if the step were already finished */}
                <button className="chip mt-1 py-0.5 text-[11.5px]" title={`Mark "${cur.title}" done`}
                  onClick={() => void post(`/api/chains/${c.key}/${cur.key}`, { done: true }).then(() => { toast(`${cur.title}: done`, { tone: "done" }); void reload(); })}>
                  I did this
                </button>
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}
