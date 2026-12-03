import { useState } from "react";
import { wd, wmd } from "../clock";
import { api, post } from "../api";
import { timeAgo } from "../lib";
import type { Basil } from "../useBasil";
import { TileHead } from "./Tile";
import { useAction, useData } from "./useData";
import { EMPTY } from "../empty";
import Fresh from "./Fresh";
import Streaks from "./Streaks";
import { SERIES, scoreColor } from "../tokens";
import { garminChip, reasonChips, seriesStats, verdict, weekTotals, type Tone } from "../health";
import { weekChange } from "../truth";

type Day = Record<string, number | string | null> & { date: string };
type Body = {
  weeks: { weight_lb: number | null }[]; latest: { weight_lb: number }; when: string; chip: string; tiles: string[][];
};
type Summary = {
  date: string;
  latest: Record<string, number | string | null> | null;
  baseline_7d: Record<string, number | null>;
  readiness: { score: number | null; label: string; reasons: string[] };
  food: { yesterday: Record<string, number>; today: Record<string, number> };
  workouts_7d: { date: string; start: string; kind: string; duration_min: number | null; avg_hr: number | null }[];
  history?: Day[];
  sleep_debt?: { debt_h: number; usual_h: number; text: string; nights: { date: string; hours: number; delta: number }[] } | null;
  body?: Body | null;
  note: string;
  demo?: boolean;
  garmin?: { at: number; ok: boolean; days?: number; workouts?: number; error?: string } | null;
  energy_map?: Record<"deep_work" | "training", { hours: string | null; why: string }>;
  injury_watch?: {
    areas: { area: string; state: "flag" | "pain_up" | "quiet" | "need"; week?: number; before?: number; text: string }[];
    load: { week_min: number; usual_min: number } | null;
    note: string;
  };
  recovery?: { buttons: [string, string, boolean][]; note: string };
};

const fmtSleep = (v: number) => `${Math.floor(v)}h ${String(Math.round((v % 1) * 60)).padStart(2, "0")}m`;

// key, label, unit, colour, higher-is-better, how to print it
const METRICS: [string, string, string, string, boolean, (v: number) => string][] = [
  ["sleep_hours", "Sleep", "", SERIES.sleep, true, fmtSleep],
  ["sleep_score", "Sleep score", "", SERIES.sleep, true, (v) => String(Math.round(v))],
  ["hrv", "HRV", "ms", SERIES.hrv, true, (v) => String(Math.round(v))],
  ["resting_hr", "Resting HR", "bpm", SERIES.resting_hr, false, (v) => String(Math.round(v))],
  ["body_battery", "Body battery", "", SERIES.body_battery, true, (v) => String(Math.round(v))],
  ["steps", "Steps", "", SERIES.steps, true, (v) => Math.round(v).toLocaleString()],
];

/** A 14-day line with a soft fill and the latest point marked. Days with no data break the line. */
function Spark({ values, color }: { values: (number | null)[]; color: string }) {
  const nums = values.filter((v): v is number => v != null);
  if (nums.length < 2) return <div className="h-9 text-[10.5px] leading-9 text-faint">trend after a few days</div>;
  const lo = Math.min(...nums), hi = Math.max(...nums), span = hi - lo || 1;
  const w = 120, h = 36;
  const x = (i: number) => (values.length === 1 ? w : (i / (values.length - 1)) * w);
  const y = (v: number) => h - 3 - ((v - lo) / span) * (h - 6);
  const runs: [number, number][][] = [];
  let run: [number, number][] = [];
  values.forEach((v, i) => {
    if (v == null) { if (run.length) runs.push(run); run = []; } else run.push([x(i), y(v)]);
  });
  if (run.length) runs.push(run);
  const last = runs[runs.length - 1][runs[runs.length - 1].length - 1];
  const id = `spark-${color.slice(1)}`;
  return (
    <div className="relative h-9 w-full">
    <svg viewBox={`0 0 ${w} ${h}`} className="absolute inset-0 h-full w-full overflow-visible" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.28" /><stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {runs.map((pts, i) => {
        const line = pts.map(([px, py], j) => `${j ? "L" : "M"}${px.toFixed(1)},${py.toFixed(1)}`).join("");
        return (
          <g key={i}>
            {pts.length > 1 && <path d={`${line}L${pts[pts.length - 1][0]},${h}L${pts[0][0]},${h}Z`} fill={`url(#${id})`} />}
            <path d={line} fill="none" stroke={color} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round"
              vectorEffect="non-scaling-stroke" />
          </g>
        );
      })}
    </svg>
      {/* the latest point, outside the stretched SVG so it stays round */}
      <span className="absolute h-[6px] w-[6px] -translate-x-1/2 -translate-y-1/2 rounded-full"
        style={{ left: `${(last[0] / w) * 100}%`, top: `${(last[1] / h) * 100}%`, background: color }} />
    </div>
  );
}

