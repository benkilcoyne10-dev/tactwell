import { NAME } from "../brand";
import { useState } from "react";
import { del, post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Entry = { id: string; thing: string; room: string; place: string; size: string; part: string; note: string; changed: string; bought?: string; warranty?: string };
type Manual = { rooms: { room: string; entries: Entry[] }[]; count: number; said?: string };

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/** "to Mar 2028"; amber inside the last 60 days, grey once ended (hud/research/home-inventory). */
function Warranty({ end }: { end: string }) {
  const at = new Date(`${end}T23:59:59`);
  const left = (at.getTime() - Date.now()) / 86_400_000;
  if (left < 0) return <span className="chip text-faint">warranty ended {at.getFullYear()}</span>;
  if (left <= 60) return <span className="chip text-amber-300">warranty to {day(end)}</span>;
  return <span className="chip">warranty to {at.toLocaleDateString(undefined, { month: "short", year: "numeric" })}</span>;
}

/** Say it once, in your words: "the furnace filter is 16x25x1". Grouped by room; Basil answers from it instantly. */
export default function HouseManual({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Manual>("/api/house/manual", basil.version);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  if (!data) return <div className="panel h-32 animate-pulse" />;
  const add = async () => {
    if (!draft.trim()) return;
    setBusy(true);
    try {
      const out = await post<Manual>("/api/house/manual", { sentence: draft });
      if (out.said) toast(out.said, { icon: "home", tone: "done" });
      setDraft("");
      await reload();
    } catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const remove = async (e: Entry) => {
    try { await del(`/api/house/manual/${e.id}`); await reload(); }
    catch (err) { toast((err as Error).message || "Couldn't remove that", { tone: "warn" }); }
  };
  return (
    <div className="panel">
      <div className="flex items-baseline gap-2">
        <span className="label flex-1">House manual</span>
        <span className="text-[12px] text-faint">{data.count ? `${data.count} saved · ask “where's the shutoff?”` : "ask “where's the shutoff?”"}</span>
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <input aria-label="House manual entry" className="input min-w-0 flex-1" value={draft} disabled={busy}
          placeholder="the water shutoff is in the basement by the heater" onChange={(e) => setDraft(e.target.value)} />
        <button className="btn btn-primary" type="submit" disabled={busy || !draft.trim()}>Save</button>
      </form>
      {data.count === 0 ? (
        <div className="mt-2 text-[13px] text-faint">Nothing yet. Say it to {NAME} or type it here: “breaker 12 is the kitchen”, “the dryer warranty ends March 2028”.</div>
      ) : (
        <div className="mt-2 space-y-2">
          {data.rooms.map((r) => (
            <div key={r.room}>
              <div className="text-[12px] font-semibold text-faint">{r.room}</div>
              <ul className="divide-y divide-white/[0.05]">
                {r.entries.map((e) => (
                  <li key={e.id} className="group flex items-start gap-2 py-1.5">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1 text-[14px]">
                        <span className="capitalize">{e.thing}</span>
                        {e.size && <span className="chip">{e.size}</span>}
                        {e.part && <span className="chip">{e.part}</span>}
                        {e.changed && <span className="chip">changed {day(e.changed)}</span>}
                        {e.warranty && <Warranty end={e.warranty} />}
                      </div>
                      {e.place && <div className="text-[12px] text-dim">{e.place}</div>}
                    </div>
                    <button className="btn-ghost px-1.5 text-[12px] text-faint opacity-60 group-hover:opacity-100" aria-label={`Remove ${e.thing}`}
                      onClick={() => void remove(e)}>×</button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      <div className="mt-1 text-[11px] text-faint">No passwords, codes or street address: {NAME} reads these aloud.</div>
    </div>
  );
}
