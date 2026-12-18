import { NAME } from "../brand";
import { md } from "../clock";
import { useEffect, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { standingChip, teamTiles } from "../team";
import DoingNow from "./DoingNow";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { useGlide } from "../glide";

type Verdict = { approved: boolean; reason: string };
type Step = { tool: string; kind: string; ok?: boolean; result?: string; verdict?: Verdict };
/** A hunt round's call: a find worth your yes, or the best it saw. */
type Find = { found: boolean; why: string; item?: string; source?: string; price_usd?: number; total_usd?: number; url?: string };
export type Work = {
  id: number; employee: string; emoji: string; task: string; kind: string; status: string; report: string;
  headline: string; steps: Step[]; assigned_by: string; started_at: number; finished_at: number | null;
  cost_usd: number; response: string; verdict?: Find | null; next_actions?: string[];
};
type Member = {
  key: string; name: string; emoji: string; title: string; brief: string;
  standing: { task: string; at: string; days: string; kind?: string } | null;
  working: { id: number; task: string }[]; jobs_done: number; last: Work | null;
  toolbelt: { name: string; tier: string }[];
};
type StaffData = { staff: Member[]; work: Work[]; spice: Work | null };

export const ago = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return md(ts * 1000);
};
const TILE_TONE: Record<string, string> = { glow: "text-glow", warm: "text-warm", faint: "text-text" };
const TONE: Record<string, string> = { done: "text-glow", working: "text-glow", failed: "text-bad", stopped: "text-faint" };

function MemberCard({ m, onChange }: { m: Member; onChange: () => void }) {
  const [task, setTask] = useState("");
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const send = async () => {
    const t = task.trim();
    if (t.length < 3) return;
    setBusy(true);
    try {
      await post(`/api/staff/${m.key}/assign`, { task: t });
      setTask("");
      toast(`${m.emoji} ${m.name} is on it`, { tone: "info" });
    } catch (e) {
      toast((e as Error).message || `Couldn't reach ${m.name}`, { tone: "warn" });
    } finally {
      setBusy(false);
      onChange();
    }
  };
  const letGo = async () => {
    try { await post(`/api/staff/${m.key}/let-go`); toast(`${m.name} has left the staff`, { tone: "done" }); }
    catch { toast("Couldn't do that", { tone: "warn" }); }
    onChange();
  };
  const waiting = m.toolbelt.filter((t) => t.tier === "waiting").length;
  return (
    <li className="deck-card flex flex-col gap-2 p-3.5">
      <div className="flex items-start gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-white/[0.06] text-[20px]" aria-hidden="true">{m.emoji || "•"}</span>
        <div className="min-w-0 flex-1">
          <p className="text-[14.5px] font-semibold leading-tight">{m.name}</p>
          <p className="text-[12px] text-dim">{m.title}</p>
        </div>
        <span className={`mt-1 flex items-center gap-1.5 text-[11px] ${m.working.length ? "text-glow" : "text-faint"}`}>
          <span className={`dot ${m.working.length ? "bg-glow animate-pulse" : "bg-white/25"}`} />
          {m.working.length ? "working" : `${m.jobs_done} done`}
        </span>
      </div>
      {m.working.map((w) => <p key={w.id} className="truncate text-[12px] text-glow" title={w.task}>On it: {w.task}</p>)}
      {m.last && !m.working.length && (
        <p className="line-clamp-2 text-[12.5px] leading-snug text-dim" title={m.last.report}>
          <span className="text-faint">{ago(m.last.started_at)} · </span>{m.last.headline || m.last.status}
        </p>
      )}
      {m.standing && (
        <p className="flex min-w-0 items-center gap-2 text-[11.5px] text-faint"
          title={`${m.standing.task}${m.standing.kind === "watch" ? " Free unless something is new." : ""}`}>
          <span className="chip shrink-0 py-0 text-[10.5px]">{standingChip(m.standing)}</span>
          <span className="truncate">{m.standing.task}</span>
        </p>
      )}
      {waiting > 0 && <p className="text-[11px] text-faint">{waiting} skill{waiting > 1 ? "s" : ""} on the toolbelt wait for your approval in Skills</p>}
      <div className="mt-auto flex items-center gap-2 pt-1">
        <input className="input min-w-0 flex-1 py-1.5 text-[12.5px]" value={task} placeholder={`Give ${m.name} a task…`}
          aria-label={`Task for ${m.name}`} disabled={busy} onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void send(); }} />
        <button className="chip shrink-0 py-1 text-[12px]" disabled={busy || task.trim().length < 3} onClick={() => void send()}>
          {busy ? "…" : "Send"}
        </button>
      </div>
      <div className="flex justify-end">
        {leaving ? (
          <span className="flex items-center gap-2 text-[11px]">
            <span className="text-dim">Let {m.name} go?</span>
            <button className="text-bad hover:underline" onClick={() => void letGo()}>Yes</button>
            <button className="text-faint hover:text-text" onClick={() => setLeaving(false)}>No</button>
          </span>
        ) : (
          <button className="text-[11px] text-faint hover:text-bad" onClick={() => setLeaving(true)}>Let go</button>
        )}
      </div>
    </li>
  );
}

