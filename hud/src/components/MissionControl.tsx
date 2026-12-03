import { NAME } from "../brand";
import { lazy, Suspense, useState, type ReactNode } from "react";
import { post } from "../api";
import {
  STATUS_TONE, betChip, councilStamp, daysLeftLabel, fmt, focalMission, freshBlockers, paceVsPlan, ringDash, ringLabel, tally, tallyTiles,
  type Council, type Mission, type MissionBoard, type MissionStatus,
} from "../missions";
import type { Basil } from "../useBasil";
import type { LeadGroup, Leading } from "../leading";
import { threadsHead, topThreads, type MThreadBoard, type MThreadRow } from "../missionthreads";
import Moonshot from "./Moonshot";
import SinceSlept from "./SinceSlept";
import MissionHours from "./MissionHours";
import AutonomyLadder from "./AutonomyLadder";
import Sparkline from "./Sparkline";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { useFlags } from "./FlagSwitch";

// the campaign war room: its own chunk, fetched only when the user opens it from the school board mission
const WarRoom = lazy(() => import("./WarRoom"));
const MissionJournal = lazy(() => import("./MissionJournal"));
const MissionReplay = lazy(() => import("./MissionReplay"));

// class strings this page repeats, written once (the bundle budget counts every byte)
const EMPTY_LINE = "mt-2 text-[13px] text-dim";
const RULED = "mt-2 divide-y divide-white/[0.06]";
const SMALL = "text-[11.5px] text-faint";
const FOLD = "flex cursor-pointer list-none items-center justify-between text-[14px]";
const CHEV = <span className="text-faint transition-transform group-open:rotate-90">›</span>;
const TREND = { up: "text-glow", down: "text-warn", flat: "" };

type Project = { slug: string; title: string; path: string; notes: number; decisions: number; tasks: number; timeline: number };

