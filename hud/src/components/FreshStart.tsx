import { NAME } from "../brand";
import { useFlags } from "./FlagSwitch";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, post } from "../api";
import { smooth } from "../a11y";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useData } from "./useData";
import Streaks from "./Streaks";
import WeekReview from "./WeekReview";
import CourseworkCard from "./CourseworkCard";
import VAHubCard from "./VAHubCard";
import ClientsCard from "./ClientsCard";
import SmallerSteps from "./SmallerSteps";
import { startTwoMinute } from "./TwoMinute";
import { EMPTY } from "../empty";
import { phaseRings, type PhaseRing as PhaseRingT } from "../lib";
import Burndown from "./Burndown";
import Horizon90 from "./Horizon90";
import InstallPlanCard from "./InstallPlanCard";
import WeekCapacity from "./WeekCapacity";
import CardBoundary from "./CardBoundary";
import WeekPlanCard from "./WeekPlanCard";
import Fresh from "./Fresh";
import CountUp from "./CountUp";
import { useGlide } from "../glide";
import Ring from "./Ring";
import { TileHead } from "./Tile";

/* Plan 2.0 (hud/DESIGN.md, hud/research/plan/patterns.md): a hero with the plan's ring and the next step, the phases
   as rings and then as one Gymverse-style timeline (the live phase open, the rest one line each), steps as single-line
   rows with their details on tap, the week as an agenda, long checklists as rows. */

type Item = {
  key: string; phase: string; title: string; why: string; first_action: string; link: string; verify: string;
  minutes: number; due: string; status: "todo" | "done" | "skipped"; days_left: number | null; overdue: boolean;
  updated_at?: number | null;
};
type Snap = {
  available: boolean; phases: string[]; items: Item[]; next: Item | null; moved_in: string; days_in: number | null; place?: string;
  progress: { done: number; skipped: number; total: number; open: number; overdue: number };
};
type Occ = { limit_sqft: number; fits: boolean; verdict: string; verify: string };

const OPEN_PHASE = "basil:plan-phase";

