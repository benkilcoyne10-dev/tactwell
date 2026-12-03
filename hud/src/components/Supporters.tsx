import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Person = { id: number; name: string; helps: string[]; contact: string; status: string; note: string;
  offered_on: string; last_contact: string };
export type SupportersT = { total: number; confirmed: number; by_help: Record<string, number>;
  waiting: { id: number; name: string; days: number }[]; line: string; people: Person[] };

const HELPS = ["signatures", "doors", "calls", "events", "yard sign", "social", "rides"];
const NEXT: Record<string, string> = { offered: "asked", asked: "confirmed", confirmed: "active", active: "active", declined: "offered" };
const TONE: Record<string, string> = { offered: "text-warn", asked: "text-dim", confirmed: "text-glow", active: "text-glow", declined: "text-faint line-through" };

export function useSupporters(version: number) {
  return useData<SupportersT>("/api/supporters", version);
}

/** Who offered to help the run, what they'll do, where each stands. Tap a status to move them along. */
export default function Supporters({ version }: { version: number }) {
  const { data, reload } = useSupporters(version);
  const [name, setName] = useState("");
  const [helps, setHelps] = useState<string[]>([]);
  if (!data) return null;
  const act = async (path: string, body: unknown, ok?: string) => {
    try { await post(path, body); if (ok) toast(ok, { tone: "done", icon: "tasks" }); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
  };
  const add = async () => {
    if (name.trim().length < 2) return;
    await act("/api/supporters", { name, helps }, `Added ${name.trim()}`);
    setName(""); setHelps([]);
  };
  return (
    <div className="mt-2 rounded-xl border border-edge bg-ink/40 p-3">
      {data.line && <p className="mb-2 text-[12.5px] leading-snug text-dim">{data.line}.</p>}
      <ul className="space-y-1">
        {data.people.map((p) => (
          <li key={p.id} className="flex items-center gap-2 text-[13px]">
            <span className="min-w-0 flex-1 truncate">
              {p.name}
              {p.helps.length > 0 && <span className="text-faint"> · {p.helps.join(", ")}</span>}
            </span>
            <button className={`chip shrink-0 py-0.5 text-[11px] ${TONE[p.status] ?? ""}`}
              title={p.status === "active" ? "Active" : `Tap: ${NEXT[p.status]}`}
              onClick={() => p.status !== "active" && void act(`/api/supporters/${p.id}`, { status: NEXT[p.status] })}>
              {p.status}
            </button>
            {p.status !== "declined" && p.status !== "active" && (
              <button className="shrink-0 text-[11px] text-faint hover:text-bad" title="They can't after all"
                onClick={() => void act(`/api/supporters/${p.id}`, { status: "declined" })}>✕</button>
            )}
          </li>
        ))}
      </ul>
      <form className="mt-2.5 flex flex-col gap-1.5" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <div className="flex gap-2">
          <input className="input min-w-0 flex-1" value={name} onChange={(e) => setName(e.target.value)}
            placeholder="Who offered to help?" aria-label="Supporter's name" />
          <button className="btn" type="submit" disabled={name.trim().length < 2}>Add</button>
        </div>
        {name.trim().length > 1 && (
          <div className="flex flex-wrap gap-1">
            {HELPS.map((h) => (
              <button key={h} type="button" aria-pressed={helps.includes(h)}
                className={`chip py-0.5 text-[11px] ${helps.includes(h) ? "chip-glow" : ""}`}
                onClick={() => setHelps((cur) => cur.includes(h) ? cur.filter((x) => x !== h) : [...cur, h])}>{h}</button>
            ))}
          </div>
        )}
      </form>
    </div>
  );
}
