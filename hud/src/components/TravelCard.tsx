import { hm, wdl } from "../clock";
import { useEffect, useMemo, useState } from "react";
import { placeName, tripSteps, type TripEv } from "../lib";
import Icon from "./Icon";
import FlightArc from "./FlightArc";
import { toast } from "./Toasts";
import { useData } from "./useData";

const clock = (ms: number) => hm(ms);
function until(ms: number) {
  if (ms <= 0) return "now";
  const m = Math.round(ms / 60000);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h ${String(m % 60).padStart(2, "0")}m` : `${Math.floor(h / 24)}d ${h % 24}h`;
}

/** The trip as milestones, for a flight in the next 36 hours (connections included). */
export function useTrip(events: TripEv[]) {
  return useMemo(() => tripSteps(events.map((e) => ({ ...e, location: placeName(e.location ?? "") })), Date.now()), [events]);
}

/** JARVIS-style travel day: the itinerary with boarding times and the connection's length, a live countdown
 * to the next milestone, the confirmation code to hand a kiosk (tap to copy), and the weather where he lands. */
export default function TravelCard({ events, version = 0 }: { events: TripEv[]; version?: number }) {
  const trip = useTrip(events);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 30000); return () => window.clearInterval(id); }, []);
  if (!trip) return null;
  const { steps, code } = trip;
  const next = steps.find((s) => s.at > now);
  const first = steps[0].at, last = steps[steps.length - 1].at;
  const pct = Math.max(0, Math.min(1, (now - first) / Math.max(1, last - first)));
  const day = new Date(first).toDateString() === new Date(now).toDateString() ? "Today"
    : wdl(first);
  const copy = () => void navigator.clipboard?.writeText(code).then(() => toast(`Copied ${code}`, { tone: "done" }), () => undefined);

  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <div className="relative flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="deck-eyebrow flex items-center gap-1.5 text-sky"><Icon name="send" size={12} /> Travel · {day}</span>
        {code && (
          // the record locator a check-in kiosk or an agent asks for, one tap from the clipboard
          <button className="chip py-0.5 font-mono text-[12px] tracking-[0.12em] hover:brightness-125" onClick={copy}
            title="Your confirmation code (tap to copy)" aria-label={`Confirmation code ${code}, tap to copy`}>
            {code}
          </button>
        )}
        {next && (
          <span className="ml-auto text-[13px] text-dim">
            <span className="text-text">{next.label}</span> in <span className="deck-display text-[18px] text-sky">{until(next.at - now)}</span>
          </span>
        )}
      </div>
      <div className="relative mt-4 h-1 rounded-full bg-white/[0.06]">
        <div className="absolute inset-y-0 left-0 rounded-full bg-sky/80" style={{ width: `${pct * 100}%` }} />
      </div>
      <FlightArc version={version} now={new Date(now)} />
      <ol className="relative mt-4 grid gap-3 sm:grid-cols-[repeat(auto-fit,minmax(140px,1fr))]">
        {steps.map((s, i) => {
          const done = s.at <= now;
          const isNext = s === next;
          return (
            <li key={i} className={`rounded-xl border p-3 transition-colors ${isNext ? "border-sky/40 bg-sky/[0.07]" : "border-white/[0.06]"} ${done ? "opacity-50" : ""}`}>
              <div className="font-mono text-[12px] text-faint">{clock(s.at)}</div>
              <div className="mt-0.5 text-[13.5px] leading-snug">{done ? "✓ " : ""}{s.label}</div>
              {s.sub && <div className="mt-0.5 text-[11.5px] leading-snug text-faint">{s.sub}</div>}
            </li>
          );
        })}
      </ol>
      <LandingLine version={version} />
    </div>
  );
}

/** The weather where the trip ends, at the hour he lands (only asked for while a trip is on the card). */
function LandingLine({ version }: { version: number }) {
  const { data } = useData<{ line: string }>("/api/trip/landing", version, 30 * 60000);
  if (!data?.line) return null;
  return (
    <p className="relative mt-3 flex items-start gap-2 text-[12.5px] leading-snug text-dim">
      <Icon name="cloud" size={14} className="mt-0.5 shrink-0 text-sky" /> {data.line}
    </p>
  );
}
