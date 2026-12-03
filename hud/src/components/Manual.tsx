import { useState } from "react";
import { del, post } from "../api";
import { cards, HINTS, MAX_SHOWN, type Line, type Section } from "../opmanual";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

/** The user's operating manual: how he works best, in his words (solid dot) and from his data (hollow dot). */
export default function Manual({ basil }: { basil: Basil }) {
  const { data, error, reload } = useData<{ sections: Section[] }>("/api/opmanual", basil.version);
  if (!data) return error ? <p className="panel text-[13px] text-faint">Couldn't open the manual: {error}</p> : <div className="panel h-32 animate-pulse" />;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {cards(data.sections).map((c) => <Card key={c.key} section={c.key} title={c.title} lines={c.lines} reload={reload} />)}
      <p className="text-[11.5px] text-faint sm:col-span-2">● your words · ○ from your data. Tap a line to see where it came from. Your planners read this page; it stays on this PC.</p>
    </div>
  );
}

function Card({ section, title, lines, reload }: { section: string; title: string; lines: Line[]; reload: () => unknown }) {
  const [open, setOpen] = useState("");
  const [all, setAll] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try { await work(); await reload(); return true; }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); return false; }
    finally { setBusy(false); }
  };
  return (
    <div className="panel">
      <span className="label">{title}</span>
      <ul className="mt-2 space-y-1.5">
        {(all ? lines : lines.slice(0, MAX_SHOWN)).map((l) => (
          <li key={l.id}>
            <button className="flex w-full gap-2 text-left text-[13.5px] leading-snug" aria-expanded={open === l.id}
              onClick={() => setOpen(open === l.id ? "" : l.id)}>
              <span aria-hidden className={l.said ? "text-glow" : "text-faint"}>{l.said ? "●" : "○"}</span>
              <span className={l.said ? "" : "text-dim"}>{l.text}</span>
            </button>
            {open === l.id && (
              <div className="ml-5 mt-1 flex items-center gap-2 text-[11.5px] text-faint">
                <span>{l.why}</span>
                {l.said && <button className="chip hover:text-bad" disabled={busy} onClick={() => void run(() => del(`/api/opmanual/${l.id}`))}>remove</button>}
              </div>
            )}
          </li>
        ))}
      </ul>
      {lines.length > MAX_SHOWN && <button className="chip mt-2 hover:text-text" onClick={() => setAll((a) => !a)}>{all ? "fewer" : `${lines.length - MAX_SHOWN} more`}</button>}
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(() => post("/api/opmanual", { section, text })).then((ok) => ok && setText("")); }}>
        <input className="input min-w-0 flex-1" maxLength={240} aria-label={`Add to ${title.replace(/^[▲▼] /, "")}`}
          placeholder={HINTS[section]} value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn" type="submit" disabled={busy || text.trim().length < 3}>Add</button>
      </form>
    </div>
  );
}
