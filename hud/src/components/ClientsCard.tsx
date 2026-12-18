import { useState } from "react";
import type { Basil } from "../useBasil";
import { post } from "../api";
import ClientReport from "./ClientReport";
import { useFlags } from "./FlagSwitch";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Client = { id: number; name: string; stage: string; goal: string; start_date: string; next_touch: string; next_what: string;
  last_touch: string; notes: { day: string; text: string }[]; weeks_in: number | null; trial: string; touch_in: number | null; channel?: string;
  checkin?: string; form?: string };
/** The lead pipeline (basil/cos/pipeline.py): by where conversations came from, and the leads going cold. */
type Pipe = { channels: { channel: string; label: string; lead: number; trial: number; paying: number; alumni: number; lost: number; total: number }[];
  stalled: { id: number; name: string; days: number }[]; line: string; labels: Record<string, string>;
  options?: string[] };
const CHANNELS = ["referral", "gym", "online", "other"];  // the server's own list (options) wins
type Board = { clients: Client[]; counts: Record<string, number>; due: { id: number; name: string; what: string; late: number }[];
  quiet: { id: number; name: string; days: number }[]; line: string };

const NEXT: Record<string, string> = { lead: "trial", trial: "paying", paying: "alumni" };
const TONE: Record<string, string> = { lead: "text-dim", trial: "text-warn", paying: "text-glow", alumni: "text-faint", lost: "text-faint line-through" };

/** Acme Coaching clients, lead → trial → paying → alumni: tap a stage to move someone along, open them for
 * their goal, notes and next touchpoint. Private to the user; it lives on Plan, never on shared screens. */
