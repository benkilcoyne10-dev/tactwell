import { NAME } from "../brand";
import { signaturePace } from "../reviewActions";
import type { Basil } from "../useBasil";
import { useFlags } from "./FlagSwitch";
import ForumPrep from "./ForumPrep";
import { useData } from "./useData";

export type WarRoomData = {
  filing: { days_left: number; passed?: boolean; due: string; window_open: boolean; forms: { filed: number; total: number }; clerk: { answered: number; total: number } } | null;
  signatures: { collected: number; target: number | null; min: number | null; max: number | null; per_day: number; under: boolean; over_max: boolean; sprint: string; status?: string } | null;
  volunteers: { in: number; by_help: Record<string, number>; waiting: { id: number; name: string; days: number }[]; line: string } | null;
  issues: { total: number; top: { issue: string; count: number; rising: boolean }[]; owed: number; late: number } | null;
  dates: { title: string; date: string; days_left?: number }[];
  moves: string[];
  said: string;
};

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

function Tile({ label, big, sub, warn }: { label: string; big: string; sub?: string; warn?: boolean }) {
  return (
    <div className="rounded-xl border border-edge bg-raised p-3">
      <div className="text-[10.5px] uppercase tracking-[0.14em] text-faint">{label}</div>
      <div className={`mt-1 font-mono text-[22px] leading-none tabular-nums ${warn ? "text-warn" : "text-text"}`}>{big}</div>
      {sub && <div className="mt-1.5 text-[11.5px] leading-snug text-dim">{sub}</div>}
    </div>
  );
}

/** The campaign war room: the school board run on one screen (filing countdown, signatures against the target,
 *  volunteers, what voters raise, campaign dates and the next three moves), all from /api/warroom. A part with no
 *  data says so; nothing is guessed. Opened from the school board mission in Mission Control. */
export default function WarRoom({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  const { data } = useData<WarRoomData>("/api/warroom", basil.version, 5 * 60000);
  const flags = useFlags(basil.version);
  if (!data) return <div className="deck-card h-48 animate-pulse" />;
  const { filing: f, signatures: s, volunteers: v, issues: i } = data;
  const goal = s ? s.target ?? s.min : null;
  const pct = s && goal ? Math.min(100, Math.round((s.collected / goal) * 100)) : 0;
  const minAt = s && goal && s.min && s.target ? Math.round((s.min / goal) * 100) : null;
  return (
    <section className="deck-card deck-card-glow space-y-4 p-5 animate-rise" aria-label="Campaign war room">
      <div className="flex items-baseline justify-between gap-3">
        <div className="deck-eyebrow text-glow">Campaign war room</div>
        <button className="text-[11.5px] text-faint hover:text-text" onClick={onClose}>Close</button>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Tile label="To file" big={f ? (f.passed ? "Passed" : f.days_left ? plural(f.days_left, "day") : "Today") : "-"}
          sub={f ? `Jan 5, 5 PM · ${f.forms.filed}/${f.forms.total} forms` : "No candidacy kit yet"} warn={!!f && f.days_left <= 7} />
        <Tile label="Signatures" big={s ? `${s.collected}${goal ? `/${goal}` : ""}` : "-"}
          sub={s ? (goal ? signaturePace(s, goal) : "No target until the clerk gives the range") : "No sheets logged"}
          warn={!!s && (s.under || s.over_max)} />
        <Tile label="Volunteers" big={v ? String(v.in) : "-"}
          sub={v ? (v.waiting.length ? `${v.waiting.length} waiting on a reply` : Object.entries(v.by_help).map(([h, n]) => `${n} ${h}`).join(" · ") || "in") : "None logged"}
          warn={!!v && v.waiting.length > 0} />
        <Tile label="Voter talks" big={i ? String(i.total) : "-"}
          sub={i ? (i.late ? `${plural(i.late, "call-back")} late` : i.top[0] ? `Top: ${i.top[0].issue}` : "") : "None logged"} warn={!!i && i.late > 0} />
      </div>

      {s && goal ? (
        <div>
          <div className="relative h-2 overflow-hidden rounded-full bg-white/[0.06]" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
            aria-label={`${s.collected} of ${goal} signatures`}>
            <div className={`h-full rounded-full ${s.under ? "bg-warn" : "bg-glow"}`} style={{ width: `${pct}%` }} />
            {minAt !== null && minAt < 100 && <span className="absolute inset-y-0 w-px bg-white/40" style={{ left: `${minAt}%` }} title={`${s.min} required`} />}
          </div>
          {s.sprint && <p className="mt-1.5 text-[12px] text-dim">{s.sprint}</p>}
        </div>
      ) : null}

      {data.moves.length > 0 && (
        <div className="rounded-lg bg-raised px-3 py-2.5">
          <div className="text-[10.5px] uppercase tracking-[0.14em] text-faint">Next three moves</div>
          <ol className="mt-1.5 space-y-1.5">
            {data.moves.map((m, n) => (
              <li key={m} className="flex gap-3 text-[13.5px]"><span className="font-mono text-faint">{n + 1}</span><span className="text-text">{m}</span></li>
            ))}
          </ol>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <div className="text-[10.5px] uppercase tracking-[0.14em] text-faint">What voters raise</div>
          {i?.top.length ? (
            <ul className="mt-1.5 flex flex-wrap gap-1.5 text-[12px]">
              {i.top.map((t) => (
                <li key={t.issue} className={`chip ${t.rising ? "text-glow" : ""}`} title={t.rising ? "Rising in the last two weeks" : undefined}>
                  {t.issue} · {t.count}{t.rising ? " ↑" : ""}
                </li>
              ))}
            </ul>
          ) : <p className="mt-1.5 text-[12.5px] text-faint">No conversations logged yet. Tell {NAME} what someone said at the door.</p>}
        </div>
        <div>
          <div className="text-[10.5px] uppercase tracking-[0.14em] text-faint">Dates ahead</div>
          {data.dates.length ? (
            <ul className="mt-1.5 space-y-1 text-[12.5px]">
              {data.dates.map((d) => (
                <li key={d.title + d.date} className="flex justify-between gap-3">
                  <span className="truncate text-text">{d.title}</span>
                  <span className="shrink-0 font-mono tabular-nums text-faint">{d.days_left != null ? `${d.days_left} d` : d.date}</span>
                </li>
              ))}
            </ul>
          ) : <p className="mt-1.5 text-[12.5px] text-faint">No campaign dates on the key dates list.</p>}
        </div>
      </div>

      {flags.on("23-forum-and-debate-prep") && <ForumPrep version={basil.version} />}

      <p className="text-[11px] text-faint">From the signature log, supporters, voter talks and key dates. Say "{NAME}, war room" for the spoken version.</p>
    </section>
  );
}
