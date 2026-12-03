import { useState } from "react";
import { post } from "../api";
import FocusRing from "./FocusRing";
import Icon from "./Icon";
import type { FocusState } from "./RadialMenu";
import { toast } from "./Toasts";

/** While a focus block runs, Today narrows to the one step, the countdown ring and a "park a thought" box.
 *  Parked thoughts stay out of sight until the block ends, then they're filed through the brain dump.
 *  Everything else is one tap away ("Show everything"); the tunnel ends with the block. */
export default function FocusTunnel({ focus, onShowAll, onChange }: {
  focus: FocusState & { parked?: number }; onShowAll: () => void; onChange: () => void;
}) {
  const [thought, setThought] = useState("");
  const [busy, setBusy] = useState(false);
  const park = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = thought.trim();
    if (!text) return;
    setBusy(true);
    try {
      await post("/api/focus/park", { text });
      setThought("");
      toast("Parked. It'll be waiting when the block ends.", { icon: "focus", tone: "done" });
      onChange();
    } catch (err) {
      toast((err as Error).message || "Couldn't park that", { tone: "warn" });
    } finally {
      setBusy(false);
    }
  };
  const end = async () => {
    try {
      const out = await post<FocusState & { parked?: string[] }>("/api/focus/stop");
      const n = out.parked?.length ?? 0;
      toast([out.summary || "Focus over", n ? `${n} parked thought${n === 1 ? "" : "s"} filed` : ""].filter(Boolean).join(" · "),
        { icon: "focus", tone: "done" });
    } catch { toast("Couldn't end focus", { tone: "warn" }); }
    onChange();
  };
  return (
    <section className="deck-card flex flex-col items-center gap-4 p-6 text-center animate-rise" aria-label="Focus tunnel">
      <span className="deck-eyebrow">Focus</span>
      {focus.start && focus.until && (
        <FocusRing start={focus.start} until={focus.until} size={148} stroke={7} label onDone={onChange} />
      )}
      <p className="max-w-md text-[17px] font-medium leading-snug">{focus.label || "One thing at a time"}</p>
      {focus.pick_up && <p className="max-w-md text-[12.5px] leading-snug text-dim">{focus.pick_up}</p>}
      <form className="flex w-full max-w-md gap-2" onSubmit={park}>
        <input className="input flex-1" value={thought} onChange={(e) => setThought(e.target.value)} maxLength={500}
          placeholder="Park a thought for later" aria-label="Park a thought" />
        <button className="btn" disabled={busy || !thought.trim()}>Park</button>
      </form>
      {(focus.parked ?? 0) > 0 && (
        <p className="text-[11px] text-faint">{focus.parked} parked, filed when the block ends</p>
      )}
      <div className="flex gap-2">
        <button className="btn-ghost text-xs" onClick={onShowAll}><Icon name="tasks" size={12} className="mr-1 inline" />Show everything</button>
        <button className="btn-ghost text-xs" onClick={() => void end()}>End focus</button>
      </div>
    </section>
  );
}
