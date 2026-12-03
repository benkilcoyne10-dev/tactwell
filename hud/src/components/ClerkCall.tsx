import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { PhotoButton } from "./CandidacyCard";

type Q = { key: string; q: string; why: string; note: string; answer: { text: string; at: string } | null };
type Form = { key: string; name: string; form: string; what: string; status: "todo" | "filled" | "filed"; where: string;
  count?: string; updated: string | null; extra: boolean };
type Forms = { items: Form[]; filed: number; total: number; confirmed: boolean; confirm_note: string | null };
type Sheet = { title: string; facts: string[]; questions: Q[]; open: number; answered: number; done: boolean; relevant: boolean;
  sources: { label: string; url: string }[]; forms: Forms };

const NEXT: Record<Form["status"], Form["status"]> = { todo: "filled", filled: "filed", filed: "todo" };
const LOOK: Record<Form["status"], string> = { todo: "text-faint", filled: "text-warn", filed: "text-glow" };

/** The filing forms (a checklist of single lines, HUD 2.0): tap a status to move it along (to do → filled → filed);
 *  what the form is, where it's filed and its photo open on tap. The clerk's answers fill in counts and place. */
function FormsChecklist({ forms, onChange }: { forms: Forms; onChange: () => Promise<void> }) {
  const [adding, setAdding] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const records = useData<{ records: { name: string; date: string; kind: string; ref: string }[] }>("/api/records", 0);
  const photos = records.data?.records ?? [];
  const step = async (f: Form) => {
    try { await post(`/api/clerk/forms/${f.key}`, { status: NEXT[f.status] }); await onChange(); }
    catch { toast("Couldn't update that form", { tone: "warn" }); }
  };
  const add = async () => {
    if (!adding.trim()) return;
    try { await post("/api/clerk/forms", { name: adding }); setAdding(""); await onChange(); }
    catch { toast("Couldn't add that form", { tone: "warn" }); }
  };
  return (
    <div className="panel">
      <TileHead icon="tasks" hue="sky" title="Filing forms">
        <span className={`chip ${forms.filed === forms.total ? "chip-glow" : ""}`}>{forms.filed}/{forms.total} filed</span>
      </TileHead>
      {forms.confirm_note && <div className="mt-2 line-clamp-2 text-[12.5px] text-faint" title={forms.confirm_note}>{forms.confirm_note}</div>}
      <ul className="mt-2">
        {forms.items.map((f) => (
          <li key={f.key} className="border-t border-white/[0.05] first:border-t-0">
            <div className="flex items-center gap-3 py-2.5">
              <button className="min-w-0 flex-1 text-left" onClick={() => setOpen(open === f.key ? null : f.key)} aria-expanded={open === f.key}>
                <span className="block truncate text-[14.5px]">{f.name}{f.form && <span className="ml-1.5 text-[11.5px] text-faint">{f.form}</span>}</span>
              </button>
              <button className={`chip shrink-0 capitalize ${LOOK[f.status]}`} onClick={() => void step(f)}
                title={`Mark ${NEXT[f.status]}`}>{f.status === "todo" ? "to do" : f.status}</button>
              <Icon name="chevron" size={14} className={`shrink-0 text-faint transition-transform duration-150 ${open === f.key ? "rotate-90" : ""}`} />
            </div>
            {open === f.key && (
              <div className="mb-2.5 flex flex-col gap-1.5 text-[13px] animate-rise">
                <p className="leading-relaxed text-dim">{f.what}</p>
                <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-faint">
                  <span>{f.count ? `${f.count} · ` : ""}Filed with: {f.where}</span>
                  <PhotoButton kind="form" refId={f.key} has={photos.filter((p) => p.kind === "form" && p.ref === f.key.toLowerCase())}
                    onDone={() => void records.reload()} />
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <input aria-label="Add a question for the clerk" className="input min-w-0 flex-1" value={adding} onChange={(e) => setAdding(e.target.value)} placeholder="Another form the clerk named" />
        <button className="btn" type="submit" disabled={!adding.trim()}>Add</button>
      </form>
    </div>
  );
}

/** The call sheet for the school district clerk (HUD 2.0: a checklist of single lines, BLW's and UNSCRIPTED's): each
 *  question one numbered line with its answer state; why it matters and the box to jot the answer open on tap. */
export default function ClerkCall({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Sheet>("/api/clerk", basil.version);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [folded, setFolded] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  if (!data || !data.relevant) return null;
  const save = async (key: string) => {
    try {
      await post(`/api/clerk/${key}/answer`, { answer: draft });
      setEditing(null);
      await reload();
    } catch { toast("Couldn't save that answer", { tone: "warn" }); }
  };
  return (
    <>
    <div className="panel">
      <button className="flex w-full min-w-0 items-center gap-2.5 text-left" onClick={() => setFolded((f) => !f)} aria-expanded={!folded}>
        <span className="icon-tile icon-tile-sm hue-sky"><Icon name="speaker" size={14} /></span>
        <span className="section-title line-clamp-2 min-w-0 flex-1 text-[15.5px] leading-snug">{data.title}</span>
        <span className={`chip shrink-0 ${data.done ? "chip-glow" : ""}`}>{data.answered}/{data.questions.length} answered</span>
      </button>
      {!folded && <>
        <ul className="mt-3 flex flex-col gap-1 text-[13px] text-dim">
          {data.facts.map((f) => <li key={f} className="flex gap-2"><span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-faint" />{f}</li>)}
        </ul>
        <ol className="mt-3">
          {data.questions.map((q, i) => (
            <li key={q.key} className="border-t border-white/[0.05] first:border-t-0">
              <button className="flex w-full items-center gap-3 py-2.5 text-left" onClick={() => setOpen(open === q.key ? null : q.key)} aria-expanded={open === q.key}>
                <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-[11.5px] font-semibold ${q.answer ? "bg-glow text-on-accent" : "bg-white/[0.06] text-dim"}`}>
                  {q.answer ? "✓" : i + 1}
                </span>
                <span className={`min-w-0 flex-1 truncate text-[14.5px] ${q.answer ? "text-dim" : ""}`}>{q.q}</span>
                <Icon name="chevron" size={14} className={`shrink-0 text-faint transition-transform duration-150 ${open === q.key ? "rotate-90" : ""}`} />
              </button>
              {(open === q.key || editing === q.key) && (
                <div className="mb-3 ml-9 flex flex-col gap-1.5 animate-rise">
                  <p className="text-[14px] leading-snug">{q.q}</p>
                  <p className="text-[12.5px] leading-relaxed text-faint">{q.why}</p>
                  {editing === q.key ? (
                    <form className="mt-1 flex gap-2" onSubmit={(e) => { e.preventDefault(); void save(q.key); }}>
                      <input aria-label="The clerk's answer" autoFocus className="input min-w-0 flex-1" value={draft} placeholder={`Write down ${q.note}`}
                        onChange={(e) => setDraft(e.target.value)} />
                      <button className="btn btn-primary" type="submit">Save</button>
                    </form>
                  ) : q.answer ? (
                    <button className="text-left text-[13.5px] text-glow hover:underline"
                      onClick={() => { setEditing(q.key); setDraft(q.answer?.text ?? ""); }} title="Edit the answer">
                      Clerk: {q.answer.text}
                    </button>
                  ) : (
                    <button className="chip self-start py-1 hover:text-glow" onClick={() => { setEditing(q.key); setDraft(""); }}>
                      + Log the answer
                    </button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
        <div className="mt-2 text-[11.5px] text-faint">
          These are questions, not answers: the clerk is the source. {data.sources.map((s, i) => (
            <a key={s.url} className="hover:text-glow" href={s.url} target="_blank" rel="noreferrer">{i ? " · " : ""}{s.label}</a>
          ))}
        </div>
      </>}
    </div>
    {data.forms && <FormsChecklist forms={data.forms} onChange={async () => { await reload(); }} />}
    </>
  );
}
