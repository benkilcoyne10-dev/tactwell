import { NAME } from "../brand";
import { useMemo, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { Card, TileHead } from "./Tile";
import Unblock from "./Unblock";
import CountUp from "./CountUp";
import { useData } from "./useData";
import { DEFAULT_FILTER, filtering, matches, readFilter, type RoadmapFilter } from "../roadmapFilter";

type Item = {
  id: string; name: string; desc: string; kind: string; done: boolean; dropped: boolean; effort: string; when: string;
  stars: number; starred: boolean; sources: { label: string; url: string }[]; needs_you?: boolean;
};
const FILTER_KEY = "basil.roadmap.filter";
type Section = { n: number; title: string; items: Item[]; done: number; total: number };
type Run = { at: string; kind: string; name: string; id: string; result: "shipped" | "failed" | "partial"; summary: string };
type Snap = { outages?: { start: number; minutes: number }[]; sections: Section[]; starred: string[]; open: number; done: number; runs?: Run[] };

const WHEN: Record<string, string> = { NOW: "This week", DEC: "December", Q1: "Jan–Mar", LATER: "Later" };
const EFFORT: Record<string, string> = { S: "under an hour", M: "an afternoon", L: "a few days" };
const KIND: Record<string, string> = { research: "Research", audit: "Audit" };
const RESULT: Record<Run["result"], [string, string]> = {
  shipped: ["✓", "text-glow"], failed: ["✗", "text-warm"], partial: ["…", "text-faint"],
};

function runTime(at: string) {
  const d = new Date(at.replace(" ", "T"));
  return isNaN(d.getTime()) ? at : d.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
}

type Night = {
  night: string; label: string; shipped: number; partial: number; failed: number; picks: string[]; waiting: string[];
  items: { name: string; id: string; result: string; summary: string; at: string; area: string }[];
};

type Count = { tests: number; asks: number; upgrades: number };
type Evo = { nights: { night: string; before: Count; after: Count; new_asks: string[] }[]; line: string };
const num = (n: number) => n.toLocaleString();

/** The last times the assistant wasn't running for over five minutes, newest first. Nothing to show: no card. */
function Outages({ gaps }: { gaps: { start: number; minutes: number }[] }) {
  if (!gaps.length) return null;
  const long = (m: number) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`);
  return (
    <Card className="p-4">
      <div className="mb-2"><TileHead icon="activity" hue="violet" title={`When ${NAME} was down`} /></div>
      <ul className="divide-y divide-white/[0.05]">
        {[...gaps].reverse().map((g) => (
          <li key={g.start} className="flex justify-between gap-3 py-2 text-[13px]">
            <span>{new Date(g.start * 1000).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</span>
            <span className="text-faint">{long(g.minutes)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Each past night's debrief, newest first: how many shipped, the starred picks, what waited on the user, and how
 * Basil changed that night (tests, things to ask for, upgrades: before → after, from /api/roadmap/evolution). */
function Nights({ version }: { version: number }) {
  const nights = useData<{ nights: Night[] }>("/api/roadmap/nights", version, 30 * 60000).data?.nights ?? [];
  const evo = useData<Evo>("/api/roadmap/evolution", version, 30 * 60000).data;
  // the newest night starts open: its list is the latest work, with each run's result and time
  const [picked, setOpen] = useState<string | null | undefined>(undefined);
  const open = picked === undefined ? nights[0]?.night ?? null : picked;
  if (!nights.length) return null;
  return (
    <Card className="p-4">
      <div className="mb-2"><TileHead icon="activity" hue="violet" title={`How ${NAME} changed`} /></div>
      {evo?.line && <p className="mb-2 text-[13.5px] leading-snug">{evo.line}</p>}
      <ul className="divide-y divide-white/[0.05]">
        {nights.map((n) => { const e = evo?.nights.find((x) => x.night === n.night); return (
          <li key={n.night} className="py-2">
            <button className="flex w-full items-start gap-3 text-left" aria-expanded={open === n.night}
              onClick={() => setOpen(open === n.night ? null : n.night)}>
              <span className="w-24 shrink-0 text-[12.5px] text-faint">{n.label}</span>
              <span className="min-w-0 flex-1 text-[13px] leading-snug">
                <span className="text-glow">{n.shipped} shipped</span>
                {n.partial > 0 && <span className="text-faint"> · {n.partial} in progress</span>}
                {n.failed > 0 && <span className="text-warm"> · {n.failed} rolled back</span>}
                {n.picks.length > 0 && <span className="mt-0.5 block text-[12px] text-dim">★ {n.picks.join(" · ")}</span>}
                {n.waiting.length > 0 && <span className="mt-0.5 block text-[12px] text-faint">Waited on you: {n.waiting.join(", ")}</span>}
                {e && (
                  <span className="mt-1 flex flex-wrap gap-x-3 font-mono text-[11px] text-faint">
                    <span>tests {num(e.before.tests)} → <span className="text-text">{num(e.after.tests)}</span></span>
                    <span>asks {e.before.asks} → <span className="text-text">{e.after.asks}</span></span>
                  </span>
                )}
              </span>
              <Icon name="chevron" size={13} className={`mt-1 shrink-0 text-faint transition-transform ${open === n.night ? "rotate-90" : ""}`} />
            </button>
            {open === n.night && (
              <ul className="mt-2 space-y-1.5 pl-[6.75rem] animate-rise">
                {n.items.map((i) => (
                  <li key={`${i.at}-${i.id}`} className="text-[12.5px] leading-snug">
                    <span className={`mr-1.5 ${RESULT[i.result as Run["result"]]?.[1] ?? "text-faint"}`}>{RESULT[i.result as Run["result"]]?.[0] ?? "·"}</span>
                    <span className={i.result === "shipped" ? "" : "text-faint"}>{i.name}</span>
                    <span className="ml-1.5 text-[10.5px] text-faint">{runTime(i.at)} · {i.area}{i.result !== "shipped" ? ` · ${i.result}` : ""}</span>
                    {i.summary && <span className="block text-[11.5px] text-dim line-clamp-2">{i.summary}</span>}
                  </li>
                ))}
                {e?.new_asks.length ? <li className="text-[12px] text-glow">New to say: {e.new_asks.slice(0, 3).join(" · ")}</li> : null}
              </ul>
            )}
          </li>
        ); })}
      </ul>
    </Card>
  );
}

function Row({ item, onStar }: { item: Item; onStar: (i: Item) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`rounded-xl px-2 py-2 ${item.done || item.dropped ? "opacity-50" : ""}`}>
      <div className="flex items-start gap-2.5">
        <button onClick={() => onStar(item)} disabled={item.done || item.dropped} title={item.starred ? "Unstar" : "Star: do this next"}
          className={`mt-0.5 shrink-0 text-[15px] leading-none transition-colors ${item.starred ? "text-warm" : "text-faint hover:text-warm"}`}>
          {item.starred ? "★" : "☆"}
        </button>
        <button className="min-w-0 flex-1 text-left" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          <span className={`text-[13.5px] leading-snug ${item.dropped ? "line-through" : ""}`}>{item.done ? "✓ " : ""}{item.name}</span>
          <span className="ml-2 inline-flex gap-1 align-middle">
            {KIND[item.kind] && <span className="chip py-0 text-[10px]">{KIND[item.kind]}</span>}
            {item.when && !item.done && <span className="chip py-0 text-[10px]">{WHEN[item.when] ?? item.when}</span>}
            {item.stars > 0 && <span className="text-[10px] text-warm/80">{"★".repeat(item.stars)}</span>}
          </span>
          {open && (
            <span className="mt-1 block text-[12.5px] leading-relaxed text-dim">
              {item.desc}
              {item.effort && <span className="mt-1 block text-[11.5px] text-faint">Effort: {EFFORT[item.effort] ?? item.effort}</span>}
              {item.sources.length > 0 && (
                <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11.5px]">
                  {item.sources.map((s) => (
                    <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}
                      className="text-glow underline decoration-glow/30 underline-offset-2">{s.label}</a>
                  ))}
                </span>
              )}
            </span>
          )}
        </button>
      </div>
    </li>
  );
}

/** Basil's roadmap: everything planned, where it came from, and the user's stars that decide what's next. */
export default function Roadmap({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Snap>("/api/roadmap", basil.version);
  // the search and filters are remembered on this screen
  const [filter, setFilterState] = useState<RoadmapFilter>(() => {
    try { return readFilter(localStorage.getItem(FILTER_KEY)); } catch { return { ...DEFAULT_FILTER }; }
  });
  const setFilter = (next: Partial<RoadmapFilter>) => {
    const merged = { ...filter, ...next };
    setFilterState(merged);
    try { localStorage.setItem(FILTER_KEY, JSON.stringify(merged)); } catch { /* private mode */ }
  };
  const when = filter.when;
  const [openSection, setOpenSection] = useState<number | null>(1);
  const all = useMemo(() => (data?.sections ?? []).flatMap((s) => s.items), [data]);
  const picks = all.filter((i) => i.starred && !i.done);
  const star = async (i: Item) => { await post("/api/roadmap/star", { id: i.id, on: !i.starred }); await reload(); };
  if (!data) return <div className="deck-card h-48 animate-pulse" />;
  const pct = data.open + data.done ? Math.round((data.done / (data.open + data.done)) * 100) : 0;
  const on = filtering(filter);
  const found = on ? data.sections.flatMap((s) => s.items.filter((i) => matches(i, s.n, filter))) : [];
  return (
    <div className="space-y-4">
      <Card className="p-5">
        <TileHead icon="flag" hue="violet" title={`${NAME}'s roadmap`}>
          <span className="text-[12px] text-faint"><CountUp value={data.done} /> shipped · <CountUp value={data.open} /> to go</span>
        </TileHead>
        <div className="mt-3 h-1.5 rounded-full bg-white/[0.06]">
          <div className="h-full rounded-full bg-glow" style={{ width: `${pct}%` }} />
        </div>
        <input className="input mt-3 w-full" type="search" value={filter.q} placeholder="Search the roadmap"
          aria-label="Search the roadmap" onChange={(e) => setFilter({ q: e.target.value })} />
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {(["all", "open", "done"] as const).map((s) => (
            <button key={s} onClick={() => setFilter({ status: s })} aria-pressed={filter.status === s}
              className={`chip py-1 text-[11.5px] ${filter.status === s ? "chip-glow" : ""}`}>
              {s === "all" ? "All" : s === "open" ? "Open" : "Done"}
            </button>
          ))}
          <button onClick={() => setFilter({ starred: !filter.starred })} aria-pressed={filter.starred}
            className={`chip py-1 text-[11.5px] ${filter.starred ? "chip-glow" : ""}`}>★ Starred</button>
          <select className="chip min-w-0 max-w-full py-1 text-[11.5px] sm:max-w-[16rem]" value={filter.section} aria-label="Section"
            onChange={(e) => setFilter({ section: Number(e.target.value) })}>
            <option value={0}>Every section</option>
            {data.sections.map((s) => <option key={s.n} value={s.n}>{s.title}</option>)}
          </select>
        </div>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {["", "NOW", "DEC", "Q1", "LATER"].map((w) => (
            <button key={w || "all"} aria-pressed={when === w} onClick={() => setFilter({ when: w })} className={`chip py-1 text-[11.5px] ${when === w ? "chip-glow" : ""}`}>
              {w ? WHEN[w] : "Any time"}
            </button>
          ))}
          {on && <button className="text-[11.5px] text-faint hover:text-text" onClick={() => setFilter({ ...DEFAULT_FILTER })}>Clear</button>}
        </div>
      </Card>

      {on && (
        <div className="deck-card p-4">
          <div className="deck-eyebrow mb-2">{found.length} match{found.length === 1 ? "" : "es"}</div>
          {found.length
            ? <ul>{found.slice(0, 200).map((i) => <Row key={i.id} item={i} onStar={star} />)}</ul>
            : <p className="text-[13px] text-dim">Nothing matches. Try fewer words, or clear the filters.</p>}
        </div>
      )}

      {!on && <Unblock version={basil.version} onDone={() => void reload()} />}

      {!on && <Nights version={basil.version} />}

      {!on && <Outages gaps={data?.outages ?? []} />}

      {!on && picks.length > 0 && (
        <Card className="p-4" glow>
          <div className="mb-2"><TileHead icon="target" hue="amber" title="Your picks · built first" /></div>
          <ul>{picks.map((i) => <Row key={i.id} item={i} onStar={star} />)}</ul>
        </Card>
      )}

      {!on && data.sections.map((s) => {
        const items = s.items;
        const isOpen = openSection === s.n;
        return (
          <div key={s.n} className="deck-card p-4">
            <button className="flex w-full items-center gap-3 text-left" onClick={() => setOpenSection(isOpen ? null : s.n)}>
              <span className="min-w-0 flex-1 text-[14px] font-medium">{s.title}</span>
              <span className="text-[11.5px] text-faint"><CountUp value={s.done} />/{s.total}</span>
              <span className="h-1 w-14 rounded-full bg-white/[0.06]">
                <span className="block h-full rounded-full bg-glow/70" style={{ width: `${s.total ? (s.done / s.total) * 100 : 0}%` }} />
              </span>
              <Icon name="chevron" size={13} className={`text-faint transition-transform ${isOpen ? "rotate-90" : ""}`} />
            </button>
            {isOpen && <ul className="mt-2">{items.map((i) => <Row key={i.id} item={i} onStar={star} />)}</ul>}
          </div>
        );
      })}
    </div>
  );
}
