import { NAME } from "../brand";
import { hm } from "../clock";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";
import Ring from "./Ring";
import Sparkline from "./Sparkline";
import { groupCount, kpiOrder, kpiVerdict, shortDelta } from "../kpis";
import { numberFrom } from "../reviewActions";

type Status = "good" | "watch" | "off" | "none";
type Kpi = {
  key: string; group: string; label: string; value: number | null; display: string; status: Status;
  target: number | null; target_text: string; better: "up" | "down"; note: string; delta: number | null;
  delta_text: string; kind: "tile" | "meter"; progress: number | null; source: "real" | "demo" | "none";
  trend: number[];
};
type Group = { key: string; title: string; line: string; kpis: Kpi[] };
type Card = { groups: Group[]; as_of: string };

// Status is never colour alone: a glyph and a word ride with it.
const STATUS: Record<Status, { glyph: string; word: string; text: string; fill: string }> = {
  good: { glyph: "✓", word: "On track", text: "text-glow", fill: "var(--color-glow)" },
  watch: { glyph: "!", word: "Worth a look", text: "text-warn", fill: "var(--color-warn)" },
  off: { glyph: "✕", word: "Off track", text: "text-bad", fill: "var(--color-bad)" },
  none: { glyph: "·", word: "No rating yet", text: "text-faint", fill: "rgba(255,255,255,0.35)" },
};
const TARGETABLE: Record<string, string> = { sleep: "hours", training: "days a week", habits: "%", answer_time: "seconds" };

/** HUD 2.0: trouble says its word; on track and unrated are a glyph, with the word for screen readers and hover. */
function Badge({ status }: { status: Status }) {
  const s = STATUS[status];
  const loud = status === "off" || status === "watch";
  return (
    <span className={`inline-flex items-center gap-1 text-[11px] font-medium ${s.text}`} title={s.word}>
      <span aria-hidden="true">{s.glyph}</span>{loud ? s.word : <span className="sr-only">{s.word}</span>}
    </span>
  );
}

/** The change vs last week: green when it moved the good way for this KPI, red when it didn't. */
function Delta({ k }: { k: Kpi }) {
  if (k.delta == null || !k.delta_text) return null;
  const good = k.delta === 0 ? null : (k.delta > 0) === (k.better === "up");
  return <span className={`text-[11px] ${good == null ? "text-faint" : good ? "text-glow" : "text-bad"}`} title={k.delta_text}>{shortDelta(k.delta_text)}</span>;
}

/** Up to 14 days of the KPI as a sparkline, today's point marked. */
function Trend({ values, label }: { values: number[]; label: string }) {
  // the shared sparkline (already in the entry bundle) instead of a second copy here
  return <span className="mt-1"><Sparkline values={values} label={label} w={96} h={24} days={values.length} /></span>;
}

/** A ratio against its limit: the fill carries the status, the track is a faint step of the same ink. */
function Meter({ k }: { k: Kpi }) {
  const pct = Math.round((k.progress ?? 0) * 100);
  const s = STATUS[k.status];
  return (
    <div className="mt-2 h-2 w-full rounded-full bg-white/[0.08]" role="meter" aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={pct} aria-label={`${k.label} ${k.display}`}>
      <div className="h-2 rounded-full transition-[width] duration-700" style={{ width: `${Math.max(pct, pct ? 3 : 0)}%`, background: s.fill }} />
    </div>
  );
}

