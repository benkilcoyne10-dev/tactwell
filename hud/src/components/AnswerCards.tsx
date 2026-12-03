import { NAME } from "../brand";
import { useEffect, useState } from "react";
import { api } from "../api";
import { hm, wd } from "../clock";
import type { Action, AnswerCard } from "../useBasil";
import Icon from "./Icon";
import { eventTitle, placeName } from "../lib";
import { degrees, hasReading } from "../truth";
import { rowDays } from "../reviewToday";

const ROOM = (s: string) => s.replace(/_/g, " ");
const time = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : hm(d);
};
const day = (iso: string) => {
  const d = new Date(iso.length <= 10 ? `${iso}T12:00` : iso);
  return Number.isNaN(d.getTime()) ? iso : wd(d);
};

function Shell({ icon, title, tag, children }: { icon: string; title: string; tag?: string; children: React.ReactNode }) {
  return (
    <div className="mt-2.5 rounded-xl border border-edge bg-white/[0.025] p-3 not-prose animate-rise">
      <div className="mb-2 flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-faint">
        <Icon name={icon} size={12} className="text-glow" /> {title}
        {tag && <span className="chip ml-auto py-0 text-[10px] normal-case tracking-normal text-warn">{tag}</span>}
      </div>
      {children}
    </div>
  );
}

function Weather({ c }: { c: Extract<AnswerCard, { kind: "weather" }> }) {
  return (
    <Shell icon={c.now.icon || "cloud"} title="Weather at home" tag={c.stale ? "not fresh" : undefined}>
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[26px] leading-none">{Math.round(c.now.temp_f)}°</span>
        <span className="text-[13px] text-dim">{c.now.label} · feels {Math.round(c.now.feels_f)}° · wind {Math.round(c.now.wind_mph)} mph</span>
      </div>
      {c.hours.length > 0 && (
        <div className="mt-2.5 flex justify-between gap-1 font-mono text-[11px] text-dim">
          {c.hours.map((h) => (
            <span key={h.time} className="flex flex-col items-center">
              <span className="text-faint">{h.time}</span>
              <span className="text-text">{Math.round(h.temp_f)}°</span>
              {h.precip_pct >= 20 && <span className="text-[10px] text-sky">{h.precip_pct}%</span>}
            </span>
          ))}
        </div>
      )}
      {c.days.length > 0 && (
        <div className="mt-2.5 grid grid-cols-5 gap-1 border-t border-white/[0.05] pt-2 text-center text-[11px]">
          {c.days.map((d) => (
            <span key={d.date} className="flex flex-col" title={d.label}>
              <span className="text-faint">{day(d.date)}</span>
              <span className="font-mono">{Math.round(d.high_f)}°<span className="text-faint">/{Math.round(d.low_f)}°</span></span>
            </span>
          ))}
        </div>
      )}
    </Shell>
  );
}