const TONE_TEXT: Record<Tone, string> = { good: "text-glow", warn: "text-warn", neutral: "text-dim" };

/** Lowest, average and highest of a tile's 14 days, shown when the tile is opened. */
function Stats({ values, fmt }: { values: (number | null)[]; fmt: (v: number) => string }) {
  const s = seriesStats(values);
  if (!s) return null;
  return (
    <div className="grid grid-cols-3 gap-2 border-t border-edge pt-2 text-center">
      {([["Low", s.min], ["Avg", s.avg], ["High", s.max]] as const).map(([k, v]) => (
        <div key={k}><div className="num text-[15px]">{fmt(v)}</div><div className="text-[11px] text-faint">{k} · 14 d</div></div>
      ))}
    </div>
  );
}

function ReadinessGauge({ score, label }: { score: number | null; label: string }) {
  const len = Math.PI * 52; // half-circle gauge
  const pct = score == null ? 0 : Math.max(0, Math.min(1, score / 100));
  const color = scoreColor(score);
  return (
    <div className="relative h-[88px] w-[132px] shrink-0">
      <svg viewBox="0 0 132 76" className="absolute inset-x-0 top-0" aria-hidden="true">
        <path d="M14 70 A52 52 0 0 1 118 70" fill="none" stroke="rgba(255,255,255,0.07)" strokeWidth="11" strokeLinecap="round" />
        <path d="M14 70 A52 52 0 0 1 118 70" fill="none" stroke={color} strokeWidth="11" strokeLinecap="round"
          strokeDasharray={len} strokeDashoffset={len * (1 - pct)}
          style={{ transition: "stroke-dashoffset 1s ease" }} />
      </svg>
      <div className="absolute inset-x-0 bottom-0 text-center">
        <div className="deck-display text-[30px] leading-none">{score ?? "–"}</div>
        <div className="mt-1 text-[11px] text-faint">{label}</div>
      </div>
    </div>
  );
}

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** One number in a raised box, its label and a quiet line under it. */
function Fact({ value, label, sub, warn }: { value: string; label: string; sub?: string; warn?: boolean }) {
  return (
    <div className="rounded-xl bg-raised px-3 py-2">
      <div className={`num text-[22px] leading-none ${warn ? "text-warn" : ""}`}>{value}</div>
      <div className="mt-1 text-[11px] text-dim">{label}</div>
      {sub && <div className="text-[11px] tabular-nums text-faint">{sub}</div>}
    </div>
  );
}

/** Body trend: 7-day averages of weight and body composition over eight weeks. No daily readings, and no colour
 * for up or down: which way is good is the user's call. */
function BodyTrend({ body }: { body: Body }) {
  return (
    <div className="deck-card p-5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="deck-eyebrow">Body · weekly average</span>
        <span className="text-xs text-faint">{body.when}</span>
      </div>
      <div className="my-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="num text-[26px] leading-none">{body.latest.weight_lb.toFixed(1)}<span className="ml-1 text-xs text-faint">lb</span></span>
        {body.chip && <span className="chip tabular-nums">{body.chip}</span>}
      </div>
      <Spark values={body.weeks.map((w) => w.weight_lb)} color={SERIES.steps} />
      <div className="mt-3 grid grid-cols-2 gap-2">
        {body.tiles.map(([label, value, sub]) => <Fact key={label} label={label} value={value} sub={sub} />)}
      </div>
    </div>
  );
}

/** Injury watch: pain this week against the three weeks before, beside training minutes. Amber only when both rose. */
function InjuryWatch({ watch }: { watch: NonNullable<Summary["injury_watch"]> }) {
  const rows = watch.areas.filter((a) => a.state === "flag" || a.state === "pain_up");
  if (!rows.length) return null;
  const flag = rows.some((a) => a.state === "flag");
  const tiles: [string, string, string][] = rows.map((a) => [cap(`${a.area} pain, 0–10`), String(a.week), `was ${a.before}`]);
  if (watch.load) tiles.push(["Training, minutes", String(watch.load.week_min), `usual ${watch.load.usual_min}`]);
  return (
    <div className="deck-card p-5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="deck-eyebrow">Injury watch</span>
        <span className={`chip ${flag ? "chip-warn" : ""}`}>{flag ? "Both up" : "Pain up"}</span>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
        {tiles.map(([label, now, was]) => <Fact key={label} value={now} label={label} sub={was} warn={flag} />)}
      </div>
      <p className="mt-2 text-xs text-faint">Last 7 days against the 3 weeks before. {watch.note}</p>
    </div>
  );
}

