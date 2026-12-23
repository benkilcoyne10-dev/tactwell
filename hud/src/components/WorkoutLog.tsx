import { useState } from "react";
import { del, post } from "../api";
import { bestLine, changes, restLine, type Draft, type LogPage } from "../workoutlog";
import TrainingPlan from "./TrainingPlan";
import { useData } from "./useData";

const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Workouts said or typed: each line waits here as a draft. One tap saves it, Edit changes the numbers first.
 * Shows only while the fitness pack's voice log is on. */
export default function WorkoutLog({ version }: { version: number }) {
  const { data, reload } = useData<LogPage>("/api/gym/log", version, 15000);
  const [text, setText] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [edit, setEdit] = useState({ exercise: "", sets: "", reps: "", weight: "" });
  if (!data?.on) return null;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setWhy("");
    try { await fn(); await reload(); } catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(false); }
  };
  const add = () => run(async () => { await post("/api/gym/log", { text: text.trim() }); setText(""); });
  const save = (d: Draft) => {
    const body = editing === d.id ? changes(d, edit) : {};
    if (body === null) { setWhy("Sets, reps and weight need to be numbers."); return; }
    void run(async () => { await post(`/api/gym/log/${d.id}/confirm`, body); setEditing(null); });
  };
  const open = (d: Draft) => {
    setEditing(d.id);
    setEdit({ exercise: d.exercise, sets: String(d.sets ?? 1), reps: String(d.reps ?? ""), weight: String(d.weight_lb ?? 0) });
  };
  const field = (key: keyof typeof edit, label: string, wide = false) => (
    <label className={`flex flex-col text-[12px] text-faint ${wide ? "min-w-[9rem] flex-1" : "w-20"}`}>{label}
      <input className="input mt-1 text-[14px]" value={edit[key]} inputMode={wide ? "text" : "decimal"}
        onChange={(e) => setEdit({ ...edit, [key]: e.target.value })} />
    </label>
  );
  const last = data.last;
  const best = bestLine(last?.record);

  return (
    <div className="space-y-3">
    <TrainingPlan version={version} />
    <div className="panel">
      <span className="label">Log a workout</span>
      <div className="mt-2 flex gap-2">
        <input className="input min-w-0 flex-1 text-[14px]" value={text} maxLength={200} placeholder="bench 185 for 5, 5, 4"
          aria-label="Say or type a workout" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && text.trim() && !busy) void add(); }} />
        <button className="btn shrink-0 text-[13px]" disabled={!text.trim() || busy} onClick={() => void add()}>Read it</button>
      </div>
      {why && <p className="mt-2 text-[12.5px] text-warn">{why}</p>}
      <ul className="mt-3 space-y-2">
        {(data.drafts ?? []).map((d) => (
          <li key={d.id} className="rounded-xl bg-white/[0.04] p-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-[15px] font-medium">{title(d.text)}</div>
                <div className="text-[12px] text-faint">Not saved yet</div>
              </div>
              <button className="btn-primary shrink-0 text-[13px]" disabled={busy} onClick={() => save(d)}>Save</button>
              {d.kind === "strength" && editing !== d.id && <button className="btn shrink-0 text-[13px]" disabled={busy} onClick={() => open(d)}>Edit</button>}
              <button className="btn-ghost shrink-0 text-[13px]" disabled={busy} onClick={() => void run(() => del(`/api/gym/log/${d.id}`))}>Discard</button>
            </div>
            {editing === d.id && (
              <div className="mt-3 flex flex-wrap gap-2">
                {field("exercise", "Exercise", true)}{field("weight", "Weight (lb)")}{field("sets", "Sets")}{field("reps", "Reps")}
              </div>
            )}
          </li>
        ))}
      </ul>
      {last && (
        <p className="mt-3 text-[13px] text-dim">
          Saved: {last.text}.{best && <span className="chip chip-glow ml-2">{best}</span>}
          {restLine(last.rest_s) && <span className="ml-2 text-faint">{restLine(last.rest_s)} started</span>}
        </p>
      )}
      {!!data.records?.length && (
        <div className="mt-3 border-t border-white/[0.06] pt-3">
          <div className="text-[12px] font-semibold text-faint">Bests</div>
          <ul className="mt-1 grid grid-cols-1 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-2">
            {data.records.map((b) => (
              <li key={b.exercise} className="flex gap-2">
                <span className="min-w-0 flex-1 truncate">{title(b.exercise)}</span>
                <span className="tabular-nums text-dim">{Math.round(b.weight)} lb, est. max {Math.round(b.e1rm)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
    </div>
  );
}