/** A hunt's find: what, how much, where, and your answer (in ends the hunt; you buy it yourself). */
function FindCard({ w, onChange }: { w: Work; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const v = w.verdict!;
  const price = v.total_usd ?? v.price_usd;
  const answer = async (response: "in" | "pass") => {
    setBusy(true);
    try {
      await post(`/api/staff/work/${w.id}/respond`, { response });
      toast(response === "in" ? "The hunt is over. It's yours to buy." : `${w.employee} keeps hunting`, { tone: "done" });
    } catch {
      toast("Couldn't save that", { tone: "warn" });
    } finally {
      setBusy(false);
      onChange();
    }
  };
  return (
    <div className="ml-7 mt-1.5 rounded-xl border border-glow/30 bg-glow/[0.06] p-2.5">
      <p className="text-[12.5px] font-medium">
        {v.item || "A find"}{price ? ` · $${Math.round(price).toLocaleString()}` : ""}{v.source ? ` · ${v.source}` : ""}
      </p>
      {v.why && <p className="mt-0.5 text-[12px] leading-snug text-dim">{v.why}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {v.url && <a className="chip py-0.5 text-[12px]" href={v.url} target="_blank" rel="noopener noreferrer">Open listing</a>}
        {w.response === "" ? (
          <>
            <button className="btn-primary py-0.5 text-[12px]" disabled={busy} onClick={() => void answer("in")}>I'm in</button>
            <button className="chip py-0.5 text-[12px]" disabled={busy} onClick={() => void answer("pass")}>Keep looking</button>
          </>
        ) : (
          <span className="text-[11.5px] text-faint">{w.response === "in" ? "You're in: the hunt is over" : "You passed: still hunting"}</span>
        )}
      </div>
    </div>
  );
}

function WorkRow({ w, onChange }: { w: Work; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <li data-glide={w.id} className="border-t border-white/[0.06] py-2 first:border-t-0">
      <button className="flex w-full items-start gap-2 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="w-5 shrink-0 text-center" aria-hidden="true">{w.emoji}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[12.5px]"><span className="font-medium">{w.employee}</span> · {w.task}</span>
          <span className="block truncate text-[12px] text-dim">{w.status === "working" ? "working on it…" : w.headline}</span>
        </span>
        <span className={`shrink-0 text-[11px] ${TONE[w.status] ?? "text-faint"}`}>{w.response === "in" ? "you're in" : w.response === "pass" ? "passed" : ago(w.started_at)}</span>
      </button>
      {w.verdict?.found && <FindCard w={w} onChange={onChange} />}
      {open && (
        <div className="ml-7 mt-1.5 space-y-2">
          {w.report && <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed">{w.report}</p>}
          {w.next_actions?.map((a, i) => (
            <div key={a} className="flex items-center gap-2 text-[12.5px]">
              <span className="min-w-0 flex-1">→ {a}</span>
              <button className="chip py-0.5 text-[11.5px] hover:text-text" onClick={() => post(`/api/staff/work/${w.id}/task`, { index: i })
                .then(() => toast("On your board", { tone: "done" }), () => toast("Couldn't add that", { tone: "warn" }))}>Task</button>
            </div>
          ))}
          {w.steps.length > 0 && (
            <ul className="space-y-0.5 text-[11.5px] text-faint">
              {w.steps.map((s, i) => (
                <li key={i}>
                  <span className="font-mono">{s.tool}</span>
                  {s.verdict ? (s.verdict.approved
                    ? <span className="text-glow"> · {NAME} OK'd it: {s.verdict.reason}</span>
                    : <span className="text-warn"> · {NAME} said no: {s.verdict.reason}</span>)
                    : s.kind === "refused" ? <span className="text-warn"> · out of reach</span> : s.ok === false ? <span className="text-bad"> · failed</span> : null}
                </li>
              ))}
            </ul>
          )}
          <p className="text-[11px] text-faint">
            {w.assigned_by === "basil" ? `${NAME} assigned it` : "You asked"}{w.kind === "spice" ? " · daily spice" : w.kind === "hunt" ? " · deal hunt" : w.kind === "watch" ? " · security watch" : ""}
            {w.cost_usd ? ` · $${w.cost_usd.toFixed(3)}` : ""}
          </p>
        </div>
      )}
    </li>
  );
}

/** Basil's staff: who works for him, what each is on, and what they've done. They answer to Basil (he assigns
 *  the work and OKs every change); you can hand any of them a task here or let them go. */
export default function Team({ basil }: { basil: Basil }) {
  const [fast, setFast] = useState(false);
  const { data, reload } = useData<StaffData>("/api/staff", basil.version, fast ? 4000 : 60000);
  const working = Boolean(data?.staff.some((m) => m.working.length));
  useEffect(() => setFast(working), [working]);  // check back every few seconds while someone's working
  const [rules, setRules] = useState(false);
  const [allWork, setAllWork] = useState(false);
  const workRows = useGlide<HTMLUListElement>(); // earlier jobs slide down under a new one
  if (!data) return null;
  const tiles = teamTiles(data.staff, data.work);
  // a find waiting for your answer never hides behind "More"
  const work = allWork ? data.work : data.work.filter((w, i) => i < 4 || (w.verdict?.found && w.response === ""));
  const hidden = data.work.length - work.length;
  return (
    <div className="space-y-4">
      <DoingNow version={basil.version} />
      <div className="deck-card p-4">
        <div className="deck-eyebrow">{NAME}'s staff</div>
        <div className={`mt-3 grid gap-2 ${tiles.length > 3 ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-3"}`}>
          {tiles.map((t) => (
            <div key={t.word} className="rounded-xl bg-raised px-2.5 py-2">
              <div className={`num text-[22px] leading-none ${TILE_TONE[t.tone]}`}>{t.n}</div>
              <div className="mt-1 truncate text-[11px] text-faint">{t.word}</div>
            </div>
          ))}
        </div>
        <button className="mt-2.5 text-[11.5px] text-faint hover:text-dim" aria-expanded={rules} onClick={() => setRules((o) => !o)}>
          {rules ? "Less" : "More: what they can and can't do"}
        </button>
        {rules && (
          <p className="mt-1.5 text-[12px] leading-relaxed text-dim">
            They answer to {NAME}: he hands out the work and OKs anything that changes a list (a task, a reminder, a draft).
            They read, research and report; nothing gets sent as you, and the house, the PC and money stay with {NAME}.
            Ask {NAME} to hire someone new, or give anyone here a task.
          </p>
        )}
      </div>
      {data.staff.length === 0 ? (
        <p className="text-[12.5px] text-dim">No one on staff right now. Ask {NAME} to hire someone.</p>
      ) : (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {data.staff.map((m) => <MemberCard key={m.key} m={m} onChange={() => void reload()} />)}
        </ul>
      )}
      {data.work.length > 0 && (
        <div className="deck-card p-4">
          <div className="deck-eyebrow mb-1">Recent work</div>
          <ul ref={workRows}>{work.map((w) => <WorkRow key={w.id} w={w} onChange={() => void reload()} />)}</ul>
          {(hidden > 0 || allWork) && (
            <button className="mt-1 text-[12px] text-faint hover:text-dim" aria-expanded={allWork} onClick={() => setAllWork((o) => !o)}>
              {allWork ? "Less" : `More (${hidden})`}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
