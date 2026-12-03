import Icon from "./Icon";
import { useData } from "./useData";

type Prep = {
  active: boolean; client?: string; stage?: string; goal?: string; weeks_in?: number | null; starts?: string; ends?: string;
  in_min?: number; under_way?: boolean; next?: string; notes?: { day: string; text: string }[];
  last_session?: { day: string; minutes: number | null; notes: string; lifts: string[] } | null;
};

/** Half an hour before a coaching session: who it is, their goal, how the last session went, what's next. */
export default function SessionPrepCard({ version }: { version: number }) {
  const { data } = useData<Prep>("/api/client/prep", version, 60000);
  if (!data?.active || !data.client) return null;
  const last = data.last_session;
  return (
    <section className="deck-card deck-card-glow p-5" aria-label={`Session prep: ${data.client}`}>
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="gym" size={12} /> Session prep</span>
        <span className="ml-auto text-[12px] text-faint">
          {data.under_way ? `on now, until ${data.ends}` : `${data.starts} · in ${data.in_min} min`}
        </span>
      </div>
      <h2 className="deck-display mt-2 text-[22px] leading-snug">{data.client}</h2>
      <p className="mt-1 text-[13px] text-dim">
        {data.goal ? `Goal: ${data.goal}` : "No goal written down yet"}
        {data.weeks_in != null ? ` · week ${data.weeks_in + 1}` : data.stage === "trial" ? " · trial" : ""}
      </p>
      {data.next && (
        <div className="mt-3 flex gap-3 rounded-xl border border-glow/15 bg-glow/[0.06] p-3">
          <Icon name="walk" size={16} className="mt-0.5 shrink-0 text-glow" />
          <p className="text-[13.5px] leading-relaxed">{data.next}</p>
        </div>
      )}
      {last && (
        <div className="mt-3 text-[13px]">
          <p className="text-faint">Last session · {last.day}{last.minutes ? ` · ${last.minutes} min` : ""}</p>
          {last.notes && <p className="mt-0.5">{last.notes}</p>}
          {last.lifts.length > 0 && <p className="mt-0.5 text-dim">{last.lifts.join(" · ")}</p>}
        </div>
      )}
      {(data.notes?.length ?? 0) > 0 && (
        <ul className="mt-3 space-y-1 text-[12.5px] text-dim">
          {data.notes!.map((n, i) => <li key={i}><span className="text-faint">{n.day?.slice(5)}</span> {n.text}</li>)}
        </ul>
      )}
    </section>
  );
}