/** Energy map: the hours his own history shows for deep work and training, once there's enough to say. */
function EnergyHours({ map }: { map: NonNullable<Summary["energy_map"]> }) {
  const rows = ([["Deep work", map.deep_work], ["Usual training", map.training]] as const).filter(([, v]) => v.hours);
  if (!rows.length) return null;
  return (
    <div className="deck-card p-5">
      <span className="deck-eyebrow">Your hours</span>
      <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {rows.map(([label, v]) => <Fact key={label} value={v.hours!} label={label} sub={v.why} />)}
      </div>
    </div>
  );
}

/** Sleep, recovery, training and food: today's numbers, where they're heading, and a rough readiness read. */
/** Sleep debt: the last seven nights against his own usual, one bar per night (a line marks the usual). */
function SleepDebt({ debt }: { debt: NonNullable<Summary["sleep_debt"]> }) {
  const top = Math.max(debt.usual_h + 1.5, ...debt.nights.map((n) => n.hours)) || 9;
  const behind = debt.debt_h >= 0.5;
  return (
    <div className="deck-card p-5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="deck-eyebrow">Sleep debt</span>
        <span className="text-xs text-faint">usual {fmtSleep(debt.usual_h)}</span>
      </div>
      <p className={`mt-1.5 text-[15px] leading-snug ${behind ? "text-warn" : ""}`}>
        {cap(debt.text)}.
      </p>
      <div className="relative mt-3 flex h-16 items-end gap-1.5" role="img"
        aria-label={`Last ${debt.nights.length} nights: ${debt.nights.map((n) => fmtSleep(n.hours)).join(", ")}`}>
        <div className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/25"
          style={{ bottom: `${(debt.usual_h / top) * 100}%` }} />
        {debt.nights.map((n) => (
          <div key={n.date} className="flex flex-1 flex-col items-center gap-1" title={`${n.date}: ${fmtSleep(n.hours)}`}>
            <div className={`w-full rounded-t-md ${n.delta < -0.25 ? "bg-warn/70" : "bg-sleep/70"}`}
              style={{ height: `${Math.max(4, (n.hours / top) * 64)}px` }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex gap-1.5 text-center tabular-nums text-[10px] text-faint">
        {debt.nights.map((n) => <span key={n.date} className="flex-1">{new Date(`${n.date}T12:00`).toLocaleDateString([], { weekday: "narrow" })}</span>)}
      </div>
    </div>
  );
}

type ExportPreview = {
  id: string; source: string; days: number; workouts: number; first: string | null; last: string | null; notes: string[];
};

/** Apple Health or WHOOP: pick the file, read what is in it, and only then write it. */
function ExportImport({ onDone }: { onDone: () => unknown }) {
  const act = useAction();
  const [found, setFound] = useState<ExportPreview | null>(null);
  const [saved, setSaved] = useState("");
  return (
    <div className="mt-4">
      <p className="mb-2">An Apple Health export (export.zip) or a WHOOP export (.zip or .csv). Read on this PC only.</p>
      <input aria-label="Import an Apple Health or WHOOP export" type="file" accept=".zip,.xml,.csv" className="text-sm"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = ""; // the same file can be chosen again
          if (!file) return;
          setFound(null);
          setSaved("");
          void act.run(() => api<ExportPreview>(`/api/health/export/preview?name=${encodeURIComponent(file.name)}`,
            { method: "POST", body: file }).then(setFound));
        }} />
      {found && (
        <div className="mt-2 text-sm text-dim">
          <p>
            {found.source === "whoop" ? "WHOOP" : "Apple Health"}: days: {found.days}, workouts: {found.workouts}
            {found.first && ` (${found.first} to ${found.last})`}
          </p>
          <ul className="mt-1 list-disc pl-4 text-xs text-faint">{found.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          <div className="mt-2 flex gap-2">
            <button className="btn text-xs" onClick={() => void act.run(() =>
              post("/api/health/export/apply", { id: found.id }).then(() => {
                setSaved("Imported.");
                setFound(null);
                return onDone();
              }))}>Import these</button>
            <button className="btn btn-ghost text-xs" onClick={() => setFound(null)}>Cancel</button>
          </div>
        </div>
      )}
      {saved && <p className="mt-2 text-sm">{saved}</p>}
      {act.error && <p className="mt-2 text-bad">{act.error}</p>}
    </div>
  );
}

export default function Health({ basil }: { basil: Basil }) {
  const health = useData<Summary>("/api/health/summary", basil.version);
  const act = useAction();
  const [importing, setImporting] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [more, setMore] = useState<Record<string, boolean>>({});
  const toggle = (k: string) => setMore((m) => ({ ...m, [k]: !m[k] }));
  const h = health.data;
  const history = h?.history ?? [];
  const asOf = h?.latest?.date
    ? wmd(`${h.latest.date}T12:00`) : "";
  const score = h?.readiness.score ?? null;
  const chips = reasonChips(h?.readiness.reasons);
  const workouts = h?.workouts_7d ?? [];
  const week = weekTotals(workouts);
  const sync = garminChip(h?.garmin, (ts) => timeAgo(ts));
  const dim = h?.demo ? "opacity-60" : "";

  return (
    <div className="space-y-4">
      {h?.demo && (
        <div className="flex flex-wrap items-center gap-2 rounded-2xl bg-warn/[0.07] px-4 py-3 text-sm">
          <span className="chip chip-warn">Sample data</span>
          <span className="text-dim">Not yours: sign in to Garmin or import a file.</span>
        </div>
      )}

      {/* the hero: the gauge, a one-word verdict, and up to three reasons as chips */}
      <div className={`deck-card deck-card-glow flex flex-wrap items-center gap-5 p-5 ${dim}`}>
        <ReadinessGauge score={score} label="readiness" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="deck-eyebrow">{asOf || "Readiness"}</span>
            <Fresh at={health.updatedAt} error={health.error} />
          </div>
          <div className="mt-1 text-[26px] font-semibold leading-tight" style={{ color: scoreColor(score) }}>{verdict(score)}</div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {score != null && chips.length === 0 && <span className="chip">Nothing unusual</span>}
            {chips.map((c) => (
              <span key={c.label} className="chip gap-1">
                <span>{c.label}</span>
                {c.arrow && <span className={TONE_TEXT[c.tone]}>{c.arrow}</span>}
                {c.value && <span className="tabular-nums text-[11px] text-dim">{c.value}</span>}
              </span>
            ))}
          </div>
          {h?.note && (
            <button className="mt-2 text-xs text-faint underline underline-offset-2" onClick={() => toggle("note")}>
              {more.note ? h.note : "More"}
            </button>
          )}
        </div>
      </div>

      {h?.recovery && (
        <div className="flex flex-wrap gap-2">
          {h.recovery.buttons.map(([tag, label, on]) => (
            <button key={tag} aria-pressed={on} className={on ? "chip chip-glow" : "chip"}
              onClick={() => act.run(() => post("/api/health/recovery", { tag, on: !on }).then(health.reload))}>
              {on && "✓ "}{label}
            </button>
          ))}
          <p className="w-full text-xs text-dim">{act.error || h.recovery.note}</p>
        </div>
      )}

      {h?.injury_watch && <InjuryWatch watch={h.injury_watch} />}
      {h?.sleep_debt && !h.demo && <SleepDebt debt={h.sleep_debt} />}

      {/* six tiles: the number, its change against his week under it, the 14-day line; tap for low / avg / high */}
      <div className={`grid grid-cols-2 gap-3 lg:grid-cols-3 ${dim}`}>
        {METRICS.map(([key, label, unit, color, higherBetter, fmt]) => {
          const raw = h?.latest?.[key];
          const value = raw == null || raw === "" ? null : Number(raw);
          const base = h?.baseline_7d?.[key];
          const delta = weekChange(value, base, key === "steps" && h?.latest?.date === h?.date);
          const good = delta == null ? null : (delta >= 0) === higherBetter;
          const series = history.map((d) => (d[key] == null ? null : Number(d[key])));
          const isOpen = open === key;
          return (
            <button key={key} type="button" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : key)}
              className={`deck-card press flex min-w-0 flex-col gap-2 p-4 text-left ${isOpen ? "col-span-2 lg:col-span-3" : ""}`}>
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: color }} />
                <span className="truncate text-[12px] text-faint">{label}</span>
              </div>
              <div className="flex items-baseline gap-1">
                <span className="num text-[26px] leading-none">{value == null ? "–" : fmt(value)}</span>
                {unit && value != null && <span className="text-xs text-faint">{unit}</span>}
              </div>
              <div className={`h-4 tabular-nums text-[11px] ${good == null ? "text-faint" : good ? "text-glow" : "text-warn"}`}
                title={base != null ? `vs your 7-day average (${base})` : undefined}>
                {delta != null && Math.abs(delta) >= 0.03
                  ? `${delta > 0 ? "▲" : "▼"} ${Math.round(Math.abs(delta) * 100)}% vs week`
                  : value == null ? "not in yet" : delta == null ? "" : "on your usual"}
              </div>
              <Spark values={series} color={color} />
              {isOpen && <Stats values={series} fmt={fmt} />}
            </button>
          );
        })}
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="deck-card p-4">
          <TileHead icon="gym" hue="rose" title="Training · 7 days" />
          <div className="mt-3 grid grid-cols-3 gap-2">
            {([["Sessions", String(week.sessions)], ["Minutes", String(week.minutes)], ["Avg HR", week.avgHr == null ? "–" : String(week.avgHr)]] as const).map(([k, v]) => (
              <Fact key={k} value={v} label={k} />
            ))}
          </div>
          {workouts.length === 0 && <p className="mt-3 text-sm text-dim">{EMPTY.workouts()}</p>}
          <ul className="mt-3 space-y-2.5">
            {(more.training ? workouts : workouts.slice(0, 3)).map((w, i) => (
              <li key={i} className="flex items-center gap-3 text-sm">
                <span className="min-w-0 flex-1 truncate">{w.kind}</span>
                <span className="shrink-0 text-xs text-faint">
                  {wd(`${w.date}T12:00`)}
                </span>
                <span className="w-16 shrink-0 text-right tabular-nums text-xs text-dim">{w.duration_min ? `${Math.round(w.duration_min)} min` : ""}</span>
              </li>
            ))}
          </ul>
          {workouts.length > 3 && (
            <button className="mt-2 text-xs text-faint underline underline-offset-2" onClick={() => toggle("training")}>
              {more.training ? "Less" : `More (${workouts.length - 3})`}
            </button>
          )}
        </div>
        <div className="deck-card p-4">
          <TileHead icon="health" hue="rose" title="Food" />
          <div className="mt-3 grid grid-cols-2 gap-2">
            {(["yesterday", "today"] as const).map((d) => {
              const f = h?.food[d];
              return (
                <div key={d} className="rounded-xl bg-raised px-3 py-2">
                  <div className="text-[11px] capitalize text-faint">{d}</div>
                  {f?.items ? (
                    <>
                      <div className="num mt-1 text-[22px] leading-none">{f.calories ?? "?"}<span className="ml-1 text-xs text-faint">kcal</span></div>
                      <div className="mt-1 tabular-nums text-[11px] text-dim">{f.protein_g ?? "?"} g protein</div>
                    </>
                  ) : <div className="mt-1 text-sm text-dim">nothing logged</div>}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {h?.body && <BodyTrend body={h.body} />}

      {h?.energy_map && <EnergyHours map={h.energy_map} />}

      <Streaks basil={basil} />

      {/* the footer: one status chip and an Import button that opens a sheet */}
      <div className="flex flex-wrap items-center gap-2">
        <span className={`chip ${sync.tone === "warn" ? "chip-warn" : ""}`}>{sync.text}</span>
        <button className="btn btn-ghost ml-auto text-xs" onClick={() => setImporting((v) => !v)}>
          {importing ? "Close" : "Import"}
        </button>
        {sync.detail && <p className="w-full truncate text-xs text-warn">{sync.detail}</p>}
        {importing && (
          <div className="w-full rounded-2xl bg-raised p-4 text-xs text-faint">
            <p className="mb-2">A Garmin Connect CSV, an activities CSV, or a food log CSV.</p>
            <input aria-label="Import a health CSV" type="file" accept=".csv,text/csv" className="text-sm"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void act.run(() => api("/api/health/import", { method: "POST", body: file }).then(() => health.reload()));
              }} />
            {act.error && <p className="mt-2 text-bad">{act.error}</p>}
            <ExportImport onDone={() => health.reload()} />
          </div>
        )}
      </div>
    </div>
  );
}
