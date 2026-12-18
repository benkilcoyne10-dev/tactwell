import { useState } from "react";
import { post } from "../api";
import { hm } from "../clock";
import { eventTitle, ofCount } from "../lib";
import { firstThing } from "../winddown";
import Icon from "./Icon";
import Ring from "./Ring";
import { toast } from "./Toasts";
import { useData } from "./useData";

type One = { mission: string; move: string; why: string; status: string; minutes: number };
type Card = { one: One | null; focus: { active: boolean; label?: string } | null };

/** The one thing (HUD 2.0, GYMAX's hero card): across every mission, the single most important move right now, its
 *  pace as a ring when the reason has one ("1 of 4 days"), and a full-width 25-minute focus start.
 *  Hidden while a focus block runs (the tunnel shows it) and when no mission has a move. */
export default function MissionOneThing({ version, events }: { version: number; events: { title: string; start: string; all_day?: boolean }[] }) {
  const { data, reload } = useData<Card>("/api/onething", version, 5 * 60000);
  const [busy, setBusy] = useState(false);
  const [anyway, setAnyway] = useState(false); // still up and wants the work card
  if (data?.focus?.active) return null;
  const first = anyway ? null : firstThing(events, new Date());
  if (first) {
    return (
      <section className="deck-card p-5" aria-label="First thing">
        <span className="text-[13px] font-semibold text-dim">First thing {new Date().getHours() >= 21 ? "tomorrow" : "this morning"}</span>
        <h2 className="mt-2 text-[25px] font-semibold leading-tight tracking-[-0.03em]">{eventTitle(first.title)}</h2>
        <p className="mt-1 text-[14px] text-dim">{hm(new Date(first.start))}</p>
        {data?.one && <button className="mt-3 text-[12.5px] text-faint hover:text-text" onClick={() => setAnyway(true)}>Still working? Show the one thing</button>}
      </section>
    );
  }
  if (!data?.one) return null;
  const one = data.one;
  const pace = ofCount(one.why);
  const behind = one.status === "at risk" || one.status === "behind";
  const start = async () => {
    setBusy(true);
    try { await post("/api/onething/start"); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't start focus", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  return (
    <section className="deck-card deck-card-glow p-5" aria-label="The one thing">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="icon-tile icon-tile-sm hue-basil"><Icon name="target" size={14} /></span>
        <span className="shrink-0 text-[13px] font-semibold text-glow">The one thing</span>
        <span className={`chip ml-auto min-w-0 ${behind ? "chip-warn" : ""}`} title={one.mission}><span className="truncate">{one.mission}</span>{behind && <span className="shrink-0">· behind</span>}</span>
      </div>
      <div className="mt-3.5 flex items-center gap-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-[25px] font-semibold leading-tight tracking-[-0.03em]">{one.move}</h2>
          {one.why && <p className="mt-1 text-[13.5px] leading-snug text-dim">{one.why}</p>}
        </div>
        {pace && (
          <Ring value={pace.done} max={pace.of} size={64} stroke={6} color={behind ? "var(--color-warn)" : "var(--color-glow)"}
            label={`${pace.done} of ${pace.of}`}>
            <span className="num text-[17px] leading-none">{pace.done}<span className="text-[12px] text-faint">/{pace.of}</span></span>
          </Ring>
        )}
      </div>
      <button className="btn-primary mt-4 w-full py-3 text-[15px]" disabled={busy} onClick={() => void start()}>
        <Icon name="focus" size={16} /> Start {one.minutes} min
      </button>
    </section>
  );
}
