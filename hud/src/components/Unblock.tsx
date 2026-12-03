import { useState } from "react";
import { api } from "../api";
import { Card, TileHead } from "./Tile";
import { useData } from "./useData";

type Ask = { id: string; name: string; ask: string; releases: string };

/** "Waiting on you": what Basil can't build until you answer. Closed until tapped, one question open at a time. */
export default function Unblock({ version, onDone }: { version: number; onDone: () => void }) {
  const { data, reload } = useData<{ items: Ask[] }>("/api/unblock", version, 300000);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState("");
  const [text, setText] = useState("");
  const [line, setLine] = useState("");
  const items = data?.items ?? [];
  if (!items.length && !line) return null;
  const send = async (done: boolean) => {
    try {
      const r = await api<{ line: string }>("/api/unblock", { method: "POST", json: { id: at, answer: text, done } });
      setLine(r.line); setAt(""); setText("");
    } catch (e) { setLine((e as Error).message); }
    await reload(); onDone();
  };
  return (
    <Card className="p-4">
      <button className="block w-full text-left" aria-expanded={open} onClick={() => setOpen(!open)}>
        <TileHead icon="flag" hue="amber" title="Waiting on you">
          <span className="chip py-1 text-[11.5px]">{items.length} · {open ? "Hide" : "Show"}</span>
        </TileHead>
      </button>
      {line && <p role="status" className="mt-2 text-[12.5px] text-glow">{line}</p>}
      {open && (
        <ul className="mt-2 divide-y divide-white/[0.05]">
          {items.map((i) => (
            <li key={i.id} className="py-2.5">
              <button className="block w-full text-left" aria-expanded={at === i.id}
                onClick={() => { setAt(at === i.id ? "" : i.id); setText(""); }}>
                <span className="block text-[13.5px] leading-snug">{i.ask}</span>
                <span className="mt-0.5 block text-[11.5px] text-faint">{i.name}</span>
              </button>
              {at === i.id && (
                <form className="mt-2 space-y-2 animate-rise" onSubmit={(e) => { e.preventDefault(); void send(false); }}>
                  <p className="text-[12px] leading-snug text-dim">{i.releases}</p>
                  <input className="input w-full" value={text} maxLength={200} aria-label="Your answer" placeholder="Your answer"
                    onChange={(e) => setText(e.target.value)} />
                  <div className="flex flex-wrap gap-1.5">
                    <button className="chip chip-glow py-1 text-[11.5px]" disabled={!text.trim()}>Send answer</button>
                    <button type="button" className="chip py-1 text-[11.5px]" onClick={() => void send(true)}>I did it</button>
                  </div>
                </form>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
