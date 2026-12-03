import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Item = { what: string; status: string; why_it_matters: string; numbers: string; topics: string[] };
type Digest = { id: number; meeting: string; kind: string; title: string; digest: { headline: string; items: Item[]; questions: string[] } };
type Board = { digests: Digest[] };

const TONE: Record<string, string> = { decided: "text-glow", proposed: "text-warn", discussed: "text-faint" };

/** School board meeting digests: paste an agenda or minutes, get what changed and why it matters. */
export default function BoardDigests({ version }: { version: number }) {
  const { data, reload } = useData<Board>("/api/board-digests", version);
  const [text, setText] = useState("");
  const [meeting, setMeeting] = useState("");
  const [kind, setKind] = useState("minutes");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  if (!data) return null;
  const add = async () => {
    setBusy(true);
    try {
      await post("/api/board-digests", { text, meeting, kind });
      toast("Digest saved", { tone: "done", icon: "tasks" });
      setText(""); await reload();
    } catch (e) { toast((e as Error).message || "Couldn't digest that", { tone: "warn" }); } finally { setBusy(false); }
  };
  return (
    <div className="mt-2 rounded-xl border border-edge bg-ink/40 p-3">
      <ul className="space-y-1.5">
        {data.digests.map((d) => (
          <li key={d.id} className="text-[13px]">
            <button className="w-full text-left hover:text-glow" aria-expanded={open === d.id} onClick={() => setOpen(open === d.id ? null : d.id)}>
              <span className="text-faint">{d.meeting.slice(5)} {d.kind} · </span>{d.digest.headline}
            </button>
            {open === d.id && (
              <ul className="mt-1 space-y-1 text-[12.5px]">
                {d.digest.items.map((it, i) => (
                  <li key={i}>
                    <span className={TONE[it.status] ?? ""}>{it.status}</span> {it.what}
                    {it.numbers && <span className="text-faint"> ({it.numbers})</span>}
                    <div className="text-dim">{it.why_it_matters}</div>
                  </li>
                ))}
                {d.digest.questions.length > 0 && <li className="pt-1 text-faint">Be ready for: {d.digest.questions.join(" · ")}</li>}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <form className="mt-2.5 flex flex-col gap-1.5" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <textarea className="input min-h-[52px] resize-y" value={text} onChange={(e) => setText(e.target.value)}
          placeholder="Paste a board agenda or minutes" aria-label="Agenda or minutes text" />
        {text.trim().length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            <input className="input w-36" type="date" value={meeting} onChange={(e) => setMeeting(e.target.value)} aria-label="Meeting date" />
            <select className="input w-28" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
              <option value="minutes">minutes</option><option value="agenda">agenda</option>
            </select>
            <button className="btn" type="submit" disabled={busy || text.trim().length < 200 || !meeting}>{busy ? "Reading…" : "Digest"}</button>
          </div>
        )}
      </form>
    </div>
  );
}