function TargetEdit({ k, onSaved }: { k: Kpi; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(k.target != null ? String(k.target) : "");
  if (!(k.key in TARGETABLE)) return <span>{k.target_text}</span>;
  const save = async (reset = false) => {
    const target = reset ? null : numberFrom(value);
    // null means "back to the default" to the server, so a typo stays in the box
    if (!reset && target === null) { toast("Type the target as a number, like 7.5. Nothing changed.", { tone: "warn" }); return; }
    try {
      await post("/api/kpis/target", { key: k.key, target });
      setEditing(false);
      onSaved();
    } catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
  };
  if (!editing) {
    return <button className="underline decoration-dotted underline-offset-2 hover:text-text" onClick={() => setEditing(true)}
      title="Set your own target">{k.target_text || "set a target"}</button>;
  }
  return (
    <span className="inline-flex items-center gap-1.5">
      <input className="input w-16 py-0.5 text-[12px]" inputMode="decimal" value={value} autoFocus
        aria-label={`${k.label} target in ${TARGETABLE[k.key]}`} onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") setEditing(false); }} />
      <span>{TARGETABLE[k.key]}</span>
      <button className="text-glow" onClick={() => void save()}>Save</button>
      <button className="text-faint hover:text-text" onClick={() => void save(true)}>Default</button>
    </span>
  );
}

function Tile({ k, onSaved }: { k: Kpi; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="deck-card flex flex-col p-3.5">
      <div className="flex items-start justify-between gap-2">
        <span className="text-[12px] text-dim">{k.label}</span>
        <Badge status={k.status} />
      </div>
      <div className="mt-1 flex items-baseline gap-2">
        <span className={`text-[22px] font-semibold leading-none ${k.source === "real" ? "" : "text-faint"}`}>{k.display}</span>
        <Delta k={k} />
      </div>
      {k.kind === "meter" && k.progress != null && <Meter k={k} />}
      <Trend values={k.trend} label={k.label} />
      {k.source === "demo" && <span className="chip mt-1.5 self-start text-warn">Sample data, not yours</span>}
      {/* the note is one line until tapped: the self-check one can be a whole error report */}
      {k.note && (
        <button className={`mt-1.5 text-left text-[11.5px] leading-snug text-faint hover:text-dim ${open ? "" : "truncate"}`}
          aria-expanded={open} title={open ? undefined : k.note} onClick={() => setOpen(!open)}>{k.note}</button>
      )}
      {(k.target_text || k.key in TARGETABLE) && (
        <p className="mt-auto pt-1.5 text-[11px] text-faint">Target <TargetEdit k={k} onSaved={onSaved} /></p>
      )}
    </li>
  );
}

const VERDICT_TONE = { glow: "text-glow", warn: "text-warn", bad: "text-bad" } as const;

/** KPIs for you, for Basil and for his staff: real numbers only, each with a target and a status you can read
 *  without the colour. Tap a target to set your own; Basil can do it too ("my sleep goal is 7.5 hours"). */
export default function Scorecard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Card>("/api/kpis", basil.version, 5 * 60000);
  if (!data) return null;
  const v = kpiVerdict(data.groups);
  return (
    <div className="space-y-5">
      {/* HUD 2.0 hero: one ring for every rated KPI and the line naming what's behind (hud/research/basil/patterns.md) */}
      <div className="deck-card flex items-center gap-4 p-4">
        <Ring value={v.on} max={v.rated} size={56} stroke={5} color={`var(--color-${v.tone})`} label={`${v.on} of ${v.rated} on track`}>
          <span className="font-mono text-[13px] tabular-nums">{v.on}/{v.rated}</span>
        </Ring>
        <div className="min-w-0">
          <div className={`deck-display text-[22px] leading-tight ${VERDICT_TONE[v.tone]}`}>{v.word}</div>
          {v.line && <div className="mt-0.5 truncate text-[13px] text-dim">{v.line}</div>}
        </div>
      </div>
      {data.groups.map((g) => (
        <section key={g.key} aria-label={g.title}>
          <div className="mb-2 flex items-baseline gap-2" title={g.line}>
            <h3 className="deck-eyebrow">{g.title}</h3>
            <span className="font-mono text-[11px] text-faint">{groupCount(g.kpis)}</span>
          </div>
          <ul className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            {kpiOrder(g.kpis).map((k) => <Tile key={k.key} k={k} onSaved={() => void reload()} />)}
          </ul>
        </section>
      ))}
      <p className="text-[11px] text-faint">
        Updated {hm(data.as_of)}. Ask {NAME} "how am I doing?" for the short version.
      </p>
    </div>
  );
}
