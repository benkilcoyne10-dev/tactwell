import { useState } from "react";
import { post } from "../api";
import { NAME } from "../brand";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Speaker = { key: string; name: string; muted: boolean; off_ms?: number | null; behind_ms?: number | null };
type Surround = {
  available: boolean; on: boolean; running: boolean; error: string;
  lag_ms: number; lag_measured_at: number | null; speakers: Speaker[];
};

/** Surround sound on the PC: the switch, who is playing, how far out each speaker is, and a line-up button. */
export default function SurroundCard({ version }: { version: number }) {
  const { data, reload } = useData<Surround>("/api/surround", version, 5000);
  const [busy, setBusy] = useState(false);
  if (!data?.available) return null;
  const run = async (path: string, body: Record<string, unknown>) => {
    setBusy(true);
    try {
      const r = await post<{ ok: boolean; said: string }>(path, body);
      toast(r.said, { tone: r.ok ? "done" : "warn" });
    } catch (e) { toast((e as Error).message || `Couldn't reach ${NAME}`, { tone: "warn" }); }
    finally { setBusy(false); await reload(); }
  };
  const off = (s: Speaker) => s.muted ? "muted" : s.off_ms != null ? `${Math.abs(s.off_ms).toFixed(0)} ms off`
    : s.behind_ms != null ? `${s.behind_ms.toFixed(0)} ms behind` : "";
  const measured = data.lag_measured_at
    ? `measured ${new Date(data.lag_measured_at * 1000).toLocaleDateString([], { month: "short", day: "numeric" })}`
    : "not measured";
  return (
    <section className="panel" aria-label="Surround">
      <TileHead icon="speaker" hue="violet" title="Surround">
        <button className="chip py-0.5 text-[12px]" disabled={busy} aria-pressed={data.on}
          onClick={() => void run("/api/surround", { on: !data.on })}>
          {data.on ? "On" : "Off"}
        </button>
      </TileHead>
      {data.error && <p className="mt-2 text-[12.5px] text-warn">{data.error}</p>}
      {data.speakers.length > 0 && (
        <ul className="mt-2 space-y-1 text-[13px]">
          {data.speakers.map((s) => (
            <li key={s.key} className="flex gap-2">
              <span className="truncate text-dim">{s.name}</span>
              <span className="ml-auto shrink-0 font-mono text-[11.5px] text-faint">{off(s)}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-[11.5px] text-faint">Edifier delay {data.lag_ms.toFixed(0)} ms, {measured}</p>
      <button className="btn-ghost mt-2 text-[12.5px]" disabled={busy}
        onClick={() => void run("/api/surround/timing", { lineup: true })}>
        Line up the speakers
      </button>
    </section>
  );
}
