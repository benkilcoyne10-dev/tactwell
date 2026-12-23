import { useState } from "react";
import { post } from "../api";
import { effortLine, GEAR, GOALS, openLift, target, type PlanPage, type PlanRow } from "../trainplan";
import { useData } from "./useData";

const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** A plan by week and the session that is up. Everything here can be said too: "what's my workout today?". */
export default function TrainingPlan({ version }: { version: number }) {
  const { data, reload } = useData<PlanPage>("/api/gym/plan", version, 15000);
  const [form, setForm] = useState(false);
  const [note, setNote] = useState({ text: "", bad: false });
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState("");
  if (!data?.on) return null;

  const send = async (what: string, body: object = {}): Promise<boolean> => {
    setBusy(true); setNote({ text: "", bad: false });
    try {
      const out = await post(`/api/gym/plan/${what}`, body) as PlanPage;
      await reload();
      setNote({ text: out.say ?? "", bad: false });
      return true;
    } catch (e) {
      setNote({ text: e instanceof Error ? e.message : "That didn't work", bad: true });
      return false;
    } finally { setBusy(false); }
  };
  const plan = data.plan, today = plan?.today;
  const said = note.text && <p role="status" className={`mt-3 text-[13px] ${note.bad ? "text-warn" : "text-dim"}`}>{note.text}</p>;

  if (!plan || form) return (
    <div className="panel">
      <span className="section-title">{form ? "New training plan" : "Training plan"}</span>
      {form
        ? <PlanForm busy={busy} onCancel={() => { setForm(false); setNote({ text: "", bad: false }); }}
            onMake={async (body) => { if (await send("make", body)) { setForm(false); setPicked(""); } }} />
        : <>
            <p className="mt-1 text-[13.5px] text-dim">A plan by week. The next session follows what you lift.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button className="btn-primary text-[13px]" onClick={() => setForm(true)}>Make a plan</button>
              {data.old && <button className="btn-ghost text-[13px]" disabled={busy} onClick={() => void send("old")}>Bring back the earlier one</button>}
            </div>
          </>}
      {said}
    </div>
  );

  const open = today ? openLift(today.rows, picked) : "";
  const who = plan.person ? `${plan.person}: ` : "";
  return (
    <div className="panel">
      <div className="flex flex-wrap items-center gap-2">
        <span className="section-title min-w-0 flex-1">{who}{today ? today.name : plan.hold ? "Plan on hold" : "Plan finished"}</span>
        {today?.easy && <span className="chip">Easy week</span>}
        {today && <span className="chip">Week {today.week} of {today.weeks}</span>}
      </div>
      {!today && <p className="mt-2 text-[14px] text-dim">{plan.say}</p>}
      {today?.light && <p className="mt-1 text-[13px] text-dim">Lighter today: {today.light}.</p>}
      {today && (
        <ul className="mt-3 space-y-2">
          {today.rows.map((r) => (
            <li key={r.exercise} className="rounded-xl bg-white/[0.04] p-3">
              <button className="flex w-full items-baseline gap-3 text-left" aria-expanded={open === r.exercise} onClick={() => setPicked(r.exercise)}>
                <span className="min-w-0 flex-1 text-[15px] font-medium">{title(r.exercise)}</span>
                <span className={`shrink-0 text-[13.5px] tabular-nums ${r.done ? "text-text" : "text-dim"}`}>{r.done ? `Done: ${r.done}` : target(r)}</span>
              </button>
              {open === r.exercise && (
                <Lift key={`${r.exercise}${r.done}`} row={r} busy={busy}
                  onSave={async (weight, reps) => { if (await send("log", { exercise: r.exercise, weight, reps })) setPicked(""); }}
                  onSwap={(to) => void send("swap", { from: r.exercise, to })} />
              )}
            </li>
          ))}
        </ul>
      )}
      {said}
      <div className="mt-3 flex flex-wrap gap-2">
        {today && <button className="btn text-[13px]" disabled={busy} onClick={() => void send("finish")}>Done for today</button>}
        {today && <button className="btn-ghost text-[13px]" disabled={busy} onClick={() => void send("skip")}>Skip this one</button>}
        {today && <button className="btn-ghost text-[13px]" disabled={busy} onClick={() => void send("pain")}>Something hurts</button>}
        {plan.hold && <button className="btn text-[13px]" disabled={busy} onClick={() => void send("cleared")}>A professional cleared {plan.person || "me"}</button>}
        {plan.over && <button className="btn-primary text-[13px]" disabled={busy} onClick={() => void send("again")}>Start it again</button>}
      </div>
      <details className="mt-3 border-t border-white/[0.06] pt-3 text-[13px] text-dim">
        <summary className="cursor-pointer">The whole plan</summary>
        <p className="mt-2">To {plan.goal}, {plan.days} day{plan.days === 1 ? "" : "s"} a week. {data.rule}</p>
        <p className="mt-2 text-faint">General training habits, not medical advice.</p>
        {plan.weeks.map((w) => (
          <details key={w.week} className="mt-2">
            <summary className="cursor-pointer text-text">Week {w.week}{w.easy ? ", easy" : ""}<span className="text-faint"> · stop with {w.effort} left</span></summary>
            <div className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {w.sessions.map((s, i) => (
                <div key={i} className="rounded-xl bg-white/[0.04] p-3">
                  <div className="font-medium text-text">{s.name}{s.done && <span className="text-faint"> · past</span>}</div>
                  {s.rows.map((r) => (
                    <div key={r.exercise} className="mt-1 flex gap-2">
                      <span className="min-w-0 flex-1">{title(r.exercise)}</span>
                      <span className="shrink-0 tabular-nums">{r.sets} × {r.reps}<span className="text-faint"> · {r.rest}</span></span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </details>
        ))}
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn text-[13px]" onClick={() => setForm(true)}>Make a new plan</button>
          {data.old && <button className="btn-ghost text-[13px]" disabled={busy} onClick={() => void send("old")}>Bring back the earlier one</button>}
          <button className="btn-ghost text-[13px]" disabled={busy} onClick={() => void send("end")}>Stop this plan</button>
        </div>
      </details>
    </div>
  );
}

function Lift({ row, busy, onSave, onSwap }: { row: PlanRow; busy: boolean; onSave: (weight: string, reps: string) => void; onSwap: (to: string) => void }) {
  const [weight, setWeight] = useState(row.weight ? String(row.weight) : "");
  const [reps, setReps] = useState("");
  const [swap, setSwap] = useState<string | null>(null);
  return (
    <div className="mt-2">
      <p className="text-[12.5px] text-faint">{effortLine(row)}{row.why && `. ${title(row.why)}`}.</p>
      <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); onSave(weight, reps); }}>
        {row.weight !== 0 && (
          <label className="w-24 text-[12px] text-faint">Weight (lb)
            <input className="input mt-1 text-[14px]" inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value)} />
          </label>
        )}
        <label className="min-w-[8rem] flex-1 text-[12px] text-faint">Reps of each set
          <input className="input mt-1 text-[14px]" value={reps} maxLength={60} placeholder={Array(row.sets).fill(row.reps).join(", ")} onChange={(e) => setReps(e.target.value)} />
        </label>
        <button className="btn-primary text-[13px]" disabled={busy || !reps.trim()}>Save</button>
        <button type="button" className="btn-ghost text-[13px]" onClick={() => setSwap(swap === null ? "" : null)}>Swap</button>
      </form>
      {swap !== null && (
        <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); onSwap(swap.trim()); setSwap(null); }}>
          <input className="input min-w-0 flex-1 text-[14px]" autoFocus value={swap} maxLength={40} aria-label={`Swap ${row.exercise} for`}
            placeholder="Another exercise, or leave it empty" onChange={(e) => setSwap(e.target.value)} />
          <button className="btn shrink-0 text-[13px]" disabled={busy}>Swap it</button>
        </form>
      )}
    </div>
  );
}

