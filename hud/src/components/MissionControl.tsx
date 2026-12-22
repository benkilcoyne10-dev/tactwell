import { Suspense, lazy, useState } from "react";
import { post } from "../api";
import { NAME } from "../brand";
import { STATUS_TONE, betChip, daysLeftLabel, focalMission, missionLine, ringLabel, type Council, type Mission, type MissionBoard } from "../missions";
import type { Basil } from "../useBasil";
import type { Leading } from "../leading";
import AutonomyLadder from "./AutonomyLadder";
import CountUp from "./CountUp";
import Ring from "./Ring";
import SinceSlept from "./SinceSlept";
import Sparkline from "./Sparkline";
import { toast } from "./Toasts";
import { useData } from "./useData";

const MissionJournal = lazy(() => import("./MissionJournal"));

const TEXT = { glow: "text-glow", warn: "text-warn", bad: "text-bad", faint: "text-faint" };
const FOLD = "flex cursor-pointer list-none items-center justify-between text-[14px]";
const CHEV = <span className="text-faint transition-transform group-open:rotate-90">›</span>;
const failed = (e: unknown) => { toast((e as Error).message || "That didn't save", { tone: "warn" }); };

/** The things that move this mission, counted over seven days, with a "+1" on the ones only the user can count. */
function Inputs({ id, version }: { id: string; version: number }) {
  const [undo, setUndo] = useState("");
  const { data, reload } = useData<Leading>("/api/leading", version, 5 * 60000);
  const g = data?.missions.find((x) => x.mission === id);
  if (!g?.rows.length) return null;
  const send = (name: string, back = false) =>
    post("/api/leading/log", { mission: id, name, undo: back }).then(() => { void reload(); setUndo(back ? "" : name); }, failed);
  return (
    <div>
    <p className="mb-1.5 text-[12px] text-faint">Last 7 days</p>
    <ul className="space-y-1.5">
      {g.rows.map((r) => (
        <li key={r.name} className="flex items-center gap-2 text-[13px]">
          <span className="num w-10 shrink-0 text-right text-[16px]"><CountUp value={r.n} /></span>
          <span className="min-w-0 flex-1 truncate text-dim">{r.label}{r.was && <span className="text-faint"> · {r.was}</span>}</span>
          {undo === r.name && <button className="text-[12px] text-faint hover:text-text" onClick={() => void send(r.name, true)}>Undo</button>}
          {r.tap && <button className="chip px-2.5 py-0.5" aria-label={`Log one ${r.name}`} onClick={() => void send(r.name)}>+1</button>}
        </li>
      ))}
    </ul>
    </div>
  );
}

/** One mission: where it stands in one line, and the one step that moves it. The lead mission says its step large.
 *  A tap opens the rest. */
