import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Choice = { id: string; name: string };
type Pulse = {
  on: boolean; desk: string; accent: string; door: string; lead_min: number; cooldown_s: number;
  quiet: boolean; why_off?: string; choices?: Choice[]; last?: { cue?: string; room?: string };
};

const CUES = [
  { id: "meeting", label: "Meeting cue" },
  { id: "on_air", label: "On-air" },
  { id: "whisper", label: "Approval whisper" },
] as const;

/** Home card: Room Pulse is off until you turn it on. Preview pulses the demo or live bulbs, then puts them back. */
export default function RoomPulse({ version }: { version: number }) {
  const { data, reload } = useData<Pulse>("/api/room-pulse", version, 4000);
  const [busy, setBusy] = useState("");
  const choices = data?.choices ?? [];

  const save = async (patch: Record<string, unknown>) => {
    setBusy("save");
    try {
      await post("/api/room-pulse", patch);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't save Room Pulse", { tone: "warn" });
    } finally {
      reload();
      setBusy("");
    }
  };

  const preview = async (cue: string) => {
    setBusy(cue);
    try {
      await post("/api/room-pulse/preview", { cue });
      toast(cue === "restore" ? "Bulbs restored" : "Pulse finished; bulbs restored", { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't run that pulse", { tone: "warn" });
    } finally {
      reload();
      setBusy("");
    }
  };

  return (
    <div className="panel">
      <div className="mb-3 flex items-center gap-2">
        <span className="label">Room Pulse</span>
        <span className="text-xs text-faint">ambient light telemetry · off until you turn it on</span>
        <button className="switch ml-auto" role="switch" aria-checked={!!data?.on} data-on={!!data?.on}
          aria-label="Room Pulse" disabled={!data || !!busy}
          onClick={() => void save({ on: !data?.on })} />
      </div>
      <p className="text-[12.5px] text-dim">
        The desk bulb cues a meeting a few minutes ahead, the door bulb holds a calm amber while you are
        in focus or a call, and the accent bulb whispers once when something waits for your yes. Each cue
        snapshots the bulb and puts it back. Quiet hours and a cooldown keep it from nagging. Lights only.
      </p>
      {data && (
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          {(["desk", "accent", "door"] as const).map((role) => (
            <label key={role} className="text-[11.5px] text-faint">
              {role}
              <select className="mt-1 w-full rounded-lg border border-white/10 bg-ink/60 px-3 py-2 text-[13px] text-text"
                aria-label={`${role} bulb`} value={data[role]} disabled={!!busy}
                onChange={(e) => void save({ [role]: e.target.value })}>
                {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                {!choices.some((c) => c.id === data[role]) && <option value={data[role]}>{data[role]}</option>}
              </select>
            </label>
          ))}
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {CUES.map((c) => (
          <button key={c.id} disabled={!data?.on || !!busy} onClick={() => void preview(c.id)}
            className="rounded-xl border border-edge bg-raised px-3 py-2 text-sm hover:border-glow/40 disabled:opacity-50">
            {c.label}
          </button>
        ))}
        <button disabled={!!busy} onClick={() => void preview("restore")}
          className="rounded-xl border border-edge bg-raised px-3 py-2 text-sm hover:border-glow/40 disabled:opacity-50">
          Restore
        </button>
      </div>
      <p className="mt-3 text-xs text-faint">
        {!data ? "Checking Room Pulse…"
          : !data.on ? (data.why_off || "Off until you turn it on.")
          : data.quiet ? "Quiet hours: automatic cues wait; preview still works."
          : data.last?.cue ? `Last cue: ${data.last.cue}${data.last.room ? ` on ${data.last.room.replace("_", " ")}` : ""}.`
          : `Watching. Meeting lead ${data.lead_min} min, cooldown ${data.cooldown_s}s.`}
      </p>
    </div>
  );
}