function PlanForm({ busy, onMake, onCancel }: { busy: boolean; onMake: (body: object) => void; onCancel: () => void }) {
  const [goal, setGoal] = useState("general");
  const [days, setDays] = useState(3);
  const [gear, setGear] = useState("");
  const [age, setAge] = useState("");
  const [limits, setLimits] = useState("");
  const [person, setPerson] = useState("");
  const [experienced, setExperienced] = useState(false);
  const flip = (c: string) => setGear(gear.includes(c) ? gear.replace(c, "") : gear + c);
  const chip = (on: boolean) => `chip tap py-1.5 text-[13px] ${on ? "chip-glow" : ""}`;
  return (
    <form className="mt-3 space-y-4" onSubmit={(e) => { e.preventDefault(); onMake({ goal, days, gear, age, limits, person, experienced }); }}>
      <div role="group" aria-label="Goal" className="flex flex-wrap gap-2">
        {GOALS.map(([key, label]) => <button key={key} type="button" aria-pressed={goal === key} className={chip(goal === key)} onClick={() => setGoal(key)}>{label}</button>)}
      </div>
      <div>
        <div className="mb-1.5 text-[12px] text-faint">Days a week</div>
        <div role="group" aria-label="Days a week" className="flex flex-wrap gap-2">
          {[1, 2, 3, 4, 5].map((n) => <button key={n} type="button" aria-pressed={days === n} className={chip(days === n)} onClick={() => setDays(n)}>{n}</button>)}
        </div>
      </div>
      <div>
        <div className="mb-1.5 text-[12px] text-faint">What there is to train with (none is fine)</div>
        <div role="group" aria-label="Equipment" className="flex flex-wrap gap-2">
          {GEAR.map(([key, label]) => <button key={key} type="button" aria-pressed={gear.includes(key)} className={chip(gear.includes(key))} onClick={() => flip(key)}>{label}</button>)}
        </div>
      </div>
      <div className="flex flex-wrap gap-3">
        <label className="min-w-[14rem] flex-[2] text-[12px] text-faint">Limits
          <input className="input mt-1 text-[14px]" value={limits} maxLength={200} placeholder="bad knee, no deadlifts" onChange={(e) => setLimits(e.target.value)} />
        </label>
        <label className="w-24 text-[12px] text-faint">Age
          <input className="input mt-1 text-[14px]" inputMode="numeric" value={age} maxLength={3} placeholder="optional" onChange={(e) => setAge(e.target.value)} />
        </label>
        <label className="min-w-[10rem] flex-1 text-[12px] text-faint">For somebody else?
          <input className="input mt-1 text-[14px]" value={person} maxLength={30} placeholder="Their name" onChange={(e) => setPerson(e.target.value)} />
        </label>
      </div>
      <label className="flex items-center gap-2 text-[13.5px]">
        <input type="checkbox" checked={experienced} onChange={(e) => setExperienced(e.target.checked)} /> Has lifted regularly for a year or more
      </label>
      <div className="flex gap-2">
        <button className="btn-primary text-[13px]" disabled={busy}>Make the plan</button>
        <button type="button" className="btn-ghost text-[13px]" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
