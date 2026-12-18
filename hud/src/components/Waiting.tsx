import { NAME } from "../brand";
import { useState } from "react";
import { api } from "../api";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";
import CountUp from "./CountUp";
import { useGlide } from "../glide";

type Row = { id: string; what: string; who: string; days: number; late: boolean; source: string; unblocks?: string;
  since?: string; by?: string; arrived?: { on: string; sender: string; subject: string } };
type Suggest = { what: string; who: string; unblocks: string; match: string };
type Board = { waiting: Row[]; mail: Row[]; arrived: Row[]; suggestions: Suggest[] };
const EMPTY = { what: "", who: "", unblocks: "", by: "" };
const waited = (n: number) => (n <= 0 ? "since today" : `${n} day${n === 1 ? "" : "s"}`);

/** "Waiting on others": what people and agencies owe you. Pending stays neutral; color only for arrived or past date. */
export default function Waiting({ version }: { version: number }) {
  const { data, error, reload } = useData<Board>("/api/waiting", version, 5 * 60000);
  const [at, setAt] = useState("");
  const [form, setForm] = useState<typeof EMPTY | null>(null);
  const rows = useGlide<HTMLUListElement>();
  if (!data) {
    return error ? <Card className="p-4 text-[13px] text-dim">The waiting list shows up after {NAME}'s next restart.</Card>
      : <div className="deck-card h-40 animate-pulse" />;
  }
  const send = async (path: string, json: object) => {
    try { await api(path, { method: "POST", json }); setForm(null); setAt(""); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
  };
  const row = (r: Row) => (
    <li key={r.id} data-glide={r.id} className="py-2.5">
      <button className="flex w-full items-start gap-3 text-left" aria-expanded={at === r.id}
        onClick={() => setAt(at === r.id ? "" : r.id)}>
        <span className="min-w-0 flex-1">
          <span className="block text-[14px] font-medium leading-snug">{r.what}</span>
          <span className={`mt-0.5 block text-[12px] ${r.late ? "text-warn" : "text-faint"}`}>
            {r.arrived ? (r.arrived.sender ? `${r.arrived.sender}: ${r.arrived.subject}` : "Arrived")
              : `${waited(r.days)}${r.late ? " · past its date" : ""}${r.who ? ` · ${r.who}` : ""}`}
          </span>
        </span>
        {r.arrived && <span className="text-glow" aria-label="Arrived">✓</span>}
      </button>
      {at === r.id && (
        <div className="mt-2 animate-rise text-[12.5px] leading-relaxed text-dim">
          {r.unblocks && <p>Unblocks: {r.unblocks}</p>}
          {r.since && <p>Waiting since {r.since}{r.by ? ` · expected by ${r.by}` : ""}</p>}
          {r.source === "mail" ? <p>From your sent mail. Close it under Tasks &amp; loops.</p> : (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              <button className="chip chip-glow py-1 text-[11.5px]"
                onClick={() => void send(`/api/waiting/${r.id}`, { status: r.arrived ? "waiting" : "arrived" })}>
                {r.arrived ? "Still waiting" : "It arrived"}
              </button>
              <button className="chip py-1 text-[11.5px]" onClick={() => void send(`/api/waiting/${r.id}`, { status: "stopped" })}>
                Remove
              </button>
            </div>
          )}
        </div>
      )}
    </li>
  );
  const open = data.waiting.length + data.mail.length;
  return (
    <Card className="p-4">
      <TileHead icon="send" hue="amber" title="Waiting on others">
        <span className="text-[12px] text-faint"><CountUp value={open} /> waiting{data.arrived.length ? <> · <CountUp value={data.arrived.length} /> arrived</> : ""}</span>
      </TileHead>
      {open + data.arrived.length === 0 && <p className="mt-3 text-[13px] text-dim">Nothing on the list.</p>}
      <ul ref={rows} className="mt-1 divide-y divide-white/[0.05]">{[...data.arrived, ...data.waiting, ...data.mail].map(row)}</ul>
      {form ? (
        <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); void send("/api/waiting", form); }}>
          {([["what", "What you're waiting for"], ["who", "From whom"], ["unblocks", "What it unblocks"]] as const).map(([k, label]) => (
            <input key={k} className="input w-full" value={form[k]} placeholder={label} aria-label={label}
              onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
          ))}
          <input className="input w-full" type="date" value={form.by} aria-label="Expected by"
            onChange={(e) => setForm({ ...form, by: e.target.value })} />
          <div className="flex gap-2">
            <button className="btn-primary" disabled={form.what.trim().length < 2}>Add</button>
            <button type="button" className="btn" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="mt-2 flex flex-wrap gap-1.5">
          <button className="chip chip-glow py-1 text-[11.5px]" onClick={() => setForm({ ...EMPTY })}>Add</button>
          {data.suggestions.map((s) => (
            <button key={s.what} className="chip py-1 text-[11.5px]" onClick={() => void send("/api/waiting", s)}>+ {s.what}</button>
          ))}
        </div>
      )}
    </Card>
  );
}
