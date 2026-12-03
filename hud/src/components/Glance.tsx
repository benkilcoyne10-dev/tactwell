import { NAME } from "../brand";
import { hm } from "../clock";
import { useEffect, useState } from "react";
import type { Basil } from "../useBasil";
import { glanceEvent } from "../lib";
import { CALENDAR_UNREAD } from "../truth";
import Icon from "./Icon";
import { LeafMark } from "./Orb";
import { useData } from "./useData";
import { useEscape } from "./useEscape";

type Feed = {
  calendar_error?: string;
  calendar: { provider: string | null; events: { title: string; start: string; end: string; all_day?: boolean; location?: string }[] };
  fresh: { next: { title: string; first_action: string } | null } | null;
  arriving?: { id: string; label: string; when: string; tone: string }[];
  heads_up?: { key: string; icon: string; text: string; urgent?: boolean }[];
};

/** Glance: the phone's one-second look (home-screen shortcut "Now"). Next event, next step, what's arriving,
 * and an urgent heads-up if there is one. Big type, nothing to scroll. Tap anywhere for the full HUD. */
export default function Glance({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  useEscape(onClose);
  const { data } = useData<Feed>("/api/today", basil.version, 60000);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 30000); return () => window.clearInterval(id); }, []);
  const demo = data?.calendar.provider === "fixture";
  const ev = data && !demo ? glanceEvent(data.calendar.events, now) : null;
  const step = data?.fresh?.next;
  const pkg = (data?.arriving ?? []).slice(0, 2);
  const urgent = (data?.heads_up ?? []).find((h) => h.urgent);
  const row = "flex items-start gap-4 border-t border-white/[0.06] py-5";
  return (
    <div className="fixed inset-0 z-50 flex flex-col overflow-hidden bg-ink px-6 pb-8 pt-[max(24px,env(safe-area-inset-top))]"
      onClick={onClose} role="dialog" aria-label="Glance">
      <div className="flex items-center gap-2.5">
        <LeafMark size={26} />
        <span className="font-mono text-[15px] text-dim">{hm(now)}</span>
        {/* its click reaches the whole view's, which closes; this gives a keyboard something to press */}
        <button type="button" autoFocus className="-mr-2 ml-auto rounded-lg px-2 py-2 text-[12px] text-faint">tap for {NAME}</button>
      </div>
      {!data ? <p className="mt-10 text-dim">Reaching {NAME}…</p> : (
        <div className="mt-6 flex flex-col">
          {urgent && (
            <div className="mb-4 flex items-center gap-3 rounded-2xl border border-warn/30 bg-warn/[0.07] px-4 py-3 text-[17px] text-warn">
              <Icon name={urgent.icon} size={20} /> {urgent.text}
            </div>
          )}
          <div className={row}>
            <Icon name="calendar" size={24} className="mt-1 shrink-0 text-glow" />
            <div className="min-w-0">
              <div className={`text-[13px] uppercase tracking-[0.14em] ${ev?.live ? "text-glow" : "text-faint"}`}>{ev ? ev.when : "Calendar"}</div>
              <div className="mt-1 line-clamp-3 text-[26px] font-semibold leading-tight">{ev ? ev.title : demo ? "Calendar not connected" : data.calendar_error ? CALENDAR_UNREAD : "Nothing else today"}</div>
              {ev?.location && <div className="mt-1 truncate text-[15px] text-dim">{ev.location}</div>}
            </div>
          </div>
          {step && (
            <div className={row}>
              <Icon name="walk" size={24} className="mt-1 shrink-0 text-glow" />
              <div className="min-w-0">
                <div className="text-[13px] uppercase tracking-[0.14em] text-faint">Next step</div>
                <div className="mt-1 line-clamp-3 text-[22px] leading-snug">{step.first_action}</div>
              </div>
            </div>
          )}
          {pkg.length > 0 && (
            <div className={row}>
              <Icon name="package" size={24} className="mt-1 shrink-0 text-warm" />
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="text-[13px] uppercase tracking-[0.14em] text-faint">Arriving</div>
                {pkg.map((p) => (
                  <div key={p.id} className="flex items-baseline gap-3 text-[18px]">
                    <span className="min-w-0 flex-1 truncate">{p.label}</span>
                    <span className="shrink-0 text-[15px] text-dim">{p.when}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
