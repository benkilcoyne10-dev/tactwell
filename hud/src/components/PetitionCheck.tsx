import { NAME } from "../brand";
import { useState } from "react";
import { api, post } from "../api";
import { toast } from "./Toasts";

type Line = { line: number; problems: string[] };
type Result = { readable: boolean; countable: number; signed_lines: number; fix: Line[]; ask: Line[]; page: string[];
  text: string; cost: number };

/** Photograph a filled nomination page before filing: the lines to fix, and one tap to add the complete ones. */
export default function PetitionCheck({ onAdded }: { onAdded: () => void }) {
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<Result | null>(null);
  const [added, setAdded] = useState(false);
  const check = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setOut(null); setAdded(false);
    try {
      setOut(await api<Result>("/api/candidacy/petition-check", { method: "POST", body: file,
        headers: { "Content-Type": file.type || "application/octet-stream" } }));
    } catch (e) { toast((e as Error).message || "Couldn't check that page", { tone: "warn" }); } finally { setBusy(false); }
  };
  const add = async (count: number) => {
    setAdded(true);
    try {
      await post("/api/candidacy/sheets", { count, note: "from a page check" });
      onAdded();
    } catch (e) { setAdded(false); toast((e as Error).message || "Couldn't add those", { tone: "warn" }); }
  };
  const rows = out ? [...out.fix.map((l) => ({ ...l, tone: "text-warn" })), ...out.ask.map((l) => ({ ...l, tone: "text-dim" }))]
    .sort((a, b) => a.line - b.line) : [];
  return (
    <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 animate-rise">
      <label className={`btn cursor-pointer ${busy ? "opacity-50" : ""}`}>
        {busy ? "Reading the page…" : out ? "Check another page" : "Photograph a page"}
        <input type="file" accept="image/*" capture="environment" className="hidden" disabled={busy}
          onChange={(e) => { void check(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {out && (
        <div className="mt-3" aria-live="polite">
          {out.readable && (
            <p className="flex items-baseline gap-2">
              <span className="font-mono text-[30px] leading-none text-glow">{out.countable}</span>
              <span className="text-[12.5px] text-dim">of {out.signed_lines} lines look complete</span>
            </p>
          )}
          {!out.readable && <p className="text-[13px] leading-snug">{out.text}</p>}
          {out.page.map((p) => <p key={p} className="mt-2 text-[13px] leading-snug text-warn">{p}</p>)}
          {rows.length > 0 && (
            <ul className="mt-2 divide-y divide-white/[0.05]">
              {rows.map((r) => (
                <li key={`${r.tone}${r.line}`} className="flex gap-3 py-1.5 text-[13px] leading-snug">
                  <span className="w-14 shrink-0 text-faint">Line {r.line}</span>
                  <span className={`min-w-0 flex-1 ${r.tone}`}>{r.problems.join(", ")}{r.tone === "text-dim" ? ": ask the clerk" : ""}</span>
                </li>
              ))}
            </ul>
          )}
          {out.countable > 0 && (
            <button className="chip chip-glow mt-3 py-1 text-[12px]" disabled={added} onClick={() => void add(out.countable)}>
              {added ? "Added to the tracker" : `Add ${out.countable} to the tracker`}
            </button>
          )}
        </div>
      )}
      <p className="mt-2 text-[11.5px] leading-snug text-faint">
        Claude reads the photo once. {NAME} keeps no copy and no names.{out ? ` This check cost $${out.cost.toFixed(2)}.` : ""} It
        spots gaps; the clerk decides what counts.
      </p>
    </div>
  );
}