function Card({ m, lead, version, reload }: { m: Mission; lead: boolean; version: number; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const tone = STATUS_TONE[m.status];
  const size = lead ? 76 : 56;
  return (
    <li className={`deck-card p-4 ${lead ? "deck-card-glow sm:p-5 lg:col-span-2" : ""}`}>
      <button className="flex w-full items-start gap-4 text-left" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Ring value={m.progress ?? 0} max={1} size={size} stroke={lead ? 6 : 5} color={`var(--color-${tone.tone})`}
          label={`${Math.round((m.progress ?? 0) * 100)} percent of the target`}>
          <span className={`num ${lead ? "text-[17px]" : "text-[13px]"}`}>{ringLabel(m)}</span>
        </Ring>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-3 text-[13px] text-dim">
            <span className="truncate font-semibold">{m.name}</span>
            <span className="shrink-0 text-[12px] text-faint">{daysLeftLabel(m.days_left)}</span>
          </span>
          {m.next_move && (
            <span className={`mt-1 block text-text ${lead ? "deck-display text-[22px] leading-snug sm:text-[26px]" : "text-[15.5px] font-medium leading-snug"}`}>
              {m.next_move.move}
            </span>
          )}
          <span className="mt-1 block text-[12.5px] text-faint">
            <span className={TEXT[tone.tone]}>{tone.glyph} {tone.word}</span> · {missionLine(m)}
          </span>
        </span>
      </button>
      {open && (
        <div className="mt-4 space-y-4 border-t border-edge pt-4 animate-rise">
          {m.next_move && <p className="text-[13px] text-dim">{m.next_move.why}</p>}
          {m.detail ? <p className="text-[13px] text-dim">{m.detail}</p> : null}
          {m.team_line && <p className="text-[13px] text-faint">{m.team_line}</p>}
          <Sparkline values={m.trend} days={m.trend.length} label={`${m.name}, last ${m.trend.length} days`} w={220} h={36} color={`var(--color-${tone.tone})`} />
          {m.metric !== "manual" && <Inputs id={m.id} version={version} />}
          <Suspense fallback={null}><MissionJournal id={m.id} version={version} /></Suspense>
        </div>
      )}
      {m.proposed && (
        <button className="btn btn-primary mt-3" onClick={() => void post(`/api/missions/${encodeURIComponent(m.id)}`, { state: "active" })
          .then(() => { toast(`${m.name} is yours now`); reload(); }, failed)}>Make it mine</button>
      )}
    </li>
  );
}

/** Sunday's war council: three bets, and the blocks held for them, each with its yes. Drawn once one was held. */
function WarCouncil({ version }: { version: number }) {
  const { data, reload } = useData<{ council: Council | null }>("/api/warcouncil", version, 30 * 60000);
  const c = data?.council;
  if (!c) return null;
  const answer = (id: string, yes: boolean) => void post(`/api/warcouncil/blocks/${encodeURIComponent(id)}`, { yes }).then(reload, failed);
  return (
    <section className="deck-card space-y-3 p-4" aria-label="War council">
      <div className="deck-eyebrow">This week's bets</div>
      <ol className="space-y-1.5">
        {c.bets.map((b, i) => (
          <li key={b.mission} className={`flex gap-3 text-[14px] ${b.state === "skipped" ? "opacity-50" : ""}`}>
            <span className="num text-faint">{i + 1}</span>
            <span>{b.move} <span className="text-faint">· {b.name}</span>{betChip(b) && <span className="chip ml-2">{betChip(b)}</span>}</span>
          </li>
        ))}
      </ol>
      {c.blocks.filter((b) => b.state === "proposed").map((b) => (
        <div key={b.id} className="flex items-center gap-2 text-[13px]">
          <span className="min-w-0 flex-1 truncate text-dim">{b.label} · {b.title}</span>
          <button className="btn btn-primary" onClick={() => answer(b.id, true)}>Yes</button>
          <button className="btn btn-ghost" onClick={() => answer(b.id, false)}>No</button>
        </div>
      ))}
    </section>
  );
}

/** Missions: one next step each, the one that matters most first. Numbers come from the server's real data; a mission
 *  with nothing to measure yet folds away instead of filling the page. */
export default function MissionControl({ basil }: { basil: Basil }) {
  const v = basil.version;
  const { data, reload } = useData<MissionBoard>("/api/missions", v, 5 * 60000);
  if (!data) return <div className="deck-card h-64 animate-pulse" />;
  const lead = focalMission(data.missions);
  const rest = data.missions.filter((m) => m !== lead);
  const live = rest.filter((m) => m.value != null || m.proposed), bare = rest.filter((m) => m.value == null && !m.proposed);
  return (
    <div className="space-y-4">
      <h2 className="sr-only">Missions</h2>
      {!data.missions.length && <p className="deck-card p-5 text-[15px] text-dim">Nothing here yet. Tell {NAME} what you want done and by when, like "I want to run a 10K by May."</p>}
      <ul className="grid gap-3 lg:grid-cols-2">
        {[...(lead ? [lead] : []), ...live].map((m) => (
          <Card key={m.id} m={m} lead={m === lead} version={v} reload={() => void reload()} />
        ))}
      </ul>
      <SinceSlept version={v} />
      <WarCouncil version={v} />
      {bare.length > 0 && (
        <details className="deck-card group p-4">
          <summary className={FOLD}><span>Nothing to measure yet <span className="text-faint">· {bare.length}</span></span>{CHEV}</summary>
          <ul className="mt-2 space-y-1 text-[13px] text-dim">{bare.map((m) => <li key={m.id}>{m.name} <span className="text-faint">· starts with the first of your {m.unit}</span></li>)}</ul>
        </details>
      )}
      <details className="deck-card group p-4">
        <summary className={FOLD}><span>What {NAME} does without asking</span>{CHEV}</summary>
        <div className="mt-3"><AutonomyLadder version={v} /></div>
      </details>
    </div>
  );
}
