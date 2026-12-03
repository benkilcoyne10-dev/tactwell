import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Bench = { model: string; load_s: number; read_tps: number; write_tps: number; total_s: number; sample: string; at: number };
type Model = { name: string; gb: number; params: string; family: string; current: boolean };
type Resp = { configured: boolean; current: string; models: Model[]; bench: Record<string, Bench>; error?: string };

/** Model hot-swap (Systems): the local models Ollama has, the one Basil's local brain uses, and "Test and switch":
 *  a short timed run first, so a model that can't answer (or won't fit in memory) is never switched to. */
export default function LocalModelPicker({ version }: { version: number }) {
  const { data, reload } = useData<Resp>("/api/brain/local/models", version, 5 * 60000);
  const [busy, setBusy] = useState("");
  if (!data || !data.configured) return null;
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
      <ul className="mt-2 flex flex-col gap-1.5">
        {data.models.map((m) => {
          const b = data.bench[m.name];
          return (
            <li key={m.name} className="flex min-w-0 items-center gap-2 text-[12.5px]">
              <span className={`dot shrink-0 ${m.current ? "bg-glow" : "bg-white/20"}`} />
              <span className="truncate">{m.name}</span>
              <span className="shrink-0 text-faint">{m.params} · {m.gb} GB{b ? ` · ${b.write_tps} tok/s` : ""}</span>
              {m.current ? <span className="chip chip-glow ml-auto shrink-0 py-0.5 text-[11px]">in use</span> : (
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
