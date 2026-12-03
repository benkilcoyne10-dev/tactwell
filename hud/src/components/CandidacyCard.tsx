import { useState } from "react";
import { api, post, withToken } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import Supporters, { useSupporters } from "./Supporters";
import { toast } from "./Toasts";
import { useData } from "./useData";
import VoterTalks, { useVoterBrief } from "./VoterTalks";
import BoardDigests from "./BoardDigests";
import PetitionCheck from "./PetitionCheck";
import { shortDate, signaturePace } from "../whatif";

type Sheet = { id: string; date: string; count: number; where: string; note: string; walk?: string };
type RecordT = { name: string; date: string; kind: string; ref: string };

/** Dated records: photograph a sheet or a stamped form straight from the phone camera into Basil's folder. */
export function PhotoButton({ kind, refId, has, onDone }: { kind: "sheet" | "form"; refId: string; has: RecordT[]; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      await api(`/api/records/${kind}/${encodeURIComponent(refId)}`, { method: "POST", body: file,
        headers: { "Content-Type": file.type || "application/octet-stream" } });
      toast("Saved a dated copy", { icon: "tasks", tone: "done" });
      onDone();
    } catch (e) { toast((e as Error).message || "Couldn't save that photo", { tone: "warn" }); } finally { setBusy(false); }
  };
  return (
    <span className="flex shrink-0 items-center gap-1 text-[11px]">
      {has.length > 0 && (
        <a className="text-glow hover:underline" href={withToken(`/api/records/file/${encodeURIComponent(has[has.length - 1].name)}`)}
          target="_blank" rel="noreferrer" title={has.map((h) => h.name).join("\n")}>{has.length} photo{has.length === 1 ? "" : "s"}</a>
      )}
      <label className={`cursor-pointer text-faint hover:text-text ${busy ? "opacity-50" : ""}`} title="Photograph it for a dated record">
        {busy ? "saving…" : "+ photo"}
        <input type="file" accept="image/*,application/pdf" capture="environment" className="hidden" disabled={busy}
          onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
    </span>
  );
}
type Kit = { collected: number; sheets: Sheet[]; required_min: number | null; required_max: number | null; target: number | null;
  buffer_pct: number; per_day: number; days_left: number; passed: boolean; window_open: boolean; over_max: boolean; under_buffer: boolean;
  forms: { filed: number; total: number }; clerk: { answered: number; total: number }; status: string; show: boolean;
  collect_from: string; collect_by: string; today: string; sprint?: { line: string; next: string | null; outings: number } };

/** Drag signatures per day: the day the user reaches the minimum and the buffer, and the days to spare before Jan 5,
 *  skipping the days his calendar says he's away. */
function WhatIf({ kit, version }: { kit: Kit; version: number }) {
  const away = useData<{ available: boolean; days: Record<string, string> }>("/api/candidacy/away", version, 30 * 60000).data;
  const [perDay, setPerDay] = useState(() => Math.max(1, Math.min(30, kit.per_day || 5)));
  const awayDays = Object.keys(away?.days ?? {});
  const p = signaturePace({ perDay, have: kit.collected, min: kit.required_min, target: kit.target, from: kit.collect_from,
    today: kit.today, lastDay: kit.collect_by, away: awayDays });
  const by = shortDate(kit.collect_by);
  let line: string;
  if (kit.required_min === null) {
    line = `At ${perDay} a day you'd have ${p.byLastDay} by ${by}. Once the clerk gives the required number, this shows the day you reach it.`;
  } else if (p.reachMin === null) {
    line = `At ${perDay} a day you'd have ${p.byLastDay} by ${by}: short of the ${kit.required_min} required.`;
  } else {
    const buffer = kit.target === null ? "" : p.reachTarget ? `, the ${kit.target} buffer by ${shortDate(p.reachTarget)}` : `, but not the ${kit.target} buffer`;
    const spare = p.spareDays !== null && p.spareDays > 0 ? `, ${p.spareDays} day${p.spareDays === 1 ? "" : "s"} to spare` : "";
    line = `At ${perDay} a day: the ${kit.required_min} required by ${shortDate(p.reachMin)}${buffer}${spare}.`;
  }
  return (
    <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 animate-rise">
      <label className="flex items-center gap-3 text-[12px] text-dim">
        <span className="shrink-0">Signatures a day</span>
        <input type="range" min={1} max={30} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))}
          className="min-w-0 flex-1" style={{ accentColor: "var(--color-glow)" }} aria-label="Signatures per day" />
        <span className="w-6 text-right font-mono text-text">{perDay}</span>
      </label>
      <p className="mt-2 text-[13px] leading-snug" aria-live="polite">{line}</p>
      <p className="mt-1 text-[11.5px] text-faint">
        {awayDays.length > 0
          ? `Skips ${awayDays.length} day${awayDays.length === 1 ? "" : "s"} away: ${awayDays.slice(0, 4).map(shortDate).join(", ")}${awayDays.length > 4 ? ` and ${awayDays.length - 4} more` : ""} (from your calendar).`
          : away?.available ? "No days away on your calendar before Jan 5." : "Counts every day: no calendar to check days away."}
        {" "}Collecting {kit.today > kit.collect_from ? "from today" : `from ${shortDate(kit.collect_from)}`} to {by}; Jan 5 is for checking and filing.
      </p>
    </div>
  );
}

