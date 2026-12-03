import { wdl } from "../clock";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useData } from "./useData";

type Item = { key: string; title: string; phase: string; status: string; minutes: number };
type Snap = { available: boolean; phases: string[]; items: Item[]; moved_in: string; days_in: number | null };
type Service = { kind: string; label: string; status: "confirmed" | "booked" | "needs_you" | "unknown"; line: string; on?: string | null };
type Runway = { services: Service[]; confirmed: number; needs_you: number; heard: number; connected: boolean };

const DOT: Record<Service["status"], string> = { confirmed: "bg-glow", booked: "bg-sky", needs_you: "bg-warn", unknown: "bg-white/20" };

/** Move-in week: from two days out, a countdown and what's left in the first phase, plus what the utility and
 * internet emails say. After move-in day it stays for the first week only while something is still open. */
export default function MoveInCard({ basil, onPlan }: { basil: Basil; onPlan: () => void }) {
  const { data } = useData<Snap>("/api/fresh-start", basil.version);
  const run = useData<Runway>("/api/movein/utilities", basil.version, 30 * 60000).data;
  if (!data?.available || !data.moved_in || data.days_in == null || data.days_in < -2 || data.days_in > 6) return null;
  const phase = data.phases[0];
  const left = data.items.filter((i) => i.phase === phase && i.status === "todo");
  const total = data.items.filter((i) => i.phase === phase).length;
  const services = run?.connected ? run.services : [];
  const servicesOpen = services.some((s) => s.status === "needs_you" || s.status === "unknown");
  if (data.days_in > 0 && left.length === 0 && !servicesOpen) return null; // the week's done: the card retires
  const daysTo = -data.days_in;
  const day = wdl(`${data.moved_in}T12:00`);
  const headline = daysTo === 0 ? "Move-in day. The house is yours." : daysTo === 1 ? `Move-in is tomorrow (${day})`
    : daysTo > 1 ? `Move-in ${day}, in ${daysTo} days` : `Day ${-daysTo} at the new place`;
  const minutes = left.reduce((s, i) => s + (i.minutes || 0), 0);
  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <div className="relative flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5 text-warm"><Icon name="home" size={12} /> Maple Ave</span>
        <span className="ml-auto text-[12px] text-faint">{total - left.length}/{total} of {phase.toLowerCase()} done</span>
      </div>
      <div className="deck-display relative mt-2 text-[22px] leading-snug">{headline}</div>
      {left.length === 0 ? (
        <p className="relative mt-2 text-sm text-glow">Everything for {phase.toLowerCase()} is done. Enjoy the place.</p>
      ) : (
        <>
          <ul className="relative mt-3 grid gap-1.5 sm:grid-cols-2">
            {left.slice(0, 6).map((i) => (
              <li key={i.key} className="flex items-center gap-2 text-[13.5px]">
                <span className="h-3.5 w-3.5 shrink-0 rounded-md border border-white/25" /> {i.title}
              </li>
            ))}
          </ul>
          <button onClick={onPlan} className="relative mt-3 text-[12px] text-faint hover:text-text">
            {left.length} left{minutes ? `, about ${Math.round(minutes / 5) * 5} minutes` : ""} · open the plan ›
          </button>
        </>
      )}
      {services.length > 0 && (
        <div className="relative mt-3 border-t border-white/[0.05] pt-2.5">
          <div className="text-[11px] uppercase tracking-wide text-faint">From your email</div>
          <ul className="mt-1 grid gap-1 sm:grid-cols-2">
            {services.map((s) => (
              <li key={s.kind} className={`flex items-start gap-2 text-[13px] leading-snug ${s.status === "unknown" ? "text-faint" : s.status === "needs_you" ? "text-warn" : "text-dim"}`}>
                <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${DOT[s.status]}`} /> {s.line}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
