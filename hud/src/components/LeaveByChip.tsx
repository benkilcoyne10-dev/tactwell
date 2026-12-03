import { eventTitle } from "../lib";
import Icon from "./Icon";
import { useData } from "./useData";

type Next = { key: string; event: string; place: string; minutes: number; snow: boolean; leave_by: string; in_min: number };
type Plan = { event: string; wake: string; rows: { at: string; label: string }[] };

/** "Leave by 4:38 for Basketball at Northside High" as a tile: the time big, from the drive times the user told Basil, ten
 *  more in snow. Above it, from 5 PM before an early start, the morning counted back to wake-up. */
export default function LeaveByChip({ version }: { version: number }) {
  const data = useData<{ next: Next[]; plan?: Plan }>("/api/leaveby", version, 60000).data;
  const n = data?.next[0];
  const p = data?.plan;
  const soon = n && n.in_min <= 15;
  return (
    <>
      {p && (
        <div className="deck-card p-3">
          <span className="block truncate text-[12px] font-medium text-faint">Wake for {eventTitle(p.event)}</span>
          <span className="num block text-[30px]">{p.wake}</span>
          {p.rows.map((r) => (
            <div key={r.at + r.label} className="flex items-baseline gap-3">
              <span className="num w-20 shrink-0 text-[12px] text-faint">{r.at}</span>
              <span className="min-w-0 flex-1 truncate">{eventTitle(r.label)}</span>
            </div>
          ))}
        </div>
      )}
      {n && (
        <div className={`deck-card flex min-h-[68px] w-full items-center gap-3 p-3 ${soon ? "deck-card-glow" : ""}`} role="status"
          title={`${n.place} is ${n.minutes} minutes away${n.snow ? "; snow or ice in the forecast, so ten more" : ""}`}>
          <span className={`icon-tile ${soon ? "hue-basil" : "hue-sky"}`}><Icon name="walk" size={16} /></span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[12px] font-medium text-faint">For {eventTitle(n.event)}</span>
            <span className="num block text-[17px]">{n.in_min <= 0 ? "Leave now" : `Leave by ${n.leave_by}`}</span>
          </span>
          <span className="chip shrink-0">{n.minutes} min{n.snow ? " + snow" : ""}</span>
        </div>
      )}
    </>
  );
}
