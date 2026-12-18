import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Bench = { model: string; load_s: number; read_tps: number; write_tps: number; total_s: number; sample: string; at: number };
type Model = { name: string; gb: number; params: string; family: string; current: boolean; refused?: boolean; tools?: boolean };
type Offer = { tier: number; label: string; model: string; gb: number | null };
type Resp = {
  configured: boolean; current: string; models: Model[]; bench: Record<string, Bench>; error?: string;
  tier?: number | null; recommend?: Offer;
};

/** Model hot-swap (Systems): the local models Ollama has, the one Basil's local brain uses, and "Test and switch":
 *  a short timed run first, so a model that can't answer (or won't fit in memory) is never switched to. It also
 *  offers the model recommended for this PC's tier; nothing downloads until the owner presses Download. */
export default function LocalModelPicker({ version }: { version: number }) {
  const { data, reload } = useData<Resp>("/api/brain/local/models", version, 5 * 60000);
  const [busy, setBusy] = useState("");
  if (!data || !data.configured) return null;
  const offer = data.recommend;
  const missing = offer && !data.models.some((m) => m.name === offer.model || m.name === `${offer.model}:latest`);
  const download = async (o: Offer) => {
    setBusy(o.model);
    try {
      await post("/api/brain/local/pull", { model: o.model });
      toast(`Downloading ${o.model}. It shows up here when it's done.`, { tone: "done" });
    } catch (e) {
      toast((e as Error).message || "The download didn't start", { tone: "warn" });
    } finally {
      setBusy("");
    }
  };
  const pick = async (m: Model) => {
    setBusy(m.name);
    try {
      const r = await post<{ current: string; bench: Bench }>("/api/brain/local/model", { model: m.name });
      toast(`The local brain runs on ${r.current} now (${r.bench.write_tps} tokens a second)`, { tone: "done" });
    } catch (e) {
      toast((e as Error).message || "The switch didn't happen", { tone: "warn" });
    } finally {
      setBusy("");
      await reload();
    }
  };
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Local model</span>
        <span className="ml-auto truncate text-[11.5px] text-faint">{data.current}</span>
      </div>
      {data.error && <p className="mt-2 text-[12px] text-warn">{data.error}</p>}
      {offer && missing && (
        <div className="mt-2 flex min-w-0 items-center gap-2 text-[12.5px]">
          <span className="truncate">Recommended for this PC ({offer.label}): {offer.model}</span>
          {offer.gb ? <span className="shrink-0 text-faint">{offer.gb} GB</span> : null}
          <button className="btn-ghost ml-auto shrink-0 text-[12px]" disabled={!!busy} onClick={() => void download(offer)}>
            {busy === offer.model ? "Starting…" : "Download"}
          </button>
        </div>
      )}
      <ul className="mt-2 flex flex-col gap-1.5">
        {data.models.map((m) => {
          const b = data.bench[m.name];
          return (
            <li key={m.name} className="flex min-w-0 items-center gap-2 text-[12.5px]">
              <span className={`dot shrink-0 ${m.current ? "bg-glow" : "bg-white/20"}`} />
              <span className="truncate">{m.name}</span>
              <span className="shrink-0 text-faint">{m.params} · {m.gb} GB{b ? ` · ${b.write_tps} tok/s` : ""}</span>
              {m.refused ? <span className="chip ml-auto shrink-0 py-0.5 text-[11px]">never used</span>
                : m.tools === false && !m.current ? <span className="chip ml-auto shrink-0 py-0.5 text-[11px]">chat only</span>
                : m.current ? <span className="chip chip-glow ml-auto shrink-0 py-0.5 text-[11px]">in use</span> : (
                <button className="btn-ghost ml-auto shrink-0 text-[12px]" disabled={!!busy} onClick={() => void pick(m)}>
                  {busy === m.name ? "Testing…" : "Test and switch"}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-[11.5px] leading-snug text-faint">
        A switch runs a short test first; a model that can't answer isn't switched to. On this laptop a test takes a
        minute or two.
      </p>
    </div>
  );
}
