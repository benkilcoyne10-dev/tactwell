import { NAME } from "../brand";
import { useFlags } from "./FlagSwitch";
import { useState } from "react";
import { api, post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { TileHead } from "./Tile";
import { splitFacts, type Fact } from "../facts";

type Facts = { facts: Fact[]; filled: number; total: number };
type Thermo = { text: string; fits: boolean | null; saved: boolean; system?: string; terminals?: string[]; c_wire?: boolean };

/** Fill once, ask forever: "Basil, where's the water shutoff?" answers from here. */
export default function HouseFacts({ basil }: { basil: Basil }) {
  const { owner } = useFlags(basil.version);
  const { data, reload } = useData<Facts>("/api/house/facts", basil.version);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [thermo, setThermo] = useState<Thermo | null>(null);
  const [reading, setReading] = useState(false);
  if (!data) return <div className="panel h-40 animate-pulse" />;
  const checkPhoto = async (file: File) => {
    setReading(true);
    try { setThermo(await api<Thermo>("/api/house/thermostat-photo", { method: "POST", body: file })); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't read that photo", { tone: "warn" }); }
    finally { setReading(false); }
  };
  const save = async (key: string) => {
    try { await post(`/api/house/facts/${key}`, { value: draft }); setEditing(null); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
  };
  const { filled, empty } = splitFacts(data.facts);
  const open = data.facts.find((f) => f.key === editing);
  const edit = (f: Fact) => { setEditing(f.key); setDraft(f.value); };
  return (
    <div className="deck-card p-5">
      <TileHead icon="home" hue="amber" title="House facts">
<span className="num text-[13px] text-dim">{data.filled}/{data.total}</span>
      </TileHead>
      {filled.length > 0 && (
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {filled.map((f) => (
            <button key={f.key} className="press rounded-2xl bg-raised px-3.5 py-2.5 text-left" onClick={() => edit(f)}>
              <span className="block truncate text-[11px] uppercase tracking-wide text-faint">{f.label}</span>
              <span className="line-clamp-2 text-[14px] leading-snug">{f.value}</span>
            </button>
          ))}
        </div>
      )}
      {empty.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {empty.map((f) => <button key={f.key} className="chip press" title={f.hint} onClick={() => edit(f)}>+ {f.label}</button>)}
        </div>
      )}
      {open && (
        <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void save(open.key); }}>
          <input aria-label={open.label} autoFocus className="input min-w-0 flex-1" value={draft} placeholder={open.hint} onChange={(e) => setDraft(e.target.value)} />
          <button className="btn btn-primary" type="submit">Save</button>
          <button className="btn-ghost px-2 text-[12px]" type="button" onClick={() => setEditing(null)}>Cancel</button>
        </form>
      )}
      {/* checks one particular thermostat model: only where it was set up for it */}
      {owner && <div className="mt-3 rounded-2xl bg-raised p-3">
        <div className="flex items-center gap-2">
          <span className="flex-1 text-[13px]">Thermostat wiring</span>
          <label className={`chip cursor-pointer ${reading ? "opacity-60" : ""}`}>
            {reading ? "Reading…" : "Check from a photo"}
            <input type="file" accept="image/*" capture="environment" className="hidden" disabled={reading}
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void checkPhoto(f); }} />
          </label>
        </div>
        {thermo ? (
          <div className="mt-1.5 text-[13px] leading-snug">
            {thermo.system && thermo.fits !== null && (
              <div className="mb-1 flex flex-wrap gap-1">
                <span className="chip">{thermo.system}</span>
                <span className="chip">{thermo.c_wire ? "C-wire" : "no C-wire"}</span>
                <span className="chip">{thermo.fits ? "the thermostat fits" : "the thermostat doesn't fit"}</span>
              </div>
            )}
            <div className="text-dim">{thermo.text}</div>
            {thermo.saved && <div className="mt-1 text-[11px] text-faint">Saved to Furnace above.</div>}
          </div>
        ) : (
          <div className="mt-1 text-[11px] text-faint">Cover off, letters readable: {NAME} names the system and whether the the thermostat fits.</div>
        )}
      </div>}
      <div className="mt-2 text-[11px] text-faint">No passwords or codes: {NAME} reads these aloud.</div>
    </div>
  );
}
