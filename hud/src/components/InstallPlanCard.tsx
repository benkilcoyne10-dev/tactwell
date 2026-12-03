import { useState } from "react";
import { post } from "../api";
import Icon from "./Icon";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Item = { key: string; name: string; step: string; state: string; needs: string[] };
type Plan = { items: Item[]; next: Item | null; installed: number; total: number };

const DOT: Record<string, string> = {
  installed: "bg-glow", ready: "bg-warm", waiting: "bg-white/40", "maybe here": "bg-sky", "on the way": "bg-white/15",
};

/** The install order for the Black Friday gear (Plan page): what's ready next and its one step, then everything in
 *  order with where it stands. "It's here" and "Installed" are the user's taps; deliveries mark boxes "maybe here". */
export default function InstallPlanCard({ version }: { version: number }) {
  const { data, reload } = useData<Plan>("/api/installplan", version, 10 * 60000);
  const [busy, setBusy] = useState("");
  if (!data) return null;
  const mark = async (key: string, body: Record<string, boolean>) => {
    setBusy(key);
    try { await post(`/api/installplan/${key}`, body); } catch (e) { toast((e as Error).message, { tone: "warn" }); }
    finally { setBusy(""); await reload(); }
  };
  const n = data.next;
  return (
    <section className="panel" aria-label="Install order">
      <TileHead icon="tasks" hue="sky" title="Install order">
        <span className="text-[12px] text-faint">{data.installed} of {data.total} installed</span>
      </TileHead>
      {n && (
        <div className="mt-3 rounded-2xl bg-white/[0.03] p-3 ring-1 ring-glow/25">
          <div className="text-[12px] font-semibold text-glow">Ready next</div>
          <div className="mt-0.5 text-[15px] font-semibold">{n.name}</div>
          <p className="mt-1 text-[13px] leading-snug text-dim">{n.step}</p>
          <button className="btn-primary mt-2.5 py-1.5 text-[12.5px]" disabled={!!busy} onClick={() => void mark(n.key, { installed: true })}>
            Installed
          </button>
        </div>
      )}
      <ol className="mt-3 flex flex-col gap-1.5">
        {data.items.map((it, i) => (
          <li key={it.key} className="flex min-w-0 items-center gap-2 text-[12.5px]">
            <span className="num w-4 shrink-0 text-right text-faint">{i + 1}</span>
            <span className={`dot shrink-0 ${DOT[it.state] ?? "bg-white/15"}`} />
            <span className={`truncate ${it.state === "installed" ? "text-dim line-through" : ""}`}>{it.name}</span>
            <span className="ml-auto shrink-0 text-faint">{it.state === "waiting" && it.needs.length ? `after ${it.needs[0]}` : it.state}</span>
            {(it.state === "on the way" || it.state === "maybe here") && (
              <button className="btn-ghost shrink-0 text-[12px]" disabled={!!busy} onClick={() => void mark(it.key, { here: true })}>
                <Icon name="package" size={13} /> It's here
              </button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
