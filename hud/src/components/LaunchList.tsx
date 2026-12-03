import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Person = { id: number; name: string; how: string; why: string; status: string; draft: string; sent: string };
type Feed = { people: Person[]; counts: Record<string, number>; niche: string };
const FIELD = "rounded-lg border border-edge bg-white/[0.02] px-2.5 py-1.5 text-[13px] outline-none focus:border-glow/40";
const LABEL: Record<string, string> = { to_draft: "to draft", drafted: "draft ready", sent: "sent", replied: "replied", not_now: "not now" };

/** Acme Coaching's network-first launch list: people the user knows, a personal note for each that he sends
 * himself (copy, then mark sent). Basil never contacts anyone. */
export default function LaunchList({ basil }: { basil: Basil }) {
  const { data, error, reload } = useData<Feed>("/api/launch", basil.version);
  const [name, setName] = useState(""); const [how, setHow] = useState(""); const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(0);
  const [niche, setNiche] = useState<string | null>(null);

  const act = async (p: Person, body: Record<string, unknown>, done?: string) => {
    setBusy(p.id);
    try { await post(`/api/launch/${p.id}`, body); if (done) toast(done, { tone: "done" }); await reload(); }
    catch (e) { toast((e as Error).message || "That didn't go through", { tone: "warn" }); }
    finally { setBusy(0); }
  };
  const add = async () => {
    try { await post("/api/launch", { name, how, why }); setName(""); setHow(""); setWhy(""); await reload(); }
    catch (e) { toast((e as Error).message, { tone: "warn" }); }
  };
  const copy = async (p: Person) => {
    try { await navigator.clipboard.writeText(p.draft); toast(`Copied the note for ${p.name}`, { icon: "send", tone: "done" }); }
    catch { toast("Couldn't copy: select the text instead", { tone: "warn" }); }
  };
  const c = data?.counts ?? {};
  return (
    <div className="deck-card p-5">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Launch list</span>
        <span className="ml-auto text-[11.5px] text-faint">
          {(c.sent ?? 0) + (c.replied ?? 0)} reached · {c.replied ?? 0} replied
        </span>
      </div>
      <p className="mt-1 text-[12.5px] text-dim">People you already know who might want coaching. Notes are drafts: you send them.</p>
      <div className="mt-2 text-[12px] text-faint">
        {niche === null ? (
          <button className="hover:text-text" onClick={() => setNiche(data?.niche ?? "")}>
            Who you coach: {data?.niche ? <span className="text-dim">{data.niche}</span> : <span className="text-glow">not set (your call)</span>}
          </button>
        ) : (
          <span className="flex gap-2">
            <input aria-label="busy adults who want to build muscle" autoFocus value={niche} onChange={(e) => setNiche(e.target.value)} placeholder="e.g. busy adults who want to build muscle"
              className="min-w-0 flex-1 rounded-lg border border-edge bg-white/[0.02] px-2 py-1 text-[12.5px] outline-none" />
            <button className="btn px-2 py-1" onClick={async () => { await post("/api/launch", { niche }); setNiche(null); await reload(); }}>Save</button>
          </span>
        )}
      </div>
      {!data && error && <CouldntLoad what="the launch list" retry={() => void reload()} className="mt-3" />}
      <ul className="mt-3 flex flex-col gap-2">
        {(data?.people ?? []).map((p) => (
          <li key={p.id} className={`rounded-xl border border-edge bg-white/[0.02] p-3 ${p.status === "not_now" ? "opacity-60" : ""}`}>
            <div className="flex items-baseline gap-2">
              <span className="text-[14px] font-medium">{p.name}</span>
              <span className="min-w-0 truncate text-[12px] text-dim">{[p.how, p.why].filter(Boolean).join(" · ")}</span>
              <span className={`chip ml-auto shrink-0 text-[10.5px] ${p.status === "drafted" ? "chip-glow" : p.status === "replied" ? "chip-warm" : ""}`}>
                {LABEL[p.status] ?? p.status}{p.sent ? ` ${p.sent.slice(5)}` : ""}
              </span>
            </div>
            {p.draft && p.status === "drafted" && (
              <p className="mt-2 whitespace-pre-wrap rounded-lg bg-white/[0.03] p-2.5 text-[13px] leading-relaxed">{p.draft}</p>
            )}
            <div className="mt-2 flex flex-wrap gap-2 text-[12px]">
              {(p.status === "to_draft" || p.status === "drafted") && (
                <button className="btn px-3 py-1" disabled={busy === p.id} onClick={() => void act(p, { action: "draft" })}>
                  <Icon name="spark" size={12} /> {p.draft ? "Redraft" : "Draft a note"}
                </button>
              )}
              {p.status === "drafted" && <button className="btn px-3 py-1" onClick={() => void copy(p)}>Copy</button>}
              {p.status === "drafted" && <button className="btn-primary px-3 py-1" disabled={busy === p.id} onClick={() => void act(p, { status: "sent" }, `Marked sent to ${p.name}`)}>I sent it</button>}
              {p.status === "sent" && <button className="btn px-3 py-1" onClick={() => void act(p, { status: "replied" })}>They replied</button>}
              {p.status !== "not_now" && p.status !== "replied" && <button className="text-faint hover:text-text" onClick={() => void act(p, { status: "not_now" })}>not now</button>}
              <button className="ml-auto text-faint hover:text-bad" onClick={() => void act(p, { action: "remove" })}>remove</button>
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1.2fr_1.4fr_auto]">
        <input aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Name"
          className={FIELD} />
        <input aria-label="How you know them" value={how} onChange={(e) => setHow(e.target.value)} placeholder="How you know them"
          className={FIELD} />
        <input aria-label="Why they might want coaching" value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Why they might want coaching"
          className={FIELD} />
        <button className="btn px-3 py-1.5" disabled={!name.trim()} onClick={() => void add()}>Add</button>
      </div>
    </div>
  );
}
