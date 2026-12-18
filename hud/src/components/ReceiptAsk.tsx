import { useState } from "react";
import { api } from "../api";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Pending = { id: string; target: number; unit: string; due: string; said: string; baseline: number };

/** "Hold you to it?": a number the user just committed to in chat ("three workouts by Sunday"). Kept, Basil checks the
 *  real count the morning after the deadline and says how it went, plainly. Only the latest ask shows. */
export default function ReceiptAsk({ version }: { version: number }) {
  const { data, reload } = useData<{ pending: Pending[] }>("/api/receipts", version);
  const [busy, setBusy] = useState(false);
  const p = (data?.pending ?? []).slice(-1)[0];
  if (!p) return null;
  const by = new Date(`${p.due}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
  const answer = async (hold: boolean) => {
    setBusy(true);
    try {
      await api(`/api/receipts/${encodeURIComponent(p.id)}`, { method: "POST", json: { hold } });
      if (hold) toast(`Holding you to ${p.target} ${p.unit} by ${by}`, { tone: "done" });
      await reload();
    } catch (e) {
      toast((e as Error).message, { tone: "alert" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex gap-3 pl-9 animate-rise">
      <div className="deck-card flex max-w-[88%] flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2.5">
        <Icon name="target" size={15} className="shrink-0 text-glow" />
        <span className="min-w-0 flex-1 text-[13.5px] leading-snug">
          <span className="text-dim">Hold you to it? </span>
          <span className="font-medium text-text">{p.target} {p.unit} by {by}</span>
          <span className="block text-[12px] text-faint">The real count is {p.baseline} now; I'll check the morning after.</span>
        </span>
        <span className="flex shrink-0 gap-1.5">
          <button className="btn btn-primary px-3 py-1.5 text-[12.5px]" disabled={busy} onClick={() => void answer(true)}>Hold me to it</button>
          <button className="btn btn-ghost px-3 py-1.5 text-[12.5px]" disabled={busy} onClick={() => void answer(false)}>No</button>
        </span>
      </div>
    </div>
  );
}