export default function ClientsCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Board>("/api/crm", basil.version);
  const [name, setName] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [touch, setTouch] = useState("");
  const [what, setWhat] = useState("");
  const [showPast, setShowPast] = useState(false);
  const flags = useFlags(basil.version);
  const [report, setReport] = useState<Client | null>(null);
  // also hidden while the running server doesn't know the feature yet (built before a restart)
  const reportsOn = flags.switches.some((s) => s.id === "23-client-progress-reports") && flags.on("23-client-progress-reports");
  const pipeOn = flags.on("23-lead-pipeline");
  const pipe = useData<Pipe>("/api/pipeline", basil.version).data; // switched off: the route 404s and nothing shows
  if (!data) return null;
  const act = async (path: string, body: unknown, ok?: string) => {
    try { await post(path, body); if (ok) toast(ok, { tone: "done", icon: "tasks" }); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
  };
  const flagged = new Set([...data.due.map((d) => d.id), ...data.quiet.map((q) => q.id)]);
  const shown = data.clients.filter((c) => showPast || (c.stage !== "alumni" && c.stage !== "lost"));
  const past = data.clients.length - data.clients.filter((c) => c.stage !== "alumni" && c.stage !== "lost").length;
  return (
    <div className="panel">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="walk" size={12} /> Coaching clients</span>
      </div>
      {data.line && <div className="mt-1.5 text-[14px] leading-snug">{data.line}</div>}
      {pipeOn && pipe && pipe.channels.length > 0 && (
        <div className="mt-2" aria-label="Lead pipeline">
          {pipe.line && <div className="text-[12.5px] leading-snug text-warn">{pipe.line}</div>}
          <div className="mt-1 flex flex-wrap gap-1.5">
            {pipe.channels.map((ch) => (
              <span key={ch.channel || "none"} className={`chip py-0.5 text-[11px] ${ch.paying ? "chip-glow" : ""}`}
                title={`${ch.lead} lead · ${ch.trial} trial · ${ch.paying} paying`}>
                {ch.label} {ch.total}{ch.paying ? ` · ${ch.paying} client${ch.paying === 1 ? "" : "s"}` : ""}
              </span>
            ))}
          </div>
        </div>
      )}
      <ul className="mt-2 space-y-1.5">
        {shown.map((c) => (
          <li key={c.id} className="text-[13px]">
            <div className="flex items-center gap-2">
              <button className={`min-w-0 flex-1 truncate text-left hover:text-glow ${flagged.has(c.id) ? "text-warn" : ""}`}
                aria-expanded={open === c.id} onClick={() => { setOpen(open === c.id ? null : c.id); setNote(""); setTouch(c.next_touch); setWhat(c.next_what); }}>
                {c.name}
                <span className="text-faint">{c.weeks_in !== null ? ` · week ${c.weeks_in + 1}` : c.trial ? ` · ${c.trial}` : c.goal ? ` · ${c.goal}` : ""}</span>
              </button>
              {c.next_touch && <span className="shrink-0 text-[11px] text-faint" title={c.next_what}>{c.touch_in !== null && c.touch_in <= 0 ? "due" : c.next_touch.slice(5)}</span>}
              <button className={`chip shrink-0 py-0.5 text-[11px] ${TONE[c.stage] ?? ""}`} title={NEXT[c.stage] ? `Tap: ${NEXT[c.stage]}` : c.stage}
                onClick={() => NEXT[c.stage] && void act(`/api/crm/${c.id}`, { stage: NEXT[c.stage] }, `${c.name}: ${NEXT[c.stage]}`)}>{c.stage}</button>
            </div>
            {open === c.id && (
              <div className="mt-1.5 space-y-1.5 rounded-xl border border-edge bg-ink/40 p-2.5 text-[12.5px]">
                {c.goal && <div><span className="text-faint">Goal </span>{c.goal}</div>}
                {pipeOn && pipe && (
                  <label className="flex items-center gap-1.5 text-faint">From
                    <select className="input py-0.5 text-[12px]" value={c.channel ?? ""} aria-label="Where they came from"
                      onChange={(e) => void act(`/api/pipeline/${c.id}/channel`, { channel: e.target.value }, "Saved where they came from")}>
                      <option value="" disabled>pick one</option>
                      {[...(pipe.options ?? CHANNELS), ...(c.channel && !(pipe.options ?? CHANNELS).includes(c.channel) ? [c.channel] : [])]
                        .map((k) => <option key={k} value={k}>{pipe.labels[k] ?? k}</option>)}
                    </select>
                  </label>
                )}
                {c.checkin && <div className="whitespace-pre-line text-dim">{c.checkin}</div>}
                {c.form && <a className="block text-glow" href={c.form} target="_blank" rel="noreferrer">check-in form</a>}
                {c.notes.slice(-3).reverse().map((n, i) => (
                  <div key={i} className="text-dim"><span className="text-faint">{n.day.slice(5)} </span>{n.text}</div>
                ))}
                <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); if (note.trim()) void act(`/api/crm/${c.id}`, { note }, "Note saved").then(() => setNote("")); }}>
                  <input className="input min-w-0 flex-1" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (counts as a touch)" aria-label="Note" />
                  <button className="btn" type="submit" disabled={!note.trim()}>Save</button>
                </form>
                <form className="flex flex-wrap gap-1.5" onSubmit={(e) => { e.preventDefault(); void act(`/api/crm/${c.id}`, { next_touch: touch, next_what: what }, "Touchpoint set"); }}>
                  <input className="input w-36" type="date" value={touch} onChange={(e) => setTouch(e.target.value)} aria-label="Next touchpoint" />
                  <input className="input min-w-0 flex-1" value={what} onChange={(e) => setWhat(e.target.value)} placeholder="What (week 4 check-in)" aria-label="What the touchpoint is" />
                  <button className="btn" type="submit">Set</button>
                </form>
                <div className="flex gap-3 text-[11.5px] text-faint">
                  <button className="hover:text-text" onClick={() => void act(`/api/crm/${c.id}`, { touched: true }, "Logged a touch today")}>talked today</button>
                  {reportsOn && <button className="hover:text-text" onClick={() => setReport(c)}>progress report</button>}
                  {c.stage !== "lost" && c.stage !== "alumni" && <button className="hover:text-bad" onClick={() => void act(`/api/crm/${c.id}`, { stage: "lost" })}>lost</button>}
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
      {past > 0 && <button className="mt-1.5 text-[11.5px] text-faint hover:text-text" onClick={() => setShowPast((s) => !s)}>{showPast ? "hide alumni" : `${past} alumni or lost`}</button>}
      <form className="mt-2.5 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim().length > 1) void act("/api/crm", { name }, `Added ${name.trim()} as a lead`).then(() => setName("")); }}>
        <input className="input min-w-0 flex-1" value={name} onChange={(e) => setName(e.target.value)} placeholder="New lead's name" aria-label="New lead" />
        <button className="btn" type="submit" disabled={name.trim().length < 2}>Add lead</button>
      </form>
      {report && <ClientReport cid={report.id} name={report.name} onClose={() => setReport(null)} />}
    </div>
  );
}
