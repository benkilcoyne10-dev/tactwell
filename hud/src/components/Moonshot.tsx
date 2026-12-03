import { md } from "../clock";
import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Draft = { id: string; goal: string; name: string; outcome: string; deadline: string | null; target: number | null;
  unit: string; milestones: { date: string | null; what: string }[]; metrics: string[]; first_moves: string[];
  risks: string[]; competes_with: string[]; note?: string; cost: number; mind: string };

const day = (iso: string) => md(`${iso}T12:00`);

/** Moonshot intake: one sentence → a drafted mission (outcome, milestones, first three moves, risks, what it
 *  competes with), held here until the user says yes. Nothing becomes a mission without his tap. */
export default function Moonshot({ version, onMade }: { version: number; onMade: () => void }) {
  const { data, reload } = useData<{ drafts: Draft[] }>("/api/moonshot", version, 10 * 60000);
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const draft = async () => {
    if (goal.trim().length < 8) return;
    setBusy(true);
    try { await post("/api/moonshot", { goal }); setGoal(""); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't draft that", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const act = async (d: Draft, what: "accept" | "discard") => {
    try {
      await post(`/api/moonshot/${d.id}/${what}`);
      if (what === "accept") { toast(`${d.name} is a mission now`, { icon: "tasks", tone: "done" }); onMade(); }
      await reload();
    } catch { toast("Couldn't do that", { tone: "warn" }); }
  };
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow">Moonshot</div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void draft(); }}>
        <input value={goal} onChange={(e) => setGoal(e.target.value)} maxLength={240}
          placeholder="One sentence: the big goal (and by when)" aria-label="Moonshot goal"
          className="min-w-0 flex-1 rounded-lg border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-[13px]" />
        <button className="chip" disabled={busy || goal.trim().length < 8}>{busy ? "drafting…" : "Draft it"}</button>
      </form>
      {(data?.drafts ?? []).slice().reverse().map((d) => (
        <div key={d.id} className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 animate-rise">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-[14px] font-medium">{d.name}</span>
            {d.deadline && <span className="text-[12px] text-faint">by {day(d.deadline)}</span>}
            <span className="ml-auto text-[11px] text-faint">draft{d.cost > 0 ? ` · $${d.cost.toFixed(3)}` : ""}</span>
          </div>
          <p className="mt-1 text-[12.5px] text-dim">{d.outcome}</p>
          {d.note && <p className="mt-1 text-[11.5px] text-warn">{d.note}</p>}
          {d.first_moves.length > 0 && (
            <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-[12.5px]">{d.first_moves.map((m) => <li key={m}>{m}</li>)}</ol>
          )}
          {d.milestones.length > 0 && (
            <p className="mt-2 text-[11.5px] text-faint">Milestones: {d.milestones.map((m) => (m.date ? `${day(m.date)} ${m.what}` : m.what)).join(" · ")}</p>
          )}
          {d.risks.length > 0 && <p className="mt-1 text-[11.5px] text-faint">Risks: {d.risks.join(" · ")}</p>}
          {d.competes_with.length > 0 && <p className="mt-1 text-[11.5px] text-faint">Competes with: {d.competes_with.join(", ")}</p>}
          <div className="mt-2 flex gap-2">
            <button className="chip chip-glow" onClick={() => void act(d, "accept")}>Yes, take it on</button>
            <button className="chip hover:text-text" onClick={() => void act(d, "discard")}>Discard</button>
          </div>
        </div>
      ))}
    </div>
  );
}