function Calendar({ c }: { c: Extract<AnswerCard, { kind: "calendar" }> }) {
  const days = rowDays(c.events.map((e) => e.start), new Date());
  return (
    <Shell icon="calendar" title="Calendar" tag={c.demo ? "demo calendar" : undefined}>
      {c.events.length === 0 ? <p className="text-[13px] text-dim">Nothing on the calendar.</p> : (
        <ul className="space-y-1.5">
          {c.events.map((e, i) => (
            <li key={i} className="flex min-w-0 gap-2.5 text-[13px]">
              <span className="w-[64px] shrink-0 font-mono text-[11.5px] text-glow">
                {days[i] && <span className="block text-faint">{days[i]}</span>}
                {e.all_day ? "all day" : time(e.start)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate">{eventTitle(e.title)}</span>
                {placeName(e.location ?? "") && <span className="block truncate text-[11px] text-faint">{placeName(e.location ?? "")}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {c.more > 0 && <p className="mt-1.5 text-[11px] text-faint">+{c.more} more</p>}
    </Shell>
  );
}

const PKG_TONE: Record<string, string> = { glow: "text-glow", warn: "text-warn", done: "text-faint" };

function Packages({ c }: { c: Extract<AnswerCard, { kind: "packages" }> }) {
  return (
    <Shell icon="package" title="On its way">
      {c.packages.length === 0 ? <p className="text-[13px] text-dim">Nothing on its way right now.</p> : (
        <ul className="space-y-1.5">
          {c.packages.map((p) => (
            <li key={p.id} className="flex min-w-0 items-center gap-2.5 text-[13px]">
              <span className="min-w-0 flex-1">
                <span className="block truncate">{p.label}</span>
                <span className="block truncate text-[11px] text-faint">{p.sender}</span>
              </span>
              <span className={`shrink-0 text-right text-[11.5px] ${PKG_TONE[p.tone] ?? "text-dim"}`}>{p.when || p.status}</span>
            </li>
          ))}
        </ul>
      )}
      {c.more > 0 && <p className="mt-1.5 text-[11px] text-faint">+{c.more} more</p>}
    </Shell>
  );
}

function House({ c, simulated }: { c: Extract<AnswerCard, { kind: "house" }>; simulated: boolean }) {
  const unread = c.unread ?? [];
  const footer = c.unlocked.length || c.garage_open === true ? "Not secure"
    : c.locks_total && !unread.length && c.garage_open === false ? "Secure" : "Not all confirmed";
  const cell = "flex flex-col gap-0.5 rounded-lg bg-white/[0.03] px-2.5 py-2";
  return (
    <Shell icon="home" title="The house" tag={simulated ? "simulator" : undefined}>
      <div className="grid grid-cols-2 gap-1.5 text-[12.5px] sm:grid-cols-4">
        <span className={cell}>
          <span className="text-[10.5px] text-faint">Doors</span>
          <span className={c.unlocked.length || unread.length || !c.locks_total ? "text-warn" : "text-glow"}>
            {c.unlocked.length ? `${c.unlocked.map(ROOM).join(", ")} unlocked`
              : unread.length ? `can't read ${unread.map(ROOM).join(", ")}`
              : c.locks_total ? `all ${c.locks_total} locked` : "no locks connected"}
          </span>
        </span>
        <span className={cell}>
          <span className="text-[10.5px] text-faint">Garage</span>
          <span className={c.garage_open === false ? "text-glow" : "text-warn"}>{c.garage_open === true ? "open" : c.garage_open === false ? "closed" : "unknown"}</span>
        </span>
        <span className={cell}>
          <span className="text-[10.5px] text-faint">Lights</span>
          <span className="truncate" title={c.lights_on.map(ROOM).join(", ")}>
            {c.lights_on.length ? `${c.lights_on.length} of ${c.lights_total} on` : "all off"}
          </span>
        </span>
        <span className={cell}>
          <span className="text-[10.5px] text-faint">Thermostat</span>
          <span className="font-mono">{c.thermostat && (hasReading(c.thermostat.current_f) || hasReading(c.thermostat.target_f)) ? `${degrees(c.thermostat.current_f)} → ${degrees(c.thermostat.target_f)}` : "—"}</span>
        </span>
      </div>
      <p className="mt-1.5 text-[11px] text-faint">
        {footer} · mode {c.mode}{c.motion.length ? ` · motion in ${c.motion.map(ROOM).join(", ")}` : ""}
      </p>
    </Shell>
  );
}

/** Drag time or coaching price and read where each mission's date moves, in the server's own words. */
function Sliders() {
  const [v, set] = useState<{ times?: number; rate?: number }>({});
  const [lines, setLines] = useState<string[]>([]);
  useEffect(() => {
    if (v.times === undefined && v.rate === undefined) return;
    let live = true;
    const wait = setTimeout(() => api<{ lines: string[] }>(`/api/whatif?times=${v.times ?? 1}&rate=${v.rate ?? ""}`)
      .then((r) => live && setLines(r.lines), () => live && setLines([`Couldn't reach ${NAME}.`])), 250);
    return () => { live = false; clearTimeout(wait); };
  }, [v]);
  const row = (key: "times" | "rate", label: string, max: number, step: number, at: number, shown: string) => (
    <label className="flex items-center gap-3 text-[12px] text-dim">
      <span className="w-24 shrink-0">{label}</span>
      <input type="range" min={0} max={max} step={step} value={v[key] ?? at} className="min-w-0 flex-1 accent-glow"
        onChange={(e) => set({ ...v, [key]: Number(e.target.value) })} />
      <span className="w-12 text-right font-mono text-text">{shown}</span>
    </label>
  );
  return (
    <div className="mt-2.5 border-t border-white/[0.05] pt-2">
      {row("times", "Mission time", 3, 0.25, 1, `${v.times ?? 1}x`)}
      {row("rate", "Hourly rate", 150, 5, 40, v.rate === undefined ? "—" : `$${v.rate}/h`)}
      {lines.length > 0 && (
        <div className="mt-1.5 space-y-0.5 text-[12px] text-dim" aria-live="polite">
          {lines.map((l) => <p key={l}>{l}</p>)}
          <p className="text-[11px] text-faint">An assumption, not a forecast: progress moving in step with time.</p>
        </div>
      )}
    </div>
  );
}

/** A what-if side by side: options as columns, rows that differ in full color, matching rows dimmed. No column
 * is marked better: the numbers are facts and the choice is the user's. */
function WhatIf({ c }: { c: Extract<AnswerCard, { kind: "whatif" }> }) {
  const cols = { gridTemplateColumns: `minmax(0,1.3fr) repeat(${c.names.length},minmax(0,1fr))` };
  return (
    <Shell icon="target" title="What if">
      <div className="grid gap-x-2 gap-y-1 text-[12.5px]" style={cols}>
        <span />
        {c.names.map((n) => <span key={n} className="truncate font-semibold text-glow">{n}</span>)}
        {c.rows.map((r) => [
          <span key={r.label} className="truncate text-faint">{r.label}</span>,
          ...r.cells.map((v, i) => <span key={r.label + i} className={`font-mono ${r.same ? "text-faint" : ""}`}>{v}</span>),
        ])}
      </div>
      {c.facts.length > 0 && <ul className="mt-2 space-y-0.5 text-[12px] text-dim">{c.facts.map((f) => <li key={f}>{f}</li>)}</ul>}
      <p className="mt-1.5 text-[11px] text-faint">{c.note}</p>
      <Sliders />
    </Shell>
  );
}

/** Rich answer cards: the data behind a reply about the weather, the calendar, packages, the house or a what-if, shown
 * under it. Only the latest card of each kind in a reply is drawn, so a reply that checked twice stays tidy. */
export default function AnswerCards({ actions, simulated }: { actions: Action[]; simulated: boolean }) {
  const latest = new Map<string, AnswerCard>();
  for (const a of actions) if (a.card) latest.set(a.card.kind, a.card);
  return (
    <>
      {[...latest.values()].map((c) => {
        switch (c.kind) {
          case "weather": return <Weather key="w" c={c} />;
          case "calendar": return <Calendar key="c" c={c} />;
          case "packages": return <Packages key="p" c={c} />;
          case "house": return <House key="h" c={c} simulated={simulated} />;
          case "whatif": return <WhatIf key="wi" c={c} />;
          default: return null;
        }
      })}
    </>
  );
}