/** Project files Basil keeps for the user ("Basil, start a project file on X"): each a folder in his workspace. */
function ProjectFilesCard({ version }: { version: number }) {
  const { data } = useData<{ projects: Project[] }>("/api/projects", version);
  const ps = data?.projects ?? [];
  return (
    <section className="deck-card p-5" aria-label="Project files">
      <div className="deck-eyebrow">Project files</div>
      {ps.length === 0 ? (
        <p className={EMPTY_LINE}>None yet · say "start a project file on …"</p>
      ) : (
        <ul className={RULED}>
          {ps.map((p) => (
            <li key={p.slug} className="flex flex-wrap items-baseline justify-between gap-2 py-2 text-[13px]">
              <span className="text-text">{p.title}</span>
              <span className={SMALL}>
                {p.decisions} decisions · {p.tasks} tasks · {p.notes} notes · {p.timeline} on the timeline · {p.path}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

type NetPerson = { name: string; role: string; last: string; days: number | null; cold: boolean; ask: string };
type Network = { missions: { id: string; name: string; line: string; count: number; people: NetPerson[] }[]; total: number };

/** Who can help each mission, when the user last talked to them and the next ask; the ones going cold lead. */
function NetworkCard({ version }: { version: number }) {
  const { data } = useData<Network>("/api/network", version, 10 * 60000);
  const [open, setOpen] = useState<string | null>(null);
  if (!data) return null;
  return (
    <section className="deck-card p-5" aria-label="Network">
      <div className="deck-eyebrow">Network</div>
      {data.total === 0 ? (
        <p className={EMPTY_LINE}>No one mapped yet · people cards that say how someone helps land here</p>
      ) : (
        <ul className={RULED}>
          {data.missions.map((g) => (
            <li key={g.id} className="py-2">
              <button className="flex w-full items-baseline justify-between gap-3 text-left text-[13px]" aria-expanded={open === g.id}
                onClick={() => setOpen(open === g.id ? null : g.id)}>
                <span className="text-text">{g.name}</span>
                <span className={SMALL}>{g.line}</span>
              </button>
              {open === g.id && (
                <ul className="mt-2 space-y-1.5">
                  {g.people.map((p) => (
                    <li key={p.name + p.role} className="text-[12.5px]">
                      <span className="text-text">{p.name}</span>
                      <span className="text-faint"> · {p.role} · </span>
                      <span className={p.cold ? "text-warn" : "text-dim"}>{p.days == null ? "never talked" : p.days === 0 ? "today" : `${p.days} d ago`}</span>
                      <div className="text-[12px] text-dim">{p.ask}</div>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// the small label over each part of a mission card (Needs, Doing, Inputs, Threads, Next move), written once
const LBL = "text-[11.5px] font-semibold text-faint";
const ROW = "flex items-center gap-2 text-[12.5px]";
const GROW = "min-w-0 flex-1 truncate text-dim";
const TEXT: Record<string, string> = { glow: "text-glow", warn: "text-warn", bad: "text-bad", faint: "text-faint" };
const STROKE: Record<string, string> = {
  glow: "var(--color-glow)", warn: "var(--color-warn)", bad: "var(--color-bad)", faint: "var(--color-faint)",
};

function Badge({ status }: { status: MissionStatus }) {
  const s = STATUS_TONE[status];
  return (
    <span className={`inline-flex items-center gap-1 text-[11px] font-medium ${TEXT[s.tone]}`}>
      <span aria-hidden="true">{s.glyph}</span>{s.word}
    </span>
  );
}

/** Progress toward the target as a ring; the fill carries the status, the track is a quiet step of the ink. */
function Ring({ m, size = 68 }: { m: Mission; size?: number }) {
  const r = size / 2 - 5;
  const [drawn, gap] = ringDash(m.progress, r);
  const tone = STATUS_TONE[m.status].tone;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img"
        aria-label={m.progress != null ? `${Math.round(m.progress * 100)} percent of the target` : "no target yet"}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--color-edge-strong)" strokeWidth="4" />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={STROKE[tone]} strokeWidth="4" strokeLinecap="round"
          strokeDasharray={`${drawn} ${gap}`} transform={`rotate(-90 ${size / 2} ${size / 2})`}
          className="transition-[stroke-dasharray] duration-1000 ease-[var(--ease-out)] motion-reduce:transition-none" />
      </svg>
      <span className="absolute inset-0 grid place-items-center font-mono text-[13px] font-medium tabular-nums text-text">
        {ringLabel(m)}
      </span>
    </div>
  );
}

/** The inputs that predict this mission's outcome, last 7 days; a "+1" on the ones only the user can count, and an
 *  Undo for a mis-tap (today's latest only). POST /api/leading/log answers with the fresh counts. */
function Inputs({ g, onLogged }: { g?: LeadGroup; onLogged: () => void }) {
  const [undo, setUndo] = useState<string | null>(null);
  const rs = g?.rows ?? [];
  if (!g || !rs.length) return null;
  const send = async (name: string, back = false) => {
    try {
      await post("/api/leading/log", { mission: g.mission, name, undo: back });
      onLogged();
      setUndo(back ? null : name);
    } catch (e) { toast((e as Error).message || "Couldn't log that", { tone: "warn" }); }
  };
  return (
    <Part label="Inputs · last 7 days">
        {rs.map((r) => (
          <li key={r.name} className={ROW}>
            <span className="num w-14 shrink-0 text-right text-[15px] text-text">{r.n}</span>
            <span className={GROW}>{r.label}{r.was && <span className="text-faint"> · {r.was}</span>}</span>
            {undo === r.name && <button className="text-[11.5px] text-faint hover:text-text" onClick={() => void send(r.name, true)}>Undo</button>}
            {r.tap && <button className="chip px-2.5 py-0.5 text-[12px]" aria-label={`Log one ${r.name}`}
              onClick={() => void send(r.name)}>+1</button>}
          </li>
        ))}
    </Part>
  );
}

/** One labelled list under a ruled line on a mission card (Inputs, Threads). */
function Part({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="border-t border-edge pt-3">
      <div className={LBL}>{label}</div>
      <ul className="mt-1.5 space-y-1">{children}</ul>
    </div>
  );
}

/** The mail threads filed under this mission (GET /api/mission-threads): waiting ones first (an amber dot), each
 *  opening in Gmail. Read-only; no mail filed shows nothing. */
function Threads({ r }: { r?: MThreadRow }) {
  const head = threadsHead(r);
  if (!head) return null;
  return (
    <Part label={`Threads · ${head}`}>
        {topThreads(r).map((t) => (
          <li key={t.thread} className={ROW}>
            <span aria-hidden="true" className={t.waiting ? "text-warn" : "text-faint"}>•</span>
            <a href={t.link || undefined} target="_blank" rel="noreferrer" className={GROW}>
              {t.subject}<span className="text-faint"> · {t.from}</span></a>
          </li>
        ))}
    </Part>
  );
}

function Card({ m, onSaved, onWarRoom, inputs, onLogged, threads, version }: { m: Mission; onSaved: () => void;
  onWarRoom?: () => void; inputs?: LeadGroup; onLogged: () => void; threads?: MThreadRow; version: number }) {
  const [busy, setBusy] = useState(false);
  const [journal, setJournal] = useState(false);
  const [replay, setReplay] = useState(false);
  const [why, setWhy] = useState(false);
  const pace = paceVsPlan(m);
  const blockers = freshBlockers(m);
  const mo = m.momentum;
  const trend = mo && <button className={`num text-[12px] ${TREND[mo.dir]}`} aria-label={mo.line}
    onClick={() => toast(mo.line)}>{mo.chip}</button>;
  const confirm = async () => {
    setBusy(true);
    try {
      await post(`/api/missions/${encodeURIComponent(m.id)}`, { state: "active" });
      toast(`${m.name} is yours now`);
      onSaved();
    } catch (e) { toast((e as Error).message || "Couldn't confirm that", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  return (
    <li className="deck-card flex flex-col gap-3 p-4">
      <div className="flex items-start gap-3.5">
        <Ring m={m} />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="truncate text-[15px] font-medium text-text">{m.name}</h3>
            <span className="shrink-0 font-mono text-[11px] tabular-nums text-faint">{daysLeftLabel(m.days_left)}</span>
          </div>
          <div className="mt-0.5 flex items-center gap-2"><Badge status={m.status} />{trend}</div>
          <p className="mt-1 text-[12.5px] tabular-nums text-dim">
            {m.value != null
              ? <>{fmt(m.value)}{m.target ? ` of ${fmt(m.target)}` : ""} {m.unit}{m.detail ? <span className="text-faint"> · {m.detail}</span> : null}</>
              : <span className="text-faint">{m.outcome}</span>}
          </p>
        </div>
      </div>

      {(pace || m.trend.length >= 3) && (
        <div className="flex items-center justify-between gap-3 border-t border-edge pt-3">
          {pace ? (
            <dl className="grid grid-cols-2 gap-x-4 text-[12px]">
              <dt className={LBL}>Needs</dt>
              <dt className={LBL}>Doing</dt>
              <dd className="tabular-nums text-text">{pace.need}</dd>
              <dd className={`tabular-nums ${pace.enough ? "text-glow" : "text-dim"}`}>{pace.actual}</dd>
            </dl>
          ) : <span className="text-[12px] text-faint">{m.pace?.line || ""}</span>}
          {m.trend.length >= 3 && <Sparkline values={m.trend} label={`${m.name}, last ${m.trend.length} days`} w={72} h={20}
            color={STROKE[STATUS_TONE[m.status].tone]} />}
        </div>
      )}

      <Inputs g={inputs} onLogged={onLogged} />

      <Threads r={threads} />

      {m.next_move && (
        <button type="button" className="rounded-xl bg-raised px-3 py-2.5 text-left" aria-expanded={why}
          onClick={() => setWhy((v) => !v)}>
          <div className={LBL}>Next move</div>
          <p className="mt-0.5 text-[13.5px] text-text">{m.next_move.move}</p>
          <p className={`mt-0.5 text-[12px] leading-snug text-dim ${why ? "" : "line-clamp-1"}`}>{m.next_move.why}</p>
        </button>
      )}

      {m.team_line && <p className={SMALL}>{m.team_line}</p>}

      {blockers.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {blockers.map((b) => <span key={b} className="chip chip-warn max-w-full truncate text-[11px]">{b}</span>)}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {onWarRoom && <button className="btn" onClick={onWarRoom}>Open the war room</button>}
        <button className="btn btn-ghost" aria-expanded={journal} onClick={() => setJournal((v) => !v)}>Journal</button>
        {m.replay && <button className="btn btn-ghost" aria-expanded={replay} onClick={() => setReplay((v) => !v)}>Replay</button>}
      </div>
      {journal && <Suspense fallback={null}><MissionJournal id={m.id} version={version} /></Suspense>}
      {replay && <Suspense fallback={null}><MissionReplay id={m.id} version={version} /></Suspense>}

      {m.proposed && (
        <div className="mt-auto flex items-center justify-between gap-3">
          <span className={SMALL}>
            {m.target_by === "basil" ? `${NAME}'s proposal, target included.` : `${NAME}'s proposal.`}
          </span>
          <button className="btn btn-primary" disabled={busy} onClick={() => void confirm()}>Make it mine</button>
        </div>
      )}
    </li>
  );
}

/** The weekly war council: Basil's read of the week, the three bets and the blocks he proposes, each waiting for
 *  a yes. Held on Sunday evening when this page opens, or now with the button. Nothing goes on the calendar. */
function WarCouncil({ version }: { version: number }) {
  const { data, reload } = useData<{ council: Council | null; due: boolean }>("/api/warcouncil", version, 30 * 60000);
  const [busy, setBusy] = useState(false);
  const [full, setFull] = useState(false);
  const act = async (path: string, body: object) => {
    setBusy(true);
    try { await post(path, body); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't do that", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  if (!data) return null;
  const c = data.council;
  if (!c) {
    return (
      <section className="deck-card flex items-center justify-between gap-3 p-4" aria-label="War council">
        <div>
          <div className="deck-eyebrow">War council</div>
          <p className="mt-1.5 text-[13px] text-dim">Held Sunday evening: the week reviewed, three bets, time blocked for them.</p>
        </div>
        <button className="btn shrink-0" disabled={busy} onClick={() => void act("/api/warcouncil", {})}>Hold it now</button>
      </section>
    );
  }
  return (
    <section className="deck-card p-4" aria-label="War council">
      <div className="flex items-baseline justify-between gap-3">
        <div className="deck-eyebrow">War council</div>
        <span className="font-mono text-[11px] text-faint">{councilStamp(c)}</span>
      </div>
      <button type="button" className="mt-2 block text-left" aria-expanded={full} onClick={() => setFull((v) => !v)}>
        <p className={`text-[14px] leading-relaxed text-text ${full ? "" : "line-clamp-3"}`}>{c.summary}</p>
        {!full && c.summary.length > 160 && <span className="text-[11.5px] text-faint underline underline-offset-2">More</span>}
      </button>
      {c.bets.length > 0 && (
        <ol className="mt-3 space-y-1.5 border-t border-edge pt-3">
          {c.bets.map((b, i) => (
            <li key={b.mission} className="flex gap-3 text-[13px]">
              <span className="font-mono text-faint">{i + 1}</span>
              <span className={b.state === "skipped" ? "opacity-50" : ""}>
                <span className="text-text">{b.move}</span> <span className="text-faint">· {b.name}</span>
                {betChip(b) && <span className="chip ml-2 text-[10.5px]">{betChip(b)}</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
      {c.blocks.length > 0 && (
        <ul className="mt-3 space-y-2 border-t border-edge pt-3">
          {c.blocks.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
              <span className="min-w-0"><span className="font-mono tabular-nums text-dim">{b.label}</span> <span className="text-faint">· {b.title}</span></span>
              {b.state === "proposed" ? (
                <span className="flex gap-1.5">
                  <button className="btn btn-primary" disabled={busy} onClick={() => void act(`/api/warcouncil/blocks/${encodeURIComponent(b.id)}`, { yes: true })}>Yes</button>
                  <button className="btn btn-ghost" disabled={busy} onClick={() => void act(`/api/warcouncil/blocks/${encodeURIComponent(b.id)}`, { yes: false })}>No</button>
                </span>
              ) : <span className={b.state === "accepted" ? "text-glow" : "text-faint"}>{b.state === "accepted" ? "Yes: add it to your calendar" : "Declined"}</span>}
            </li>
          ))}
        </ul>
      )}
      <button className="mt-3 text-[11.5px] text-faint hover:text-text" disabled={busy}
        onClick={() => void act("/api/warcouncil", { refresh: true })}>Refresh from the latest data</button>
    </section>
  );
}

type Proposal = { id: string; name: string; unit: string; why: string; action: string; target: number | null;
  value: number | null; by?: string; was?: number | null; was_deadline?: string | null };
type Reset = { quarter: string; next: string; days_left: number; due: boolean; counts: Record<MissionStatus, number>;
  decisions: unknown[]; lessons: unknown[]; proposals: Proposal[] };

/** The quarter in review and next quarter's proposals. A number from measured pace takes one tap (target and date),
 *  with Undo; everything else says why the number is the user's. Open on its own in the quarter's last ten days. */
function QuarterCard({ version, onSaved }: { version: number; onSaved: () => void }) {
  const { data, reload } = useData<Reset>("/api/quarterly", version, 30 * 60000);
  const [undo, setUndo] = useState<Proposal | null>(null);
  if (!data?.proposals.length) return null;
  const set = async (p: Proposal, back = false) => {
    try {
      await post(`/api/missions/${encodeURIComponent(p.id)}`,
        back ? { target: p.was, deadline: p.was_deadline } : { target: p.target, deadline: p.by });
      setUndo(back ? null : p);
      onSaved();
      await reload();
    } catch (e) { toast((e as Error).message || "Couldn't set that", { tone: "warn" }); }
  };
  return (
    <details className="deck-card group p-4" open={data.due || undefined}>
      <summary className={FOLD}>
        <span>Quarterly reset <span className={SMALL}>· {data.quarter} · {data.days_left} days left</span></span>
        {CHEV}
      </summary>
      <p className={EMPTY_LINE}>
        {tally(data.counts)} · {data.decisions.length} decisions · {data.lessons.length} lessons
      </p>
      <div className={`mt-3 ${LBL}`}>Proposed for {data.next}</div>
      <ul className={RULED}>
        {data.proposals.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="min-w-0 flex-1 basis-48">
              <div className="text-[13px] text-text">{p.name}</div>
              <div className={SMALL}>{p.why}{p.was ? ` · now ${fmt(p.was)}${p.was_deadline ? ` by ${p.was_deadline}` : ""}` : ""}</div>
            </div>
            {undo?.id === p.id ? <button className="btn btn-ghost" onClick={() => void set(undo, true)}>Undo</button>
              : p.action === "target" && p.target! > p.value! && (
                <button className="btn" onClick={() => void set(p)}>Set {fmt(p.target!)} by {p.by}</button>
              )}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Mission Control: one card per mission (progress ring, pace against plan, days left, the next move and what's
 *  blocking it), led by the one move that matters most right now. Every number is computed server-side from real
 *  data; a mission without data says so instead of guessing. */
export default function MissionControl({ basil }: { basil: Basil }) {
  const { data, reload } = useData<MissionBoard>("/api/missions", basil.version, 5 * 60000);
  const flags = useFlags(basil.version);
  const [room, setRoom] = useState(false);
  const leading = useData<Leading>("/api/leading", basil.version, 5 * 60000);
  const inputs = leading.data;
  const mail = useData<MThreadBoard>("/api/mission-threads", basil.version, 10 * 60000).data;
  if (!data) return <div className="deck-card h-64 animate-pulse" />;
  const roomOn = flags.on("23-campaign-war-room");
  const ms = data.missions;
  const lead = focalMission(ms);
  return (
    <div className="space-y-5">
      <header>
        <div className="deck-eyebrow">Mission Control</div>
        {ms.length ? (
          <div className="mt-2 grid grid-cols-3 gap-2" aria-label={tally(data.counts)}>
            {tallyTiles(data.counts).map((t) => (
              <div key={t.status} className="deck-card px-3.5 py-3">
                <div className={`num text-[28px] leading-none ${TEXT[t.tone]}`}>{t.n}</div>
                <div className="mt-1 truncate text-[12px] text-faint">{t.word}</div>
              </div>
            ))}
          </div>
        ) : <h2 className="deck-display mt-2 text-[28px] leading-tight">No missions yet</h2>}
        {data.proposed > 0 && (
          <p className="mt-2"><span className="chip chip-warm">{data.proposed} waiting for your yes</span></p>
        )}
      </header>

      {lead?.next_move && (
        <section className="deck-card deck-card-glow p-5" aria-label="The move that matters most">
          <div className="deck-eyebrow">The move that matters most · {lead.name}</div>
          <p className="deck-display mt-2 text-[22px] leading-snug sm:text-[26px]">{lead.next_move.move}</p>
          <p className="mt-1.5 line-clamp-2 text-[13px] text-dim">{lead.next_move.why}</p>
        </section>
      )}

      <SinceSlept version={basil.version} />

      {room && roomOn && (
        <Suspense fallback={<div className="deck-card h-48 animate-pulse" />}>
          <WarRoom basil={basil} onClose={() => setRoom(false)} />
        </Suspense>
      )}

      <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        {ms.map((m) => <Card key={m.id} m={m} version={basil.version} onSaved={() => void reload()} onLogged={() => void leading.reload()}
          inputs={inputs?.missions.find((g) => g.mission === m.id)}
          threads={flags.on("23-inbox-into-missions") ? mail?.missions.find((r) => r.id === m.id) : undefined}
          onWarRoom={m.id === "school-board" && roomOn && !room ? () => { setRoom(true); window.scrollTo({ top: 0 }); } : undefined} />)}
      </ul>

      {flags.on("23-hours-into-missions") && <MissionHours version={basil.version} />}

      <WarCouncil version={basil.version} />

      <QuarterCard version={basil.version} onSaved={() => void reload()} />

      {flags.on("23-network-map-for-the-missions") && <NetworkCard version={basil.version} />}

      {flags.on("23-project-files") && <ProjectFilesCard version={basil.version} />}

      {/* settings live at the bottom, the way goal apps keep "Streak goal ›" rows under the content */}
      <Moonshot version={basil.version} onMade={() => void reload()} />
      <details className="deck-card group p-4">
        <summary className={FOLD}>
          <span>Autonomy ladder</span>{CHEV}
        </summary>
        <div className="mt-3"><AutonomyLadder version={basil.version} /></div>
      </details>

      {flags.owner && <p className="text-[11px] text-faint">From the signature tracker, the coaching CRM, the move list and your workouts. Say "full report" to hear it.</p>}
    </div>
  );
}
