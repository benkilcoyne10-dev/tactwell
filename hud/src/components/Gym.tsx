import { hm } from "../clock";
import { useState } from "react";
import { post } from "../api";
import GymGlance from "./GymGlance";
import WorkoutLog from "./WorkoutLog";
import type { Basil } from "../useBasil";
import { useAction, useData } from "./useData";

type Session = { id: number; client: string; event_title: string; started: string; ended: string | null; duration_min: number | null; status: string; end_reason: string | null };
type GymData = { active: Session | null; sessions: Session[]; stats: { days: number; sessions: number; minutes: number; by_client: Record<string, { sessions: number; minutes: number }> } };

/** Home gym: motion during a booked client slot starts a session; it ends itself when the room goes quiet. */
export default function Gym({ basil }: { basil: Basil }) {
  const gym = useData<GymData>("/api/gym/sessions?days=30", basil.version, 15000);
  const act = useAction();
  const [glance, setGlance] = useState(false);
  const g = gym.data;
  return (
    <div className="space-y-3">
      <WorkoutLog version={basil.version} />
      <div className={`panel ${g?.active ? "border-glow" : ""}`}>
        <div className="flex items-center">
          <span className="label">Right now</span>
          <button className="btn ml-auto px-3 py-1 text-xs" onClick={() => setGlance(true)} title="Clock, set timer, current lift and last session in huge type">Gym glance</button>
        </div>
        {glance && <GymGlance basil={basil} onClose={() => setGlance(false)} />}
        {g?.active ? (
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
            <span className="text-glow">Live: {g.active.client}</span>
            <span className="text-dim">since {hm(g.active.started)}</span>
            <button className="btn ml-auto" onClick={() => void act.run(() => post(`/api/gym/sessions/${g.active!.id}/end`).then(() => gym.reload()))}>End session</button>
          </div>
        ) : (
          <p className="mt-2 text-sm text-dim">No session running. Motion in the gym during a booked slot starts one.</p>
        )}
      </div>
      <div className="grid grid-cols-3 gap-3">
        <div className="panel"><div className="label">Sessions (30d)</div><div className="text-2xl">{g?.stats.sessions ?? 0}</div></div>
        <div className="panel"><div className="label">Minutes</div><div className="text-2xl">{Math.round(g?.stats.minutes ?? 0)}</div></div>
        <div className="panel"><div className="label">Clients</div><div className="text-2xl">{Object.keys(g?.stats.by_client ?? {}).length}</div></div>
      </div>
      <div className="panel">
        <span className="label">Log</span>
        <table className="mt-2 w-full text-sm">
          <thead className="text-left text-xs text-dim"><tr><th>Client</th><th>Started</th><th>Minutes</th><th>Ended by</th></tr></thead>
          <tbody>
            {(g?.sessions ?? []).map((s) => (
              <tr key={s.id} className="border-t border-edge">
                <td className="py-1">{s.client}</td>
                <td>{new Date(s.started).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</td>
                <td>{s.duration_min != null ? Math.round(s.duration_min) : "…"}</td>
                <td className="text-dim">{s.end_reason ?? s.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {act.error && <p className="text-xs text-bad">{act.error}</p>}
    </div>
  );
}
