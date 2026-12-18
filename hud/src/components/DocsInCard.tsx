import { useRef, useState } from "react";
import { api, del, post } from "../api";
import { approveProblem, fieldsOf, readBy, tooBig, type DocDraft, type DocsPage, type Fields } from "../docsin";
import { useData } from "./useData";

/** Documents in: drop a file, get a draft (date, amount, sender, one task). Nothing joins the tasks until Approve.
 * Shows only while the life admin pack's switch is on. */
export default function DocsInCard({ version }: { version: number }) {
  const { data, reload } = useData<DocsPage>("/api/docs-in", version, 30000);
  const [busy, setBusy] = useState("");
  const [why, setWhy] = useState("");
  const [over, setOver] = useState(false);
  const [edits, setEdits] = useState<{ [id: number]: Fields }>({});
  const picker = useRef<HTMLInputElement>(null);
  if (!data?.on) return null;

  const run = async (name: string, fn: () => Promise<unknown>) => {
    setBusy(name); setWhy("");
    try { await fn(); await reload(); } catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(""); }
  };
  const take = (file: File | undefined) => {
    if (!file) return;
    const big = tooBig(file.size);
    if (big) { setWhy(big); return; }
    void run("read", () => api("/api/docs-in", { method: "POST", body: file, headers: { "X-File-Name": encodeURIComponent(file.name) } }));
  };
  const fields = (d: DocDraft) => edits[d.id] ?? fieldsOf(d);
  const set = (d: DocDraft, key: keyof Fields, value: string) => setEdits({ ...edits, [d.id]: { ...fields(d), [key]: value } });
  const input = (d: DocDraft, key: keyof Fields, label: string, wide = false) => (
    <label className={`flex flex-col text-[12px] text-faint ${wide ? "basis-full" : "min-w-[8rem] flex-1"}`}>{label}
      <input className="input mt-1 text-[13px]" type={key === "date" ? "date" : "text"} value={fields(d)[key]}
        onChange={(e) => set(d, key, e.target.value)} />
    </label>
  );

  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <span className="deck-eyebrow">Documents in</span>
      <div className={`mt-3 rounded-xl border border-dashed p-5 text-center ${over ? "border-glow" : "border-edge"}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]); }}>
        <p className="text-[14px]">{busy === "read" ? "Reading…" : "Drop a bill, letter or form here"}</p>
        <button className="btn mt-3 text-[13px]" disabled={!!busy} onClick={() => picker.current?.click()}>Choose a file</button>
        <input ref={picker} type="file" className="hidden" accept=".pdf,.txt,.md,.csv,.docx,image/*" aria-label="Choose a file to read"
          onChange={(e) => { take(e.target.files?.[0]); e.target.value = ""; }} />
        <p className="mt-3 text-[12px] text-faint">Reads {data.reads}</p>
      </div>
      {why && <p className="mt-2 text-[12.5px] text-warn">{why}</p>}
      <p className="mt-2 text-[12px] text-faint">{data.where} Nothing is added to your tasks or calendar, and nothing is sent, until you approve a draft. The file itself is not kept.</p>
      <ul className="mt-4 space-y-3">
        {(data.drafts ?? []).map((d) => {
          const problem = approveProblem(fields(d));
          return (
            <li key={d.id} className="border-t border-white/[0.06] pt-3">
              <div className="flex items-baseline gap-2">
                <div className="min-w-0 flex-1 truncate text-[14px] font-medium">{d.name}</div>
                <span className="shrink-0 text-[12px] text-faint">Draft · {readBy(d)}</span>
              </div>
              {d.note && <p className="mt-1 text-[12.5px] text-warn">{d.note}</p>}
              <div className="mt-2 flex flex-wrap gap-2">
                {input(d, "task", "Suggested task", true)}{input(d, "date", "Date")}{input(d, "amount", "Amount")}{input(d, "sender", "From")}
              </div>
              <div className="mt-3 flex items-center gap-2">
                <button className="btn-primary text-[13px]" disabled={!!busy || !!problem}
                  onClick={() => void run(`ok-${d.id}`, () => post(`/api/docs-in/${d.id}/approve`, fields(d)))}>Approve and add task</button>
                <button className="btn-ghost text-[13px]" disabled={!!busy} onClick={() => void run(`no-${d.id}`, () => del(`/api/docs-in/${d.id}`))}>Dismiss</button>
                {problem && <span className="text-[12px] text-faint">{problem}</span>}
              </div>
            </li>
          );
        })}
      </ul>
      {!data.drafts?.length && <p className="mt-3 text-[13px] text-dim">No drafts waiting.</p>}
      <p className="mt-3 text-[12px] text-faint">{data.cant}</p>
    </div>
  );
}