/** School board candidacy kit: days left to file, signatures against the clerk's range plus a buffer, forms and
 * clerk answers, and a quick way to log a filled sheet. On Today it only appears Dec 1 → Jan 5; Plan always has it. */
export default function CandidacyCard({ basil, always = false, onPlan }: { basil: Basil; always?: boolean; onPlan?: () => void }) {
  const { data, reload } = useData<Kit>("/api/candidacy", basil.version);
  const [count, setCount] = useState("");
  const [where, setWhere] = useState("");
  const [showSheets, setShowSheets] = useState(false);
  const [showPeople, setShowPeople] = useState(false);
  const [showTalks, setShowTalks] = useState(false);
  const [showBoard, setShowBoard] = useState(false);
  const [showWhatIf, setShowWhatIf] = useState(false);
  const [showCheck, setShowCheck] = useState(false);
  const people = useSupporters(basil.version).data;
  const talks = useVoterBrief(basil.version).data;
  const owed = talks?.follow_ups.filter((f) => f.late).length ?? 0;
  const records = useData<{ records: RecordT[] }>("/api/records", basil.version);
  const photos = records.data?.records ?? [];
  if (!data || (!always && !data.show)) return null;
  const walked = data.sheets.reduce((n, s) => n + (s.walk ? s.count : 0), 0);
  const goal = data.target ?? data.required_min;
  const pct = goal ? Math.min(100, Math.round((data.collected / goal) * 100)) : 0;
  const minPct = goal && data.required_min ? Math.min(100, Math.round((data.required_min / goal) * 100)) : null;
  const log = async () => {
    const n = Number(count);
    if (!n) return;
    try {
      await post("/api/candidacy/sheets", { count: n, where });
      setCount(""); setWhere("");
      toast(`Logged ${n} signature${n === 1 ? "" : "s"}`, { icon: "tasks", tone: "done" });
      await reload();
    } catch (e) { toast((e as Error).message || "Couldn't log that sheet", { tone: "warn" }); }
  };
  const remove = async (id: string) => {
    try { await post(`/api/candidacy/sheets/${id}/remove`); await reload(); } catch { toast("Couldn't remove that sheet", { tone: "warn" }); }
  };
  return (
    <div className={`${always ? "panel" : "deck-card relative overflow-hidden p-5 xl:col-span-2"}`}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="tasks" size={12} /> School board</span>
        <span className="ml-auto text-[12px] text-faint">
          {data.passed ? "Filing deadline passed" : data.days_left ? `${data.days_left} day${data.days_left === 1 ? "" : "s"} to file · Jan 5, 5 PM` : "Due today · 5 PM"}
        </span>
      </div>
      <div className={`mt-2 text-[15px] leading-snug ${data.over_max ? "text-warn" : ""}`}>{data.status}</div>
      {data.sprint && data.sprint.outings > 0 && (
        <p className="mt-1 text-[12.5px] leading-snug text-dim" title="From your own sheet log: signatures per outing">{data.sprint.line}</p>
      )}
      {goal ? (
        <div className="relative mt-3 h-2 overflow-hidden rounded-full bg-white/[0.06]" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div className={`h-full rounded-full ${data.under_buffer ? "bg-warn" : "bg-glow"}`} style={{ width: `${pct}%` }} />
          {minPct !== null && minPct < 100 && <span className="absolute inset-y-0 w-px bg-white/40" style={{ left: `${minPct}%` }} title={`${data.required_min} required`} />}
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
        <span className="chip">{data.forms.filed}/{data.forms.total} forms filed</span>
        <span className="chip">{data.clerk.answered}/{data.clerk.total} clerk answers</span>
        {data.sheets.length > 0 && (
          <button className="chip hover:text-text" onClick={() => setShowSheets((s) => !s)}>{data.sheets.length} sheet{data.sheets.length === 1 ? "" : "s"}</button>
        )}
        <button className={`chip hover:text-text ${people?.waiting.length ? "text-warn" : ""}`} aria-expanded={showPeople}
          title={people?.waiting.length ? `${people.waiting.length} offered and waiting to hear back` : "Volunteers and supporters"}
          onClick={() => setShowPeople((s) => !s)}>
          {people?.total ? `${people.confirmed}/${people.total} supporters` : "+ supporters"}
        </button>
        <button className={`chip hover:text-text ${owed ? "text-warn" : ""}`} aria-expanded={showTalks}
          title={talks?.line || "Voter conversations and the top-issues brief"}
          onClick={() => setShowTalks((s) => !s)}>
          {talks?.total ? `${talks.total} talk${talks.total === 1 ? "" : "s"}${talks.issues[0] ? ` · ${talks.issues[0].issue}` : ""}` : "+ voter talks"}
        </button>
        {!data.passed && (
          <button className="chip hover:text-text" aria-expanded={showWhatIf} onClick={() => setShowWhatIf((s) => !s)}
            title="Drag a daily pace and see when you'd reach the minimum and the buffer">what if</button>
        )}
        {!data.passed && (
          <a className="chip chip-glow" href="/?walk" title="Count signatures at the door on your phone, with or without a signal">door to door</a>
        )}
        <button className="chip chip-glow" aria-expanded={showCheck} onClick={() => setShowCheck((s) => !s)}
          title="Photograph a filled page and see which lines to fix">check a page</button>
        {always && <button className="chip hover:text-text" aria-expanded={showBoard} onClick={() => setShowBoard((s) => !s)}>board meetings</button>}
        {!always && onPlan && <button className="chip hover:text-text" onClick={onPlan}>call sheet ›</button>}
      </div>
      {showWhatIf && <WhatIf kit={data} version={basil.version} />}
      {showCheck && <PetitionCheck onAdded={() => void reload()} />}
      {showPeople && <Supporters version={basil.version} />}
      {showTalks && <VoterTalks version={basil.version} />}
      {showBoard && <BoardDigests version={basil.version} />}
      {showSheets && (
        <ul className="mt-2 space-y-0.5 text-[13px] text-dim">
          {data.sheets.map((s) => (
            <li key={s.id} className="flex items-center gap-2">
              <span className="w-20 shrink-0 text-faint">{s.date.slice(5)}</span>
              <span className="flex-1">{s.count}{s.where ? ` · ${s.where}` : ""}</span>
              <PhotoButton kind="sheet" refId={s.id} has={photos.filter((p) => p.kind === "sheet" && p.ref === s.id.toLowerCase())}
                onDone={() => void records.reload()} />
              <button className="text-[11px] text-faint hover:text-bad" onClick={() => void remove(s.id)}>remove</button>
            </li>
          ))}
        </ul>
      )}
      {walked > 0 && (
        <p className="mt-2 text-[12px] text-faint">{walked} counted door to door are already in the total: don't add those pages again.</p>
      )}
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); void log(); }}>
        <input className="input w-20" inputMode="numeric" value={count} onChange={(e) => setCount(e.target.value.replace(/\D/g, ""))} placeholder="# sigs" aria-label="Signatures on the sheet" />
        <input aria-label="Where the sheet was signed" className="input min-w-0 flex-1" value={where} onChange={(e) => setWhere(e.target.value)} placeholder="Where (optional)" />
        <button className="btn" type="submit" disabled={!Number(count)}>Log sheet</button>
      </form>
    </div>
  );
}
