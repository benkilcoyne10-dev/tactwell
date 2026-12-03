import { useState } from "react";
import { api, post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Doc = { file: string; searchable: boolean; to_read: number; est_usd: number; next_pages: number; next_usd: number; claude_read: number; unreadable: number };
type Match = { file: string; passage: string };
type Vault = { documents: Doc[]; folder: string; matches?: Match[] };

const pages = (n: number) => `${n} page${n === 1 ? "" : "s"}`;
const status = (d: Doc) => [
  d.to_read ? `${pages(d.to_read)} scanned, about $${d.est_usd.toFixed(2)} to read` : d.searchable ? "Searchable" : "Can't read this one",
  d.claude_read ? `Claude read ${pages(d.claude_read)}` : "",
  d.unreadable ? `${pages(d.unreadable)} had nothing readable` : "",
].filter(Boolean).join(" · ");

/** The house papers in the vault folder: ask them a question, and read scanned pages with one tap that shows the
 *  page count and cost first. Hidden detail stays on the PC until that tap. */
export default function DocumentVault({ basil }: { basil: Basil }) {
  const { data, error, reload } = useData<Vault>("/api/documents", basil.version);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Match[] | null>(null);
  const [busy, setBusy] = useState("");
  if (!data) return error ? <div className="panel text-[13px] text-faint">The document list isn't available yet.</div> : <div className="panel h-32 animate-pulse" />;
  const fail = (e: unknown) => toast((e as Error).message || "That didn't work", { tone: "warn" });
  const ask = async () => {
    if (!q.trim()) return;
    setBusy("ask");
    try { setFound((await api<Vault>(`/api/documents?q=${encodeURIComponent(q.trim())}`)).matches ?? []); }
    catch (e) { fail(e); }
    finally { setBusy(""); }
  };
  const read = async (d: Doc) => {
    setBusy(d.file);
    try {
      const out = await post<{ read: number; spent_usd: number; stopped: string }>("/api/documents/read", { file: d.file });
      toast(out.stopped || `Read ${pages(out.read)} for about $${out.spent_usd.toFixed(2)}`, { tone: out.stopped ? "warn" : "done" });
      setFound(null);
      await reload();
    } catch (e) { fail(e); }
    finally { setBusy(""); }
  };
  return (
    <div className="panel">
      <div className="flex items-baseline gap-2">
        <span className="label flex-1">Documents</span>
        <span className="text-[12px] text-faint">{data.documents.length ? `${data.documents.length} in the vault` : "empty"}</span>
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void ask(); }}>
        <input aria-label="Ask your documents" className="input min-w-0 flex-1" value={q}
          placeholder="when does the furnace warranty end?" onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-primary" type="submit" disabled={!!busy || !q.trim()}>Ask</button>
      </form>
      {found && (
        <div className="mt-2 space-y-2" aria-live="polite">
          {found.length === 0 && <div className="text-[13px] text-faint">Nothing in the readable pages matches that.</div>}
          {found.map((m) => (
            <blockquote key={m.file} className="border-l-2 border-white/20 pl-2">
              <div className="text-[14px]">{m.passage}</div>
              <div className="text-[12px] text-faint">{m.file}</div>
            </blockquote>
          ))}
        </div>
      )}
      {data.documents.length === 0 ? (
        <div className="mt-2 break-all text-[13px] text-faint">Drop PDFs, Word or text files into {data.folder}</div>
      ) : (
        <ul className="mt-2 divide-y divide-white/[0.05]">
          {data.documents.map((d) => (
            <li key={d.file} className="flex flex-wrap items-center gap-2 py-2">
              <div className="min-w-0 flex-1">
                <div className="break-all text-[14px]">{d.file}</div>
                <div className="text-[12px] text-dim">{status(d)}</div>
              </div>
              {d.to_read > 0 && (
                <button className="btn" disabled={!!busy} onClick={() => void read(d)}>
                  {busy === d.file ? "Reading…" : `Read ${pages(d.next_pages)} · $${d.next_usd.toFixed(2)}`}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
