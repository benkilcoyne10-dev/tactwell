import { hm, wmd } from "../clock";
import { useEffect, useState } from "react";
import { del, post } from "../api";
import { timerLabel } from "../lib";
import type { Basil } from "../useBasil";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { useEscape } from "./useEscape";

type Last = { day: string; sets: string[]; top: string; top_weight: number; top_reps: number; volume: number };
type Lifts = { exercise: string | null; live?: boolean; today: string[]; last: Last | null; beat: boolean | null;
  exercises_today: { exercise: string; sets: number }[]; day: string;
  next?: { text: string; why: string; last: string } | null };
type Timer = { id: number; label: string; due_at: number; left_s: number };
type Room = { timers: Timer[]; session?: { client: string } | null };

const title = (s: string) => s.replace(/\b\w/g, (c) => c.toUpperCase());
const dayLabel = (iso: string) => wmd(`${iso}T12:00`);

/** Gym glance: readable from ten feet. Pure black, white type, one accent: the clock, the set timer, the exercise
 * you're on and last session's numbers for it. Log a set with two big fields; tap the X to leave. */
export default function GymGlance({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  useEscape(onClose);
  const lifts = useData<Lifts>("/api/gym/lifts", basil.version, 15000);
  const room = useData<Room>("/api/rooms/gym", basil.version, 15000);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [weight, setWeight] = useState("");
  const [reps, setReps] = useState("");
  const [exercise, setExercise] = useState("");
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now() / 1000), 500); return () => window.clearInterval(id); }, []);
  const l = lifts.data;
  const ex = exercise || l?.exercise || "";
  const timers = (room.data?.timers ?? []).map((t) => ({ ...t, left: t.due_at - now })).filter((t) => t.left > -3)
    .sort((a, b) => a.left - b.left);
  const timer = timers[0];

  // "bench 3x8 at 185" typed in the exercise field logs all three sets at once
  const shorthand = /\d/.test(exercise) && !reps;
  const log = async () => {
    try {
      await post("/api/gym/lifts", shorthand ? { text: exercise } : { exercise: ex, weight: Number(weight || 0), reps: Number(reps) });
      setReps(""); setExercise("");
      await lifts.reload();
    } catch (e) { toast((e as Error).message || "That set didn't save", { tone: "warn" }); }
  };
  const undo = async () => {
    try { await del("/api/gym/lifts/last"); await lifts.reload(); toast("Last set removed", { tone: "done" }); }
    catch (e) { toast((e as Error).message, { tone: "warn" }); }
  };

  return (
    <div className="fixed inset-0 z-[80] flex flex-col overflow-y-auto bg-black px-5 pb-6 pt-[max(16px,env(safe-area-inset-top))] text-white" role="dialog" aria-label="Gym glance">
      <div className="flex items-center gap-3">
        <span className="text-[14px] font-semibold uppercase tracking-[0.2em] text-white/60">Gym</span>
        {room.data?.session && <span className="text-[14px] text-glow">with {room.data.session.client}</span>}
        <button className="ml-auto rounded-full p-3 text-white/70 active:bg-white/10" onClick={onClose} aria-label="Leave gym glance"><Icon name="close" size={26} /></button>
      </div>

      <div className="font-mono text-[clamp(64px,18vw,180px)] font-semibold leading-none tabular-nums">
        {hm(now * 1000)}
      </div>

      {timer && (
        <div className={`mt-3 font-mono text-[clamp(48px,13vw,140px)] font-semibold leading-none tabular-nums ${timer.left <= 10 ? "text-warn" : "text-glow"}`} aria-live="polite">
          {timer.left <= 0 ? "GO" : timerLabel(timer.left)}
          <span className="ml-3 align-middle font-sans text-[clamp(16px,3vw,28px)] font-normal text-white/60">{timer.label}</span>
        </div>
      )}

      <div className="mt-6 border-t border-white/15 pt-5">
        {!l && lifts.error ? (
          <CouldntLoad what="your sets" retry={() => void lifts.reload()} />
        ) : !l?.exercise && !exercise ? (
          <p className="text-[clamp(20px,4vw,34px)] text-white/70">No sets logged yet. Log your first one below and the exercise, today's sets and last session's numbers show up here.</p>
        ) : (
          <>
            <div className="text-[clamp(34px,8vw,84px)] font-bold leading-tight">{title(ex)}</div>
            <div className="mt-2 text-[clamp(26px,6vw,60px)] font-semibold leading-tight tabular-nums">
              {ex === l?.exercise && l.today.length ? l.today.join("  ") : <span className="text-white/50">first set</span>}
              {ex === l?.exercise && l.beat && <span className="ml-3 text-glow">▲ beat last time</span>}
            </div>
            <div className="mt-3 text-[clamp(20px,4.5vw,44px)] leading-snug text-white/75 tabular-nums">
              {ex === l?.exercise && l.last
                ? <>Last {dayLabel(l.last.day)}: top <span className="font-semibold text-white">{l.last.top}</span> · {l.last.sets.join("  ")}</>
                : "No earlier session of this one."}
            </div>
            {ex === l?.exercise && l.next && (
              <div className="mt-3 text-[clamp(20px,4.5vw,44px)] leading-snug tabular-nums" title={l.next.why}>
                <span className="text-white/60">Next time </span><span className="font-semibold text-glow">{l.next.text}</span>
                <div className="text-[clamp(14px,2.6vw,24px)] text-white/50">{l.next.why}</div>
              </div>
            )}
          </>
        )}
      </div>

      <form className="mt-auto flex flex-wrap items-end gap-3 pt-6" onSubmit={(e) => { e.preventDefault(); void log(); }}>
        <label className="flex min-w-[10rem] flex-1 flex-col text-[13px] uppercase tracking-[0.14em] text-white/50">exercise
          <input value={exercise} onChange={(e) => setExercise(e.target.value)} placeholder={l?.exercise ? title(l.exercise) : "Bench press"}
            className="mt-1 rounded-xl border border-white/25 bg-black px-3 py-3 text-[22px] normal-case tracking-normal text-white" />
        </label>
        <label className="flex w-28 flex-col text-[13px] uppercase tracking-[0.14em] text-white/50">lb
          <input inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value)} placeholder="0"
            className="mt-1 rounded-xl border border-white/25 bg-black px-3 py-3 text-[26px] text-white tabular-nums" />
        </label>
        <label className="flex w-24 flex-col text-[13px] uppercase tracking-[0.14em] text-white/50">reps
          <input inputMode="numeric" value={reps} onChange={(e) => setReps(e.target.value)} placeholder="5"
            className="mt-1 rounded-xl border border-white/25 bg-black px-3 py-3 text-[26px] text-white tabular-nums" />
        </label>
        <button type="submit" disabled={!shorthand && (!ex || !(Number(reps) > 0))}
          className="rounded-xl bg-glow px-6 py-3.5 text-[22px] font-bold text-black disabled:opacity-40">Log set</button>
        {l?.today.length ? <button type="button" onClick={() => void undo()} className="rounded-xl border border-white/25 px-4 py-3.5 text-[16px] text-white/70">Undo</button> : null}
      </form>
    </div>
  );
}
