import { NAME } from "../brand";
import { useState } from "react";
import type { Basil } from "../useBasil";
import { post } from "../api";
import { eventTitle, placeName } from "../lib";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Appt = { title: string; start: string; location: string; all_day: boolean; source: string; day: string; id?: number };
type Row = { id: number; kind: string; title: string; on_date: string; status: string; note: string; source: string;
  days_left?: number | null; overdue?: boolean; file?: string };
type Hub = { transfer?: Row[]; submitted?: Row[]; appointments: Appt[]; tasks: Row[]; timeline: Row[]; line: string; open_tasks: number; mail_connected: boolean };

const KINDS: [string, string][] = [["vre", "VR&E task"], ["claim", "claim note"], ["appeal", "appeal note"], ["appointment", "appointment"], ["submitted", "sent to VA"], ["transfer", "care transfer"]];
const SEC = "mt-2 space-y-0.5 border-t border-edge pt-2";
const short = (iso: string) => { const d = new Date(`${iso.slice(0, 10)}T12:00:00`); return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const at = (a: Appt) => a.all_day ? short(a.day) : new Date(a.start).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** VA hub: appointments (calendar + VA mail), VR&E counselor tasks with due dates, and the claim/appeal timeline. */
export default function VAHubCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Hub>("/api/va", basil.version);
  const [kind, setKind] = useState("vre");
  const [title, setTitle] = useState("");
  const [date, setDate] = useState("");
  const [more, setMore] = useState(false);
  const [file, setFile] = useState("");
  if (!data) return null;
  const act = async (path: string, body: unknown, ok?: string) => {
    try { await post(path, body); if (ok) toast(ok, { tone: "done", icon: "tasks" }); await reload(); return true; }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); return false; }
  };
  const add = async () => {
    if (title.trim().length < 3) return;
    if (await act("/api/va", { kind, title, date, file: kind === "submitted" ? file : "" }, "Added to the VA hub")) {
      setTitle(""); setDate(""); setFile("");
    }
  };
  const remove = (id: number) => <button className="shrink-0 text-[11px] text-faint hover:text-bad" aria-label="Remove" onClick={() => void act(`/api/va/${id}/remove`, {})}>✕</button>;
  const check = (t: Row, label: string) => <button className={`h-4 w-4 shrink-0 rounded-md border ${t.status === "done" ? "border-glow bg-glow/30" : "border-edge-strong hover:border-glow"}`}
    aria-label={label} onClick={() => void act(`/api/va/${t.id}`, { status: t.status === "done" ? "open" : "done" })} />;
  const dated = (r: Row, label: string) => (
    <li key={r.id} className="flex gap-2">
      <span className="w-14 shrink-0 text-faint">{r.on_date ? short(r.on_date) : ""}</span>
      <span className="w-12 shrink-0 text-faint">{label}</span>
      <span className="min-w-0 flex-1 truncate" title={r.note || r.file || r.title}>{r.title}</span>
      {r.file && <span className="chip shrink-0">copy kept</span>}
      {r.source !== "email" && remove(r.id)}
    </li>
  );
  const open = data.tasks.filter((t) => t.status === "open");
  const done = data.tasks.filter((t) => t.status !== "open");
  return (
    <div className="panel">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="tasks" size={12} /> VA</span>
        {!data.mail_connected && <span className="ml-auto text-[11.5px] text-faint">VA mail and calendar connect with Gmail</span>}
      </div>
      {data.line && <div className="mt-1.5 text-[14px] leading-snug">{data.line}</div>}
      {data.appointments.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-[13px]">
          {data.appointments.slice(0, 4).map((a, i) => (
            <li key={`${a.start}-${i}`} className="flex gap-2">
              <span className="w-32 shrink-0 text-faint">{at(a)}</span>
              <span className="min-w-0 flex-1 truncate">{eventTitle(a.title)}{placeName(a.location) && <span className="text-faint"> · {placeName(a.location)}</span>}</span>
              {a.source === "email" && <span className="shrink-0 text-[11px] text-faint" title="From a VA email, not on your calendar">mail</span>}
            </li>
          ))}
        </ul>
      )}
      {data.tasks.length > 0 && (
        <ul className={`${SEC} text-[13px]`}>
          {[...open, ...(more ? done : [])].map((t) => (
            <li key={t.id} className="flex items-center gap-2">
              {check(t, t.status === "done" ? "Reopen" : "Done")}
              <span className={`min-w-0 flex-1 truncate ${t.status === "done" ? "text-faint line-through" : ""}`}>{t.title}</span>
              {t.on_date && <span className={`shrink-0 text-[11.5px] ${t.overdue ? "text-bad" : t.days_left !== null && t.days_left !== undefined && t.days_left <= 3 ? "text-warn" : "text-faint"}`}>
                {t.overdue ? "past due" : `due ${short(t.on_date)}`}</span>}
            </li>
          ))}
          {done.length > 0 && <li><button className="text-[11.5px] text-faint hover:text-text" onClick={() => setMore((m) => !m)}>{more ? "hide done" : `${done.length} done`}</button></li>}
        </ul>
      )}
      {data.timeline.length > 0 && (
        <ul className={`${SEC} text-[12.5px] text-dim`}>
          {data.timeline.slice(0, 5).map((r) => dated(r, r.kind === "vre" ? "VR&E" : r.kind))}
        </ul>
      )}
      {(data.transfer?.length ?? 0) > 0 && (
        <ul className={`${SEC} text-[13px]`}>
          <li className="text-[11.5px] text-faint">Care transfer to Springfield</li>
          {data.transfer!.map((t) => (
            <li key={t.id} className="flex items-center gap-2">
              {check(t, t.status === "done" ? "Not moved yet" : "Moved to the new clinic")}
              <span className={`min-w-0 flex-1 truncate ${t.status === "done" ? "text-faint" : ""}`} title={t.note || t.title}>{t.title}</span>
              <span className="shrink-0 text-[11.5px] text-faint">{t.status === "done" ? "at the new clinic" : "the old VA"}</span>
              {remove(t.id)}
            </li>
          ))}
        </ul>
      )}
      {(data.submitted?.length ?? 0) > 0 && (
        <ul className={`${SEC} max-h-24 overflow-y-auto text-[12.5px] text-dim`} aria-label="Sent to the VA">
          {data.submitted!.map((r) => dated(r, "sent"))}
        </ul>
      )}
      <form className="mt-2.5 flex flex-wrap gap-1.5" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <select className="input w-32" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
          {KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <input className="input min-w-0 flex-1" value={title} onChange={(e) => setTitle(e.target.value)}
          placeholder={kind === "vre" ? "What the counselor needs" : kind === "appointment" ? "Which appointment" : kind === "submitted" ? "What you sent" : kind === "transfer" ? "Which service or provider" : "Where it stands"} aria-label="What" />
        <input className="input w-36" type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label={kind === "vre" ? "Due date" : "Date"} />
        {kind === "submitted" && <input className="input w-full" value={file} onChange={(e) => setFile(e.target.value)}
          placeholder={`${NAME}-folder file to copy (optional)`} aria-label="File to keep a copy of" />}
        <button className="btn" type="submit" disabled={title.trim().length < 3}>Add</button>
      </form>
    </div>
  );
}
