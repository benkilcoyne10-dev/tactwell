import { NAME } from "../brand";
import { md } from "../clock";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Step = { key: string; label: string; date: string; done: string; status: "done" | "due" | "late" | "ahead" };
type Lead = { id: number; name: string; start: string; day: number | null; ends: string; steps: Step[]; over: boolean };
type Feed = { open: Lead[]; closed: number; joined: number; conversion: number | null };

const short = (d: string) => md(`${d}T12:00`);
const TONE: Record<Step["status"], string> = { done: "chip-glow", due: "chip-warm", late: "chip-warn", ahead: "" };

/** Two-week coaching trials: each lead's day 3 check-in and day 10 conversation, tap to tick one off. */
export default function Trials({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Feed>("/api/trials", basil.version, 10 * 60000);
  const leads = data?.open ?? [];
  const tick = (lead: Lead, step: Step) => void post(`/api/trials/${lead.id}/done`, { step: step.key })
    .then(() => { toast(`${lead.name}: ${step.label} done`, { tone: "done" }); void reload(); })
    .catch((e: Error) => toast(e.message, { tone: "warn" }));
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-3">Trials</div>
      {leads.length === 0 && (
        <p className="text-sm text-dim">When someone starts a two-week trial, tell {NAME} ("Alex starts a trial Monday") and their
          day 3 check-in and day 10 conversation show here on the right days.</p>
      )}
      <ul className="flex flex-col divide-y divide-white/5">
        {leads.map((l) => (
          <li key={l.id} className="py-2 first:pt-0 last:pb-0">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-[14px]">{l.name}</span>
              <span className="text-[12px] text-faint">{l.over ? `ended ${short(l.ends)}` : `day ${l.day} of 14 · ends ${short(l.ends)}`}</span>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {l.steps.map((s) => (
                <button key={s.key} type="button" disabled={s.status === "done"} onClick={() => tick(l, s)}
                  className={`chip py-0.5 text-[11px] ${TONE[s.status]}`}
                  title={s.status === "done" ? `Done ${short(s.done)}` : "Tap when it's done"}>
                  {s.status === "done" ? "✓ " : ""}{s.label} · {short(s.date)}
                </button>
              ))}
            </div>
          </li>
        ))}
      </ul>
      {!!data?.closed && (
        <div className="mt-3 text-[12px] text-faint">
          {data.joined} of {data.closed} finished trial{data.closed === 1 ? "" : "s"} joined
        </div>
      )}
    </div>
  );
}
