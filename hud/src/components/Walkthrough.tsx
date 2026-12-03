import { NAME } from "../brand";
import { useState } from "react";
import { api, del, post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Reading = { id: string; reading: string; date: string };
type Meter = { meter: string; unit: string; first: Reading | null; latest: Reading | null; since: string };
type View = { meters: Meter[]; filed: { thing: string }[]; said?: string };
type Draft = Record<string, string> & { kind: string };

const LABEL: [string, string][] = [["appliance", "What it's on"], ["make", "Make"], ["model", "Model"], ["serial", "Serial"],
  ["filter_size", "Filter size"], ["manufactured", "Made"], ["room", "Room"]];
const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });

/** Moving day: photograph a label or a meter, fix any misread digit, save. */
export default function Walkthrough({ basil }: { basil: Basil }) {
  const { data, reload } = useData<View>("/api/house/walkthrough", basil.version);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [unsure, setUnsure] = useState<string[]>([]);
  const [cost, setCost] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [bill, setBill] = useState<{ meter: string; start: string; text: string } | null>(null);
  if (!data) return <div className="panel h-32 animate-pulse" />;
  const fail = (e: unknown, fallback: string) => toast((e as Error).message || fallback, { tone: "warn" });
  const set = (k: string, v: string) => setDraft((d) => (d ? { ...d, [k]: v } : d));
  const read = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setDraft(null);
    try {
      const { unsure: u, cost: c, ...fields } = await api<Draft & { unsure: unknown; cost: number }>("/api/house/walkthrough/photo",
        { method: "POST", body: file, headers: { "Content-Type": file.type || "application/octet-stream" } });
      setCost(c);
      if (fields.kind === "other") toast("No label or meter found. Get closer, straight on.", { tone: "warn" });
      else { setDraft(fields as Draft); setUnsure(u as string[]); }
    } catch (e) { fail(e, "Couldn't read that photo"); } finally { setBusy(false); }
  };
  const save = async () => {
    setBusy(true);
    try {
      const out = await post<View>("/api/house/walkthrough/save", draft);
      if (out.said) toast(out.said, { icon: "home", tone: "done" });
      setDraft(null);
      await reload();
    } catch (e) { fail(e, "Couldn't save that"); } finally { setBusy(false); }
  };
  const compare = async () => {
    if (!bill) return;
    try {
      const out = await post<{ text: string }>("/api/house/walkthrough/save", { kind: "bill", meter: bill.meter, start: bill.start });
      setBill({ ...bill, text: out.text });
    } catch (e) { fail(e, "Couldn't compare that"); }
  };
  const remove = async (m: Meter) => {
    const r = (m.latest ?? m.first)!;
    // a day-one reading can't be taken again, so name what goes before it does
    if (!window.confirm(`Remove the ${m.latest ? "latest" : "day-one"} ${m.meter} reading?\n\n${r.reading} ${m.unit}, ${day(r.date)}`)) return;
    try { await del(`/api/house/walkthrough/meter/${r.id}`); await reload(); } catch (e) { fail(e, "Couldn't remove that"); }
  };
  const blank = (kind: string, meter = ""): void => { setUnsure([]); setCost(null); setDraft({ kind, meter, reading: "", appliance: "" }); };
  return (
    <div className="panel">
      <span className="label">Move-in walkthrough</span>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <label className={`btn btn-primary cursor-pointer ${busy ? "opacity-50" : ""}`}>
          {busy ? "Working…" : "Photograph a label or meter"}
          <input type="file" accept="image/*" capture="environment" className="hidden" disabled={busy}
            onChange={(e) => { void read(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <button className="chip hover:text-text" onClick={() => blank("label")}>type a label</button>
      </div>
      {draft && (
        <form className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 animate-rise" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          {draft.kind === "meter" ? (
            <div className="flex gap-2">
              <select className="input" aria-label="Which meter" value={draft.meter} onChange={(e) => set("meter", e.target.value)}>
                <option value="">meter…</option>
                {data.meters.map((m) => <option key={m.meter} value={m.meter}>{m.meter}</option>)}
              </select>
              <input className="input min-w-0 flex-1 font-mono" inputMode="decimal" aria-label="Meter reading" placeholder="reading"
                value={draft.reading} onChange={(e) => set("reading", e.target.value)} />
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              {LABEL.map(([k, name]) => (
                <label key={k} className={`text-[11px] ${unsure.includes(k) ? "text-warn" : "text-faint"}`}>{name}{unsure.includes(k) ? " (check)" : ""}
                  <input className="input mt-0.5 w-full" value={draft[k] ?? ""} onChange={(e) => set(k, e.target.value)} />
                </label>
              ))}
            </div>
          )}
          {draft.kind === "meter" && unsure.includes("reading") && <p className="mt-2 text-[12px] text-warn">Check the digits against the meter.</p>}
          <div className="mt-3 flex items-center gap-2">
            <button className="btn btn-primary" type="submit" disabled={busy}>Save</button>
            <button className="btn-ghost" type="button" onClick={() => setDraft(null)}>Discard</button>
            {cost !== null && <span className="ml-auto text-[11px] text-faint">read for ${cost.toFixed(2)}</span>}
          </div>
        </form>
      )}
      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        {data.meters.map((m) => (
          <div key={m.meter} className="rounded-xl border border-white/[0.06] p-3">
            <div className="text-[11px] uppercase tracking-wide text-faint">{m.meter} · day one</div>
            {m.first ? (
              <>
                <div className="font-mono text-[24px] leading-tight text-glow">{m.first.reading}</div>
                <div className="text-[11.5px] text-faint">{day(m.first.date)} · {m.unit}</div>
                {m.since && <p className="mt-1 text-[12px] leading-snug text-dim">{m.since}</p>}
                <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
                  <button className="chip hover:text-text" onClick={() => blank("meter", m.meter)}>add reading</button>
                  <button className="chip hover:text-text" onClick={() => setBill({ meter: m.meter, start: "", text: "" })}>check a bill</button>
                  <button className="chip hover:text-bad" onClick={() => void remove(m)}>remove {m.latest ? "latest" : "it"}</button>
                </div>
              </>
            ) : (
              <button className="chip mt-2 hover:text-text" onClick={() => blank("meter", m.meter)}>type the reading</button>
            )}
          </div>
        ))}
      </div>
      {bill && (
        <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); void compare(); }}>
          <input className="input min-w-0 flex-1 font-mono" inputMode="decimal" aria-label={`Starting reading on the ${bill.meter} bill`}
            placeholder={`starting reading on the ${bill.meter} bill`} value={bill.start} onChange={(e) => setBill({ ...bill, start: e.target.value, text: "" })} />
          <button className="btn" type="submit" disabled={!bill.start}>Compare</button>
          {bill.text && <p className="w-full text-[13px] leading-snug" aria-live="polite">{bill.text}</p>}
        </form>
      )}
      {data.filed.length > 0 && <p className="mt-2 text-[12px] text-dim">Filed in the Manual: {data.filed.map((f) => f.thing).join(", ")}.</p>}
      <p className="mt-2 text-[11.5px] text-faint">Claude reads each photo once; {NAME} keeps no copy.</p>
    </div>
  );
}