function dueLabel(i: Item): string {
  if (i.days_left === null) return "";
  if (i.days_left < 0) return `${-i.days_left}d past date`;
  if (i.days_left === 0) return "due today";
  if (i.days_left <= 14) return `due in ${i.days_left}d`;
  return `due ${new Date(i.due + "T12:00").toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

const RING_TONE: Record<PhaseRingT["state"], string> = {
  done: "text-glow", late: "text-warn", soon: "text-warn", open: "text-glow", empty: "text-edge",
};
const phaseId = (p: string) => `phase-${p.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;

/** One small ring per phase: how far along it is, coloured by what needs attention (past date or due within a
 * week amber). Tap opens that phase in the timeline below and scrolls to it. */
function PhaseRings({ rings }: { rings: PhaseRingT[] }) {
  if (rings.length < 2) return null;
  const r = 17, c = 2 * Math.PI * r;
  return (
    <div className="panel">
      <TileHead icon="target" hue="basil" title="Phases" />
      <div className="mt-4 grid grid-cols-3 gap-x-2 gap-y-4 sm:grid-cols-5">
        {rings.map((p) => (
          <button key={p.phase} className="press group flex min-w-0 flex-col items-center gap-1 text-center"
            title={`${p.phase}: ${p.done} done${p.skipped ? `, ${p.skipped} skipped` : ""}, ${p.open} open`}
            onClick={() => {
              window.dispatchEvent(new CustomEvent(OPEN_PHASE, { detail: p.phase }));
              window.setTimeout(() => document.getElementById(phaseId(p.phase))?.scrollIntoView({ behavior: smooth(), block: "start" }), 30);
            }}>
            <svg width="48" height="48" viewBox="0 0 44 44" aria-label={`${p.phase}: ${Math.round(p.pct * 100)}% done`}>
              <circle cx="22" cy="22" r={r} fill="none" stroke="currentColor" strokeWidth="4" className="text-white/10" />
              <circle cx="22" cy="22" r={r} fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round"
                className={`${RING_TONE[p.state]} motion-safe:transition-all motion-safe:duration-700`}
                strokeDasharray={c} strokeDashoffset={c * (1 - p.pct)} transform="rotate(-90 22 22)" />
              <text x="22" y="26" textAnchor="middle" className="fill-current text-[11px] font-semibold">
                {p.state === "done" ? "✓" : `${Math.round(p.pct * 100)}`}
              </text>
            </svg>
            <span className="w-full truncate text-[12.5px] font-medium group-hover:text-glow">{p.phase}</span>
            <span className={`text-[11px] ${p.state === "late" || p.state === "soon" ? "text-warn" : "text-faint"}`}>{p.line}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

/** The garage gym against your town's 25% home-occupation rule. */
function GarageCheck() {
  const [l, setL] = useState(""); const [w, setW] = useState(""); const [gym, setGym] = useState("");
  const [res, setRes] = useState<Occ | null>(null); const [err, setErr] = useState("");
  const garage = Number(l) * Number(w);
  return (
    <div className="mt-2 rounded-2xl bg-white/[0.03] p-3">
      <div className="mb-2 text-[12.5px] font-medium text-dim">Garage inside dimensions (ft)</div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <input aria-label="length" inputMode="decimal" value={l} onChange={(e) => setL(e.target.value)} placeholder="length"
          className="input w-20 px-2.5 py-1.5" />
        <span className="text-faint">x</span>
        <input aria-label="width" inputMode="decimal" value={w} onChange={(e) => setW(e.target.value)} placeholder="width"
          className="input w-20 px-2.5 py-1.5" />
        <input aria-label="gym sq ft (opt.)" inputMode="decimal" value={gym} onChange={(e) => setGym(e.target.value)} placeholder="gym sq ft (opt.)"
          className="input w-32 px-2.5 py-1.5" />
        <button className="btn-primary px-3.5 py-1.5 text-xs" disabled={!(garage > 0)}
          onClick={async () => {
            setErr("");
            try {
              setRes(await api<Occ>(`/api/fresh-start/home-occupation?garage=${garage}${gym ? `&gym=${Number(gym)}` : ""}`));
            } catch (e) { setErr((e as Error).message); }
          }}>Check</button>
      </div>
      {res && (
        <p className={`mt-2 text-xs leading-relaxed ${res.fits ? "text-glow" : "text-warn"}`}>
          {res.verdict} <span className="text-faint">{res.verify}</span>
        </p>
      )}
      {err && <p className="mt-2 text-xs text-bad">{err}</p>}
    </div>
  );
}

/** One step as a single line (round check, the title, its due and minutes as chips); the first action, the why, the
 *  check and the tools only when opened. */
/** A phase's steps: the rows below a finished one slide up into its place. */
function StepList({ children }: { children: ReactNode }) {
  const rows = useGlide<HTMLUListElement>();
  return <ul ref={rows} className="flex flex-col">{children}</ul>;
}

function StepRow({ i, next, busy, open, onToggle, onMark }: {
  i: Item; next: boolean; busy: boolean; open: boolean; onToggle: () => void; onMark: (status: Item["status"]) => void;
}) {
  const todo = i.status === "todo";
  const due = dueLabel(i);
  return (
    <li data-glide={i.key} className="border-t border-white/[0.05] first:border-t-0">
      <div className="flex items-center gap-3 py-2.5">
        <button aria-label={todo ? `Mark ${i.title} done` : `Reopen ${i.title}`} disabled={busy}
          onClick={() => onMark(todo ? "done" : "todo")}
          className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-[12px] font-semibold transition-colors duration-150 ${i.status === "done" ? "bg-glow text-on-accent" : i.status === "skipped" ? "bg-white/[0.06] text-faint" : "ring-[1.5px] ring-white/25 hover:ring-glow"}`}>
          {i.status === "done" ? "✓" : i.status === "skipped" ? "–" : ""}
        </button>
        <button className="min-w-0 flex-1 text-left" onClick={onToggle} aria-expanded={open}>
          <span className={`line-clamp-2 text-[14.5px] leading-snug ${todo ? "" : "text-faint line-through"}`}>{i.title}</span>
          {(due || i.minutes > 0 || next) && (
            <span className="mt-1 flex flex-wrap gap-1.5">
              {next && <span className="chip chip-glow py-0 text-[11px]">next up</span>}
              {due && <span className={`chip py-0 text-[11px] ${i.overdue || (i.days_left ?? 99) <= 7 ? "chip-warn" : ""}`}>{due}</span>}
              {i.minutes > 0 && <span className="chip py-0 text-[11px]">~{i.minutes} min</span>}
            </span>
          )}
        </button>
        <Icon name="chevron" size={14} className={`shrink-0 text-faint transition-transform duration-150 ${open ? "rotate-90" : ""}`} />
      </div>
      {open && (
        <div className="mb-3 ml-9 flex flex-col gap-2 text-[13.5px] leading-relaxed animate-rise">
          <p><span className="font-medium text-glow">First: </span>{i.first_action}</p>
          {i.why && <p className="text-dim">{i.why}</p>}
          {i.verify && <p className="text-[12.5px] text-faint">Check: {i.verify}</p>}
          {i.key === "home_occupation_25" && <GarageCheck />}
          {todo && <SmallerSteps title={i.title} context={`${i.first_action}\n${i.why}`} itemKey={`plan:${i.key}`} />}
          <div className="mt-0.5 flex flex-wrap items-center gap-2">
            {todo && i.days_left !== null && i.days_left <= 2 && (
              <button className="chip chip-glow py-1" title={`2-minute timer on: ${i.first_action}`}
                onClick={() => void startTwoMinute(i.key)}>2-min start</button>
            )}
            {i.link && <a className="chip py-1 hover:text-text" href={i.link} target="_blank" rel="noreferrer">Open link</a>}
            {todo && <button className="chip py-1 hover:text-text" onClick={() => onMark("skipped")}>Skip</button>}
          </div>
        </div>
      )}
    </li>
  );
}

export default function FreshStart({ basil }: { basil: Basil }) {
  const { owner } = useFlags(basil.version);
  const { data, reload, updatedAt, error } = useData<Snap>("/api/fresh-start", basil.version);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [showDone, setShowDone] = useState(false);
  const [opened, setOpened] = useState<string[] | null>(null); // the phases open in the timeline (null: the live one)
  const [whole, setWhole] = useState(false); // the next step's first action, past three lines

  const mark = async (key: string, status: Item["status"]) => {
    setBusy(key);
    try { await post(`/api/fresh-start/${key}`, { status }); await reload(); } finally { setBusy(""); }
  };

  const byPhase = useMemo(() => {
    const out: [string, Item[]][] = [];
    for (const p of data?.phases ?? []) out.push([p, (data?.items ?? []).filter((i) => i.phase === p)]);
    return out;
  }, [data]);
  const rings = useMemo(() => phaseRings(data?.phases ?? [], data?.items ?? []), [data]);
  // the live phase: where the next step is, else the first with anything left
  const live = data?.next?.phase ?? rings.find((r) => r.open > 0)?.phase ?? "";
  const openPhases = opened ?? (live ? [live] : []);
  const toggle = (phase: string) =>
    setOpened((cur) => { const now = cur ?? (live ? [live] : []); return now.includes(phase) ? now.filter((p) => p !== phase) : [...now, phase]; });
  useEffect(() => {
    const onPick = (e: Event) => {
      const phase = String((e as CustomEvent).detail ?? "");
      setOpened((cur) => { const now = cur ?? (live ? [live] : []); return now.includes(phase) ? now : [...now, phase]; });
    };
    window.addEventListener(OPEN_PHASE, onPick);
    return () => window.removeEventListener(OPEN_PHASE, onPick);
  }, [live]);

  if (!data) return <div className="panel text-sm text-faint">Loading your plan…</div>;
  if (!data.available) {
    return <div className="panel text-sm text-dim">{EMPTY.freshStart()}</div>;
  }
  const n = data.next;
  const days = data.days_in;
  const pr = data.progress;
  const headline = days === null ? "Settling in" : days < 0 ? `Move-in in ${-days} day${days === -1 ? "" : "s"}` :
    days === 0 ? "Move-in day" : `Day ${days}${data.place ? ` in ${data.place}` : ""}`;
  const liveRing = rings.find((r) => r.phase === live);

  return (
    <div className="flex min-w-0 flex-col gap-4 [overflow-wrap:anywhere]">
      {/* the hero (Seven / GO Club): the plan's ring with its number, where you are, and the next step to do */}
      <section className="deck-card deck-card-glow p-5" aria-label="Your plan">
        <div className="flex items-center gap-4">
          <Ring value={pr.done + pr.skipped} max={pr.total} size={92} stroke={8} label={`${pr.done} of ${pr.total} done`}>
            <span className="flex flex-col items-center leading-none">
              <span className="num text-[24px]"><CountUp value={pr.done} /></span>
              <span className="mt-0.5 text-[11px] font-medium text-faint">of {pr.total}</span>
            </span>
          </Ring>
          <div className="min-w-0 flex-1">
            <div className="text-[12.5px] font-semibold text-glow">Fresh start · your town</div>
            <h2 className="mt-1 text-[24px] font-semibold leading-tight tracking-[-0.03em]">{headline}</h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              <span className="chip"><CountUp value={pr.open} /> open</span>
              {pr.overdue > 0 && <span className="chip chip-warn">{pr.overdue} past date</span>}
              {liveRing && <span className="chip">{liveRing.phase} · {liveRing.done + liveRing.skipped}/{liveRing.total}</span>}
            </div>
            <div className="mt-1.5"><Fresh at={updatedAt} error={error} /></div>
          </div>
        </div>
        {n && (
          <div className="mt-4 rounded-2xl bg-white/[0.04] p-3.5">
            <div className="flex items-center gap-2 text-[12px] font-semibold text-faint">
              <Icon name="walk" size={13} className="text-glow" /> Next up
              {dueLabel(n) && <span className={`ml-auto font-medium ${n.overdue || (n.days_left ?? 99) <= 7 ? "text-warn" : ""}`}>{dueLabel(n)}</span>}
            </div>
            <div className="mt-1.5 text-[16.5px] font-semibold leading-snug">{n.title}</div>
            <p className={`mt-1 text-[13.5px] leading-relaxed text-dim ${whole ? "" : "line-clamp-3"}`} onClick={() => setWhole((x) => !x)}
              title={whole ? undefined : n.first_action}>
              <span className="font-medium text-glow">First: </span>{n.first_action}
            </p>
            <div className="mt-3 flex gap-2">
              <button className="btn-primary flex-1 py-2.5 sm:flex-none sm:px-6" disabled={busy === n.key} onClick={() => void mark(n.key, "done")}>Done</button>
              {n.link && <a className="btn py-2.5" href={n.link} target="_blank" rel="noreferrer">Open link</a>}
              {n.minutes > 0 && <span className="chip self-center">~{n.minutes} min</span>}
            </div>
          </div>
        )}
        <div className="mt-3 text-[12px] text-faint">Or just say “{NAME}, what's next?”</div>
      </section>

      {/* each card in its own boundary: one that crashes shows a quiet note instead of blanking the Plan */}
      <CardBoundary name="PhaseRings"><PhaseRings rings={rings} /></CardBoundary>

      {/* the plan itself (Gymverse's plan overview): a dot per phase on a line, the live one open, the rest one line */}
      <section className="panel" aria-label="The plan, phase by phase">
        <TileHead icon="tasks" hue="basil" title="The plan">
          <button className="text-[12.5px] text-faint hover:text-text" onClick={() => setShowDone((s) => !s)}>
            {showDone ? "Hide finished" : "Show finished"}
          </button>
        </TileHead>
        <ol className="relative mt-3 before:absolute before:bottom-5 before:left-[11px] before:top-5 before:w-px before:bg-white/[0.08]">
          {byPhase.map(([phase, items]) => {
            const ring = rings.find((r) => r.phase === phase);
            const left = items.filter((i) => i.status === "todo");
            const shown = showDone ? items : left;
            const isOpen = openPhases.includes(phase);
            const state = ring?.state ?? "empty";
            const dot = state === "done" ? "bg-glow text-on-accent" : phase === live ? "bg-panel ring-2 ring-glow" : state === "late" ? "bg-panel ring-2 ring-warn"
              : state === "soon" ? "bg-panel ring-2 ring-warn" : "bg-panel ring-2 ring-white/15";
            return (
              <li key={phase} id={phaseId(phase)} className="relative scroll-mt-20 pb-1 last:pb-0">
                <button className={`flex w-full items-center gap-3 rounded-2xl py-2 pr-2 text-left transition-colors duration-150 ${isOpen ? "" : "hover:bg-white/[0.03]"}`}
                  onClick={() => toggle(phase)} aria-expanded={isOpen}>
                  <span className={`relative z-10 grid h-[23px] w-[23px] shrink-0 place-items-center rounded-full text-[11px] font-bold ${dot}`}>
                    {state === "done" ? "✓" : ""}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className={`block truncate text-[15px] font-semibold ${phase === live ? "text-text" : state === "done" ? "text-dim" : ""}`}>{phase}</span>
                    <span className={`block text-[12px] ${state === "late" || state === "soon" ? "text-warn" : "text-faint"}`}>{ring?.line}</span>
                  </span>
                  <span className="num shrink-0 text-[13px] text-dim">{items.length - left.length}/{items.length}</span>
                  <Icon name="chevron" size={14} className={`shrink-0 text-faint transition-transform duration-150 ${isOpen ? "rotate-90" : ""}`} />
                </button>
                {isOpen && (
                  <div className={`mb-2 ml-[34px] rounded-2xl px-3 ${phase === live ? "bg-white/[0.03] ring-1 ring-glow/25" : "bg-white/[0.02]"} animate-rise`}>
                    {shown.length === 0 ? <p className="py-3 text-[13px] text-faint">All done here.</p> : (
                      <StepList>
                        {shown.map((i) => (
                          <StepRow key={i.key} i={i} next={n?.key === i.key} busy={busy === i.key} open={open === i.key}
                            onToggle={() => setOpen(open === i.key ? null : i.key)} onMark={(s) => void mark(i.key, s)} />
                        ))}
                      </StepList>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      </section>

      <CardBoundary name="Horizon90"><Horizon90 version={basil.version} /></CardBoundary>
      {owner && <CardBoundary name="InstallPlan"><InstallPlanCard version={basil.version} /></CardBoundary>}
      <CardBoundary name="Burndown"><Burndown items={data.items} movedIn={data.moved_in} /></CardBoundary>
      <CardBoundary name="WeekCapacity"><WeekCapacity basil={basil} /></CardBoundary>
      <CardBoundary name="WeekPlanCard"><WeekPlanCard basil={basil} /></CardBoundary>
      <CardBoundary name="WeekReview"><WeekReview basil={basil} /></CardBoundary>
      {owner && <>
      <CardBoundary name="CourseworkCard"><CourseworkCard basil={basil} /></CardBoundary>
      <CardBoundary name="VAHubCard"><VAHubCard basil={basil} /></CardBoundary>
      <CardBoundary name="ClientsCard"><ClientsCard basil={basil} /></CardBoundary>
      </>}
      <Streaks basil={basil} />
    </div>
  );
}
